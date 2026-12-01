"""Native release and membership checks using two disposable Centaur coordinators."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import uuid


class Client:
    def __init__(self, package, root):
        self.root = root
        self.snapshot = {}
        self.errors = []
        self.package = package
        env = dict(os.environ, CENTAUR_HOST=str(package/'bin/centaur-host'),
                   CENTAUR_DEPLOY_BROKER=str(package/'bin/centaur-deploy-broker'))
        self.env = env
        self.proc = subprocess.Popen([package/'bin/centaur-gtk4-bridge','--data-dir',root],env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        def read():
            for line in self.proc.stdout:
                event = json.loads(line)
                if event['type']=='snapshot': self.snapshot=event
                if event['type']=='error': self.errors.append(event['message'])
        self.thread = threading.Thread(target=read,daemon=True)
        self.thread.start()

    def send(self,kind,**fields):
        self.proc.stdin.write(json.dumps(dict(type=kind,**fields))+'\n')
        self.proc.stdin.flush()

    def wait(self,fn,description,seconds=60):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if self.proc.poll() is not None: break
            value=fn(self.snapshot)
            if value: return value
            time.sleep(.1)
        state=self.snapshot.get('project',{})
        raise AssertionError(f'{description}: {self.errors[-2:]} {state.get("deployJob",{}).get("phase","")} {state.get("deployJob",{}).get("error","")}')

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(6)
        self.thread.join(2)
        subprocess.run([self.package/'bin/centaur-host','--stop','--data-dir',self.root],
                       env=self.env,timeout=10,stdout=subprocess.DEVNULL)


def main():
    from deploy_device import contents, decision, decide, folder, membership
    from deploy_install import install, installed, uninstall
    from deploy_release import release_file
    parser=argparse.ArgumentParser()
    parser.add_argument('package',type=Path)
    parser.add_argument('--editor',type=Path)
    parser.add_argument('--transport',choices=('127.0.0.1','iroh'),default='127.0.0.1')
    args=parser.parse_args()
    package=args.package.resolve()
    with tempfile.TemporaryDirectory(prefix='centaur-deploy-acceptance-') as tmp:
        root=Path(tmp)
        for env,relative in [('HOME','home'),('XDG_DATA_HOME','desktop'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache')]:
            path=root/relative; path.mkdir(mode=0o700); os.environ[env]=str(path)
        host=Client(package,root/'host')
        guest=Client(package,root/'guest')
        try:
            host.wait(lambda s:s.get('snapshotReady'),'Host start')
            host.send('create',name='Private Editor')
            project=host.wait(lambda s:s.get('project',{}).get('id'),'project')
            if args.editor:
                path=Path(host.snapshot['sourcePath'])
                path.write_bytes(args.editor.read_bytes())
                subprocess.run(['git','-C',path.parent,'add','App.gtk.json'],check=True)
                subprocess.run(['git','-C',path.parent,'-c','user.name=Test','-c','user.email=test@invalid','commit','-qm','Saved editor'],check=True)
            host.send('invite',address=args.transport)
            invitation=host.wait(lambda s:s.get('invitation'),'invitation')
            guest.send('join',code=invitation,name='Test Guest')
            participant=guest.wait(lambda s:s.get('participantId') if s.get('remote') and s.get('connected') else None,'guest membership')
            job=str(uuid.uuid4())
            guest.send('deploy',job=job,projectId=project,name='Private Editor',baseRevision=host.snapshot['project']['revision'],
                       targets=['host',participant],instructions='Keep existing documents.')
            host.wait(lambda s:s.get('project',{}).get('deployJob',{}).get('phase')=='approval','Host approval')
            assert not host.snapshot.get('apps')
            host.send('deploy',job=job,projectId=project,approve=True)
            offer=guest.wait(lambda s:next(iter(s.get('apps',{}).values()),None),'signed release')
            assert not installed(project)
            decide(guest.root,offer,'deferred')
            guest.send('deployOutcome',projectId=project,digest=offer['digest'],outcome='deferred')
            host.wait(lambda s:s['apps'][offer['digest']]['outcomes'].get(participant)=='deferred','Not now')
            assert decision(guest.root,offer)=='deferred' and not installed(project)
            decide(guest.root,offer,'install')
            guest.send('getRelease',projectId=project,digest=offer['digest'])
            artifact=release_file(folder(guest.root,offer),offer['digest'])
            guest.wait(lambda s:artifact.is_file(),'P2P transfer')
            raw,icon=contents(guest.root,offer)
            if args.editor: assert raw==args.editor.read_bytes()
            install(offer,raw,icon,lambda:membership(guest.root,offer))
            assert installed(project)['digest']==offer['digest']
            guest.send('deployOutcome',projectId=project,digest=offer['digest'],outcome='installed')
            host.wait(lambda s:s['apps'][offer['digest']]['outcomes'].get(participant)=='installed','receipt')
            host.send('stopSharing',projectId=project)
            guest.wait(lambda s:s.get('endedShares'),'revocation')
            try: membership(guest.root,offer)
            except (OSError,ValueError): pass
            else: raise AssertionError('Revoked membership still has release access')
            assert installed(project)['digest']==offer['digest']
            uninstall(project)
            assert not installed(project)
            print('PASS guest request, Host approval, signed saved revision, deferred consent, P2P transfer, native install, receipt, revocation and uninstall',flush=True)
        finally:
            guest.close(); host.close()


if __name__=='__main__': main()


def check_interface():
    import tempfile
    from gi.repository import GLib
    from shell import Centaur
    package=Path(os.environ['CENTAUR_GTK_PACKAGE'])
    with tempfile.TemporaryDirectory(prefix='centaur-deploy-ui-') as temp:
        root=Path(temp)
        for env in ('HOME','XDG_DATA_HOME','XDG_CONFIG_HOME','XDG_CACHE_HOME'):
            target=root/env
            target.mkdir()
            os.environ[env]=str(target)
        workspace=root/'workspace'
        workspace.mkdir()
        app=Centaur(workspace,None,None)
        result=[]
        exceptions = []
        import sys
        hook = sys.excepthook
        def record(kind, value, traceback):
            exceptions.append(kind.__name__)
            hook(kind,value,traceback)
        sys.excepthook=record
        def start():
            app.navigate('apps')
            assert app.deployment.empty.get_visible()
            app.service.send('create',name='Native Tile Test')
            GLib.timeout_add(200,form)
            return False
        def form():
            if not app.project: return True
            app.deployment.form()
            assert app.targets['deploy-name'].get_text()=='Native Tile Test'
            assert app.targets['deploy-submit'].get_sensitive()
            app.targets['deploy-submit'].emit('clicked')
            app.targets['deploy-close'].emit('clicked')
            GLib.timeout_add(200,offer)
            return False
        def offer():
            if app.project.get('deployJob',{}).get('phase')=='failed':
                app.quit(); return False
            if 'app-not-now' not in app.targets: return True
            app.targets['app-not-now'].emit('clicked')
            app.navigate('apps')
            assert not app.deployment.empty.get_visible()
            assert any(row.has_css_class('deploy-card') for _,row,_,_,_ in app.message_widgets.values())
            assert len(app.deployment.cards.cards)==1
            result.append(True)
            app.quit()
            return False
        GLib.timeout_add(900,start)
        GLib.timeout_add_seconds(60,lambda:(app.quit(),False)[1])
        try:
            app.run([])
            assert result and not exceptions, 'Native Deploy flow did not finish cleanly: '+str(exceptions)
            print('PASS native empty state, Deploy form, close during preparation, Not now and available tile',flush=True)
        finally:
            sys.excepthook=hook
            if hasattr(app,'service'): app.service.close()
            subprocess.run([package/'bin/centaur-host','--stop','--data-dir',workspace],check=False,timeout=10)
    return 0
