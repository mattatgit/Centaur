"""Small Settings surface; the detached updater owns installation and recovery."""
import os
from pathlib import Path
import subprocess
import threading
import time
import uuid
from gi.repository import GLib, Gtk, Pango
from ui import ASSETS,box,button,label,accessible,picture
from v2_ui import UpdateIcon
from updater import check_update,installation_busy,process_identity,read_json,state_path,write_json
from download_progress import status_message
from build_display import compact_version


class UpdateControls:
    def __init__(self,owner,section):
        self.owner=owner; self.manifest=None; self.checking=False; self.checked=False
        self.work=None; self.process=None; self.handed_off=False; self.ready_written=False; self.restored=False
        self.check_focus=False
        self.next_check=time.monotonic()+2
        self.notice_until=0
        self.result=None
        self.fraction=0.; self.operation=''
        self.hovered=False
        self.confirmation=None
        self.starting=bool(os.environ.get('CENTAUR_UPDATE_STARTING'))
        self.resume=read_json(owner.update_session/'resume.json') if owner.update_session else {}
        self.restore_page_pending=bool(owner.update_session)
        self.running=compact_version(owner.version())
        self.version=label(self.running,'sidebar-version-text')
        self.version.set_xalign(.5); self.version.set_justify(Gtk.Justification.CENTER)
        self.chip=Gtk.Button(css_classes=['sidebar-version'])
        self.chip.set_child(self.version); self.chip.connect('clicked',lambda *_:owner.settings.open_app())
        self.chip.set_margin_top(4); self.chip.set_margin_end(4)
        self.chip_slot=Gtk.Overlay(halign=Gtk.Align.START); self.chip_slot.set_child(self.chip)
        self.dot=box(css='update-dot'); self.dot.set_can_target(False)
        self.dot.set_halign(Gtk.Align.END); self.dot.set_valign(Gtk.Align.START)
        self.chip_slot.add_overlay(self.dot)
        self.row=box(spacing=16,css='settings-update-row')
        self.icon=UpdateIcon(); self.row.append(self.icon)
        self.status=label('','settings-update-caption')
        self.status.set_selectable(True)
        self.status.set_hexpand(True); self.status.set_ellipsize(Pango.EllipsizeMode.END)
        self.status.set_width_chars(1); self.row.append(self.status)
        self.button=Gtk.Button(css_classes=['settings-update-action'],valign=Gtk.Align.CENTER)
        self.button.set_cursor_from_name('default'); self.button.connect('clicked',lambda *_:self.clicked())
        self.row.append(self.button); section.append(self.row)
        motion=Gtk.EventControllerMotion()
        motion.connect('enter',lambda *_:self.row_hover(True)); motion.connect('leave',lambda *_:self.row_hover(False))
        self.row.add_controller(motion)
        self.button.connect('notify::has-focus',lambda *_:self.render())
        owner.targets.update({'update-app':self.button,'settings-update-row':self.row,'update-art':self.icon,
                              'version-chip':self.chip,'update-badge':self.dot,'update-caption':self.status})
        if owner.update_session:
            self.work=owner.update_session
            self.operation=read_json(self.work/'status.json').get('message','Starting the updated app…')
        self.render()

    def compact_chip(self,compact):
        text=self.running.replace(' ','\n',1) if compact else self.running
        if self.version.get_text()!=text: self.version.set_text(text)

    def row_hover(self,inside):
        self.hovered=inside; self.render()

    def render(self):
        available=bool(self.manifest)
        busy=bool(self.work or self.process or self.starting)
        icon='available' if available else 'idle'
        caption=self.running+' is installed'
        action='Update' if available else 'Check for updates'
        tint=False
        if busy:
            icon='progress'; caption=self.operation or 'Preparing the update…'; action='Update'
        elif self.checking:
            caption='Checking for updates…'
        elif self.result=='complete':
            icon='complete'; caption='Updated to '+self.running; action='Update'
        elif self.result in ('check-error','install-error'):
            action='Retry'; caption=self.operation
        elif self.result=='current':
            caption='No update is available'
        elif available and self.hovered:
            caption=compact_version(self.manifest['version'].removeprefix('Centaur GTK4 '))+' is available'
            tint=True
        self.icon.set_state(icon,self.fraction if busy else 0.)
        if self.status.get_text()!=caption: self.status.set_text(caption)
        self.status.set_tooltip_text(caption if self.result in ('check-error','install-error') else None)
        (self.status.add_css_class if tint else self.status.remove_css_class)('available')
        self.dot.set_visible(available)
        accessible(self.chip,'Running '+self.running+(' · Update available' if available else ''),'Open App settings')
        if self.button.get_label()!=action:
            self.button.set_label(action)
            self.button.set_size_request(114 if action=='Check for updates' else 56,32)
        self.button.set_sensitive(not (self.checking or busy or self.result=='complete'))
        if available: accessible(self.button,action,compact_version(self.manifest['version'].removeprefix('Centaur GTK4 '))+' is available')
        else: accessible(self.button,action,'')

    def check(self,manual=False):
        if self.checking or self.process or self.starting or self.work: return
        if self.confirmation and self.confirmation.get_visible(): return
        self.result=None
        self.check_focus=self.owner.window.get_focus()==self.button
        self.checked=True; self.checking=True
        self.next_check=time.monotonic()+900
        self.render()
        def worker():
            try:
                manifest=check_update(os.environ.get('CENTAUR_GTK4_BUILD_ID','dev'),int(os.environ.get('CENTAUR_GTK4_SOURCE_TIME','0')))
                GLib.idle_add(self.checked_result,manifest,None,manual)
            except Exception as error: GLib.idle_add(self.checked_result,None,str(error),manual)
        threading.Thread(target=worker,daemon=True).start()

    def checked_result(self,manifest,error,manual):
        if self.owner.closing: return False
        self.checking=False
        if error:
            self.result='check-error'; self.operation=error
        else:
            self.manifest=manifest
            if manual and not manifest:
                self.result='current'; self.notice_until=time.monotonic()+5
        self.render()
        if self.check_focus and self.owner.window.get_focus() is None: self.button.grab_focus()
        self.check_focus=False
        return False

    def clicked(self):
        if self.checking or self.process or self.starting or self.work or self.result=='complete': return
        if not self.manifest or self.result=='check-error': self.check(manual=True); return
        if self.confirmation and self.confirmation.get_visible(): return
        owner=self.owner; manifest=dict(self.manifest)
        dialog,card=owner.dialog('Restart Centaur to update?',288); self.confirmation=dialog
        owner.clear(card); card.add_css_class('restart-dialog'); card.set_spacing(0); card.set_overflow(Gtk.Overflow.HIDDEN)
        hero=Gtk.Overlay(css_classes=['restart-hero']); hero.set_size_request(-1,128); hero.set_child(box())
        clay=picture(ASSETS/'v2/dc3c7.png',72); clay.set_halign(Gtk.Align.CENTER); clay.set_valign(Gtk.Align.CENTER)
        hero.add_overlay(clay); card.append(hero)
        title=label('Restart Centaur to update?','dialog-title',True); title.set_xalign(.5)
        title.set_size_request(-1,21); title.set_margin_top(25); card.append(title)
        text=label('Centaur will restart after downloading,\nare you ready to update?','restart-description',True)
        text.set_xalign(.5); text.set_justify(Gtk.Justification.CENTER); text.set_size_request(-1,44); text.set_margin_top(4); card.append(text)
        row=box(spacing=16); row.set_margin_top(10); row.set_margin_bottom(24); row.set_margin_start(24); row.set_margin_end(24); card.append(row)
        cancel=button('Not now',lambda:owner.dismiss_dialog(dialog),tone='soft',width=112); row.append(cancel)
        def confirmed():
            owner.dismiss_dialog(dialog)
            self.start_update(manifest)
        confirm=button('Yes, update',confirmed,tone='dark',width=112); row.append(confirm)
        dialog.on_close=lambda:setattr(self,'confirmation',None)
        owner.targets.update({'update-cancel':cancel,'update-confirm':confirm,'update-confirmation-clay':clay})
        dialog.present(); cancel.grab_focus()

    def start_update(self,manifest):
        if self.checking or self.process or self.starting or self.work: return
        if self.blocked():
            self.show_failure('Finish the current work before updating.'); return
        owner=self.owner
        self.result=None; self.fraction=0.
        try:
            if installation_busy():
                self.show_failure('Another installation or update is in progress. Try again when it finishes.'); return
            base=state_path(); base.mkdir(parents=True,exist_ok=True,mode=0o700)
            self.work=base/('run-'+uuid.uuid4().hex); self.work.mkdir(mode=0o700)
            package=os.environ['CENTAUR_GTK_PACKAGE']
            write_json(self.work/'manifest.json',manifest)
            write_json(self.work/'request.json',{'dataDir':str(owner.root),'package':package,
                       'originPage':owner.page,
                       'parentPid':os.getpid(),'parentIdentity':process_identity(os.getpid()),
                       'reportDir':str(owner.reports) if owner.reports else None,
                       'omp':os.environ.get('CENTAUR_AGENT','')})
            write_json(self.work/'status.json',{'phase':'starting','message':'Preparing the update…'})
            with (self.work/'helper.log').open('a') as log:
                self.process=subprocess.Popen([package+'/bin/centaur-gtk4-update','--transaction',str(self.work)],
                                              stdin=subprocess.DEVNULL,stdout=log,stderr=log,
                                              start_new_session=True,close_fds=True)
            self.operation='Preparing the update…'; self.render()
        except (OSError,ValueError,KeyError) as error:
            self.process=None; self.work=None
            self.show_failure('Could not start the updater. '+str(error))

    def show_failure(self,message):
        self.operation=message; self.result='install-error'; self.render()

    def blocked(self):
        owner=self.owner
        return bool(owner.data.get('updateBlocked') or owner.data.get('busy') or owner.data.get('joining') or
                    owner.data.get('inviting') or owner.pending_message or owner.points or owner.active_form or
                    getattr(getattr(owner,'comment',None),'phase','idle')!='idle' or
                    not owner.data.get('connected') or owner.project.get('queueCount'))

    def restore(self):
        owner=self.owner
        if not owner.update_session or not owner.data.get('connected') or not owner.data.get('snapshotReady'): return
        if self.restored:
            if self.restore_page_pending and (not self.resume.get('projectId') or owner.project.get('id')==self.resume['projectId']):
                self.restore_page_pending=False; owner.navigate(self.resume.get('page','settings'))
            return
        resume=self.resume
        owner.drafts=resume.get('drafts',{})
        project=resume.get('projectId')
        if project and not any(p['id']==project for p in owner.data.get('projects',[])): return
        self.restored=True
        if project: owner.open_project(project)
        owner.navigate(resume.get('page','settings'))
        if not project: self.restore_page_pending=False

    def tick(self):
        self._tick()
        if self.result in ('complete','current') and time.monotonic()>=self.notice_until:
            self.result=None; self.render()

    def record_completion(self,receipt):
        if receipt.get('version','').removeprefix('Centaur GTK4 ')!=self.owner.version():
            self.show_failure('Could not confirm the running update. Check for updates again.')
            return
        self.manifest=None; self.result='complete'; self.checked=True
        self.notice_until=time.monotonic()+8
        self.next_check=time.monotonic()+900

    def progress(self,value):
        phase=value.get('phase','')
        done=value.get('downloadBytes'); total=value.get('totalBytes')
        measured=isinstance(total,int) and total>0 and isinstance(done,int) and 0<=done<=total
        if phase=='downloading':
            self.fraction=done/total if measured else 0.
        if phase=='verifying' and measured: self.fraction=done/total
        if phase=='downloading' and measured and not value.get('downloadStage'):
            if total>=100000:
                self.operation=f'Downloading {done/1e6:.1f} of {total/1e6:.1f}MB'
            else:
                self.operation=f'Downloading {done:,} of {total:,} bytes'
        else:
            captions={'verifying':'Verifying…','installing':'Installing…','ready':'Waiting to restart…','restarting':'Restarting…'}
            if phase=='downloading' and not value.get('downloadStage') and isinstance(done,int) and done>0 and not measured:
                self.operation=f'Downloaded {done/1e6:.1f} MB' if done>=100000 else f'Downloaded {done:,} bytes'
                return
            self.operation=captions.get(phase) or status_message(value,time.monotonic()) or 'Preparing the update…'

    def _tick(self):
        owner=self.owner
        if time.monotonic()>=self.next_check and not (self.checking or self.process or self.starting): self.check()
        expected=self.resume.get('projectId')
        if (owner.update_session and not self.ready_written and self.restored and owner.window.get_mapped()
            and owner.data.get('connected') and owner.data.get('snapshotReady')
            and (not expected or owner.project.get('id')==expected)):
            self.ready_written=True
            write_json(owner.update_session/'ready.json',{'pid':os.getpid(),'buildId':os.environ.get('CENTAUR_GTK4_BUILD_ID','dev'),'connected':True})
        if self.starting:
            owner.root_overlay.get_child().set_sensitive(False)
            if self.ready_written and not owner.data.get('updateHeld'):
                self.starting=False; owner.root_overlay.get_child().set_sensitive(True)
        if not self.work: return
        value=read_json(self.work/'status.json'); phase=value.get('phase')
        if phase=='complete' and self.starting:
            self.operation='Finishing restart…'; self.render()
            return
        self.progress(value)
        self.render()
        if self.process and phase=='ready' and not self.handed_off:
            if self.blocked(): return
            self.handed_off=True
            buffer=owner.editor.get_buffer(); drafts=dict(owner.drafts)
            if owner.project: drafts[owner.project['id']]=buffer.get_text(buffer.get_start_iter(),buffer.get_end_iter(),False)
            write_json(self.work/'approve.json',{'approved':True,'resume':{'projectId':owner.project.get('id'),'drafts':drafts,'page':owner.page}})
            owner.quit()
        elif ((self.process and self.process.poll() is not None) or
              (not self.process and phase in ('complete','recovered','failed','recovery-required'))):
            self.process=None; self.work=None; self.fraction=0.
            if phase=='complete': self.record_completion(value)
            elif phase in ('failed','recovered','recovery-required'): self.show_failure(self.operation)
            else: self.show_failure('The update stopped. Your installed version is preserved.')
            self.render()
