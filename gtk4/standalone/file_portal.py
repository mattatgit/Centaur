"""FileChooser on a private per-app bus. Only the real desktop chooser can grant a file."""
import contextlib
import logging
import os
from pathlib import Path
import re
import select
import stat
import subprocess
import tempfile
import threading
import uuid

from gi.repository import Gio, GLib

DESKTOP = 'org.freedesktop.portal.Desktop'
PATH = '/org/freedesktop/portal/desktop'
CHOOSER = 'org.freedesktop.portal.FileChooser'
REQUEST = 'org.freedesktop.portal.Request'
DOCS = 'org.freedesktop.portal.Documents'
XML = """<node><interface name="org.freedesktop.portal.FileChooser">
<property name="version" type="u" access="read"/>
<method name="OpenFile"><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>
<method name="SaveFile"><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>
</interface><interface name="org.freedesktop.portal.Request"><method name="Close"/>
<signal name="Response"><arg type="u"/><arg type="a{sv}"/></signal></interface></node>"""
DBUS_CONFIG = """<busconfig><type>session</type><listen>unix:tmpdir=/tmp</listen><auth>EXTERNAL</auth>
<policy context="default"><allow user="*"/><allow own="*"/><allow send_destination="*"/>
<allow receive_sender="*"/></policy><limit name="max_message_size">131072</limit>
<limit name="max_connections_per_user">32</limit></busconfig>"""


class Chooser:
    def __init__(self, identity, name, address, selected=None):
        self.identity, self.name = identity, name
        self.host = Gio.bus_get_sync(Gio.BusType.SESSION,None)
        self.private = Gio.DBusConnection.new_for_address_sync(address,
            Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,None,None)
        self.private.set_exit_on_close(False)
        self.interfaces = Gio.DBusNodeInfo.new_for_xml(XML).interfaces
        self.pending = None
        self.private.register_object(PATH,self.interfaces[0],self.open,self.property,None)
        self.private.call_sync('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','RequestName',
                               GLib.Variant('(su)',(DESKTOP,4)),None,0,3000,None)
        mount = self.host.call_sync(DOCS,'/org/freedesktop/portal/documents',DOCS,'GetMountPoint',
                                    None,None,0,5000,None).unpack()[0]
        self.app_documents = Path(os.fsdecode(bytes(mount).rstrip(b'\0')))/'by-app'/identity
        self.initial_document = self.export(selected.as_uri(), False) if selected else None
        self.loop = GLib.MainLoop()

    def property(self,*args):
        return GLib.Variant('u',4)

    def export(self, uri, save):
        path = Gio.File.new_for_uri(uri).get_path()
        if not path or not os.path.isabs(path):
            raise ValueError('A local file is required.')
        path = Path(path)
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        fd = os.open(path.parent if save else path, flags | (os.O_DIRECTORY if save else 0))
        try:
            fds = Gio.UnixFDList.new()
            index = fds.append(fd)
            if save:
                method = 'AddNamedFull'
                params = GLib.Variant('(hayusas)',(index,os.fsencode(path.name)+b'\0',3,self.identity,['read','write']))
            else:
                if not stat.S_ISREG(os.fstat(fd).st_mode): raise ValueError('Choose a regular file.')
                method = 'AddFull'
                params = GLib.Variant('(ahusas)',([index],3,self.identity,['read']))
            result,_ = self.host.call_with_unix_fd_list_sync(DOCS,'/org/freedesktop/portal/documents',DOCS,method,
                                                             params,None,0,5000,fds,None)
            ids = result.unpack()[0]
            doc_id = ids if save else ids[0]
            if not re.fullmatch(r'[A-Za-z0-9_-]+',doc_id): raise ValueError('Invalid document grant.')
            return (Path('/run/user/doc')/doc_id/path.name).as_uri()
        finally:
            os.close(fd)

    def open(self, connection, sender, path, interface, method, params, reply):
        parent, _, options = params.unpack()
        token = options.get('handle_token','')
        if self.pending or not re.fullmatch(r'[A-Za-z0-9_]{1,100}',token) or options.get('directory'):
            reply.return_dbus_error('org.freedesktop.portal.Error.NotAllowed','A file must be chosen in the desktop file chooser.'); return
        private_path = PATH+'/request/'+sender[1:].replace('.','_')+'/'+token
        host_token = 'centaur'+uuid.uuid4().hex
        host_path = PATH+'/request/'+self.host.get_unique_name()[1:].replace('.','_')+'/'+host_token
        safe = dict(handle_token=GLib.Variant('s',host_token),modal=GLib.Variant('b',True))
        filters = params.get_child_value(2).lookup_value('filters', GLib.VariantType.new('a(sa(us))'))
        if filters is not None and filters.get_size() <= 16384:
            safe['filters'] = filters
        if method=='OpenFile':
            safe['multiple']=GLib.Variant('b',bool(options.get('multiple')))
        else:
            name = str(options.get('current_name',''))
            if name and name==os.path.basename(name) and name.isprintable() and len(name)<=255:
                safe['current_name']=GLib.Variant('s',name)
        if not re.fullmatch(r'wayland:[!-~]{1,512}',parent): parent=''
        title=('Save file from ' if method=='SaveFile' else 'Open file in ')+self.name
        def complete(code, uris=()):
            task = self.pending
            if not task: return
            self.pending = None
            self.host.signal_unsubscribe(task['subscription'])
            self.private.unregister_object(task['object'])
            self.private.emit_signal(sender,private_path,REQUEST,'Response',
                                     GLib.Variant('(ua{sv})',(code,{'uris':GLib.Variant('as',list(uris))})))
        def closed(bus,caller,object_path,iface,operation,params,invocation):
            if caller!=sender:
                invocation.return_dbus_error('org.freedesktop.portal.Error.NotAllowed','Unknown request.'); return
            self.host.call(DESKTOP,host_path,REQUEST,'Close',None,None,0,3000,None,None)
            invocation.return_value(None); complete(1)
        def response(bus,who,object_path,iface,signal,variant):
            if object_path != host_path: return
            code, results=variant.unpack()
            try:
                uris = results.get('uris',[])
                if len(uris)>16: raise ValueError('Choose at most 16 files.')
                complete(code,[self.export(uri,method=='SaveFile') for uri in uris] if code==0 else [])
            except (OSError,ValueError,GLib.Error) as error:
                reason = Gio.DBusError.get_remote_error(error) if isinstance(error, GLib.Error) else type(error).__name__
                logging.warning('Desktop document grant failed (%s)', reason or 'portal error')
                complete(2)
        self.pending = dict(subscription=self.host.signal_subscribe(DESKTOP,REQUEST,'Response',None,None,0,response),
                            object=self.private.register_object(private_path,self.interfaces[1],closed,None,None))
        try:
            if method == 'OpenFile' and self.initial_document:
                uri, self.initial_document = self.initial_document, None
                reply.return_value(GLib.Variant('(o)', (private_path,)))
                GLib.idle_add(complete, 0, [uri])
                return
            result=self.host.call_sync(DESKTOP,PATH,CHOOSER,method,GLib.Variant('(ssa{sv})',(parent,title,safe)),None,0,5000,None)
            host_path = result.unpack()[0]
            reply.return_value(GLib.Variant('(o)',(private_path,)))
        except (GLib.Error,ValueError):
            reply.return_dbus_error('org.freedesktop.portal.Error.Failed','The desktop file chooser is unavailable.')
            complete(2)


@contextlib.contextmanager
def document_access(identity,name,selected=None):
    with tempfile.TemporaryDirectory(prefix='centaur-chooser-',dir=os.environ['XDG_RUNTIME_DIR']) as temp:
        socket = Path(temp)/'bus'
        config = Path(temp)/'bus.conf'
        config.write_text(DBUS_CONFIG)
        command = ['@dbus@','--nofork','--nopidfile','--config-file='+str(config),
                   '--address=unix:path='+str(socket),'--print-address=1']
        with subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as daemon:
            try:
                if not select.select([daemon.stdout],[],[],5)[0] or not daemon.stdout.readline():
                    raise RuntimeError('The private document connection could not start.')
                chooser=Chooser(identity,name,'unix:path='+str(socket),selected)
                thread=threading.Thread(target=chooser.loop.run,daemon=True)
                thread.start()
                try:
                    launch = ['--setenv','CENTAUR_OPEN_DOCUMENT','1'] if selected else []
                    yield [*launch, '--ro-bind',str(socket),'/run/user/bus','--setenv','DBUS_SESSION_BUS_ADDRESS','unix:path=/run/user/bus',
                           '--bind',str(chooser.app_documents),'/run/user/doc','--setenv','GTK_USE_PORTAL','1',
                           '--setenv','GDK_DEBUG','portals']
                finally:
                    GLib.idle_add(chooser.loop.quit); thread.join(timeout=2)
                    chooser.private.close_sync(None)
            finally:
                daemon.terminate()
