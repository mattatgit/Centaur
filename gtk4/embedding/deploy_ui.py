"""Deploy and Apps use the existing project conversation and private collaboration service."""
import base64
import io
import os
from pathlib import Path
import re
import threading
from uuid import uuid4

from gi.repository import Gdk, Gio, GLib, Gtk, Pango, Rsvg
from agent_activity import caption
from deploy_device import contents, decide, decision, folder, local_apps, membership
from deploy_install import data_dir, install, uninstall
from deploy_release import HASH, app_id, deploy_system, local_deploy_system, read_limit, release_file, sha
from ui import ASSETS, OriginalSvg, ProjectGrid, WidthLimit, accessible, box, button, label, margins, picture
from v2_ui import ProjectStatusCard


def version(offer):
    return f"V{offer['version']} {offer['revision'][:7]}"


def illustration(filename, size):
    return OriginalSvg('deploy/'+filename, size)


def icon_png(path):
    import cairo
    from PIL import Image
    raw = read_limit(path, 6*1024*1024)
    out = io.BytesIO()
    if path.suffix.lower() == '.svg':
        # An in-memory handle has no base URI for external files.
        handle = Rsvg.Handle.new_from_data(raw)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 256, 256)
        rect = Rsvg.Rectangle()
        rect.x = rect.y = 0
        rect.height = rect.width = 256
        handle.render_document(cairo.Context(surface), rect)
        surface.write_to_png(out)
    else:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format != 'PNG' or image.size != (1024, 1024):
                raise ValueError('Choose an SVG or a 1024 × 1024 PNG.')
            image.convert('RGBA').resize((256, 256), Image.Resampling.LANCZOS).save(out, format='PNG')
    return out.getvalue()


class DeploymentView:
    def __init__(self, owner):
        self.owner = owner
        self.root = Path(owner.root)
        self.offers = {}
        self.local = local_apps()
        self.pending = {}
        self.receipts = {}
        self.seen_approvals = set()
        self.notified = set()
        self.recent_installs = set()
        self.update_form = None
        self.edit_project = None
        self.catalog_key = None
        self.cards = margins(ProjectGrid(), 40)
        scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.set_child(self.cards)
        page = Gtk.Overlay(css_classes=['panel'])
        page.set_child(scroll)
        self.empty = WidthLimit(ProjectStatusCard('No apps deployed yet','Create one in Projects → Deploy'),304,centred=True)
        self.empty.set_valign(Gtk.Align.CENTER)
        page.add_overlay(self.empty)
        owner.stack.add_named(page, 'apps')

    def report(self, offer, outcome):
        if offer['digest'] in self.offers:
            self.owner.service.send('deployOutcome', projectId=offer['project'], digest=offer['digest'], outcome=outcome)

    def refresh(self):
        self.offers = self.owner.data.get('apps', {})
        if self.edit_project and self.edit_project == self.owner.project.get('id'):
            self.edit_project = None
            GLib.idle_add(self.form)
        if self.update_form:
            self.update_form()
        for digest, offer in self.offers.items():
            if not offer['connected']:
                self.receipts.pop(digest,None)
                continue
            choice = decision(self.root,offer)
            if choice not in ('installed','uninstalled','failed','deferred','cancelled'): continue
            observed = offer.get('outcomes',{}).get(offer['member'])
            if choice=='installed' and self.local.get(offer['project'],{}).get('digest')!=digest: continue
            if observed != choice and self.receipts.get(digest) != (choice,observed):
                self.receipts[digest]=(choice,observed)
                self.report(offer,choice)
        for digest, pending in list(self.pending.items()):
            offer = self.offers.get(digest)
            if not offer or (offer['remote'] and not offer['connected']):
                pending['cancel'].set()
                if not pending['running']:
                    self.pending.pop(digest,None)
            elif not pending['running'] and release_file(folder(self.root, offer),digest).is_file():
                self.activate(offer)
        if self.owner.page == 'apps':
            self.render()
        GLib.idle_add(self.next_invitation)

    def latest(self):
        apps = {}
        for item in self.offers.values():
            if item['version'] > apps.get(item['project'], {}).get('version', 0):
                apps[item['project']] = item
        return apps

    def next_invitation(self):
        if self.owner.closing or self.owner.active_form:
            return False
        approvals = self.owner.data.get('deployApprovals', {})
        self.seen_approvals.intersection_update(p['deployJob']['id'] for p in approvals.values())
        for project, review in approvals.items():
            if review['deployJob']['id'] not in self.seen_approvals:
                self.form(approval_project=project)
                return False
        for offer in self.latest().values():
            key = offer['digest']
            if key in self.notified or not offer['connected'] or key in self.pending:
                continue
            if decision(self.root, offer) or self.local.get(offer['project'],{}).get('digest') == key:
                continue
            self.notified.add(key)
            self.confirm(offer)
            break
        return False

    def form(self, instructions=None, *, approval_project=None):
        shell = self.owner
        def displayed_project():
            return shell.data.get('deployApprovals', {}).get(approval_project, {}) if approval_project else shell.project
        project = displayed_project()
        if not project or project.get('appFormat') != 'gtk4-v1':
            return False
        project_key = project['id']
        job = (project.get('deployJob') or {})
        settings = (project.get('deploySettings') or {})
        remote = not approval_project and shell.data.get('remote')
        local_member = shell.data.get('participantId') if remote else 'host'
        if not remote and job.get('phase') == 'approval':
            self.seen_approvals.add(job['id'])
        form, card = shell.dialog('Deploy application', 408)
        card.add_css_class('deploy-form')
        fields = box(True, 10, 'deploy-fields')
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
        scroller.set_max_content_height(max(300, min(550, shell.window.get_height()-218)))
        scroller.set_child(fields)
        card.append(scroller)
        fields.append(label('App name'))
        name = Gtk.Entry(text=settings.get('name') or project['name'],max_length=100)
        fields.append(name)
        fields.append(label('App icon'))
        icon = button('',lambda:choose_icon(),tone='soft',width=56,height=56)
        encoded = settings.get('icon','')
        changed_icon = None
        def show_icon(raw=None):
            if raw:
                pic = Gtk.Picture.new_for_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(raw)))
                pic.set_size_request(36,36)
            else:
                pic = picture(ASSETS/'v2/dc3c7.png',36)
            icon.set_child(pic)
        show_icon(base64.b64decode(encoded) if encoded else None)
        iconrow = box(spacing=24,css='deploy-icon-row')
        icon.set_valign(Gtk.Align.CENTER)
        iconrow.append(icon)
        hint = label('Upload a 1024 × 1024px PNG or SVG file.','small muted',True)
        hint.set_hexpand(True)
        iconrow.append(hint)
        fields.append(iconrow)
        def choose_icon():
            chooser = Gtk.FileDialog(title='Choose an application icon')
            def chosen(dialog,response):
                nonlocal changed_icon
                try:
                    path = dialog.open_finish(response).get_path()
                    if not path or form.closed: return
                    raw = icon_png(Path(path))
                    changed_icon = base64.b64encode(raw).decode('ascii')
                    show_icon(raw)
                except GLib.Error as error:
                    if error.code not in (int(Gtk.DialogError.DISMISSED),int(Gtk.DialogError.CANCELLED)): shell.show_error(error.message)
                except (ValueError,OSError) as error:
                    shell.show_error(str(error))
            chooser.open(shell.window,None,chosen)
        fields.append(label('Version'))
        next_version = project.get('deployNextVersion', max([v['version'] for v in (project.get('releases') or {}).values()]+[0])+1)
        release_version = label('V'+str(job['version'] if job.get('active') else next_version),'deploy-version')
        fields.append(release_version)
        fields.append(label('Deploy to', 'deploy-target-label'))
        devices = box(True, 8)
        fields.append(devices)
        choices = {}
        roster = None
        default_targets = settings.get('targets', []) if settings.get('origin') == local_member else [local_member]

        def device_row(title, system, this, checked):
            eligible = bool(system)
            row = box(spacing=6,css='deploy-device-row')
            check = Gtk.ToggleButton(css_classes=['deploy-target'])
            check.set_size_request(32,32)
            mark = Gtk.Stack(hhomogeneous=True,vhomogeneous=True)
            ring = box(css='deploy-target-ring')
            ring.set_halign(Gtk.Align.CENTER); ring.set_valign(Gtk.Align.CENTER)
            mark.add_named(ring,'empty')
            mark.add_named(illustration('c57e9.svg',24),'checked')
            check.set_child(mark)
            def mark_target(toggle, artwork=mark):
                artwork.set_visible_child_name('checked' if toggle.get_active() else 'empty')
            check.connect('toggled',mark_target)
            check.set_active(checked and eligible)
            mark_target(check)
            accessible(check,'Deploy to '+title)
            check.set_sensitive(eligible)
            check.set_tooltip_text(system or 'Reconnect with a Deploy-capable Centaur to select this computer.')
            info = box(True,0)
            info.set_hexpand(True)
            info.set_valign(Gtk.Align.CENTER)
            device_name = label(title,'deploy-device-name')
            device_name.set_ellipsize(Pango.EllipsizeMode.END)
            info.append(device_name)
            arch_name = {'aarch64-linux':'ARM64 NixOS','x86_64-linux':'x86-64 NixOS'}.get(system,'System unknown')
            info.append(label(arch_name,'deploy-system'))
            row.append(info)
            if this:
                badge=label('This computer','deploy-local')
                badge.set_valign(Gtk.Align.CENTER)
                row.append(badge)
            row.append(check)
            devices.append(row)
            return check

        def sync_devices(current):
            nonlocal roster
            people = displayed_project().get('sharing', {}).get('participants') or []
            if not people and not remote:
                people = [dict(id='host', name='Host computer')]
            rows = []
            for person in people:
                member = person['id']
                title = person.get('displayName') or person.get('name') or ('Host' if member == 'host' else 'Guest')
                system = deploy_system(person.get('system'))
                if member == local_member and not person.get('system'):
                    system = local_deploy_system()
                rows.append((member, title, system))
            locked_targets = tuple(current['targets']) if current.get('active') else None
            signature = (rows, locked_targets)
            if roster == signature:
                return
            roster = signature
            selected = {k: v.get_active() for k, v in choices.items() if v.get_sensitive()}
            for member in choices:
                shell.targets.pop('deploy-target-' + member, None)
            choices.clear()
            while child := devices.get_first_child():
                devices.remove(child)
            for member, title, system in rows:
                checked = member in locked_targets if locked_targets is not None else selected.get(member, member in default_targets)
                check = device_row(title, system, member == local_member, checked)
                choices[member] = check
                shell.targets['deploy-target-' + member] = check
                check.connect('toggled', sync)

        fields.append(label('Additional instructions'))
        notes = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, css_classes=['deploy-notes'])
        notes.set_size_request(-1,68)
        notes.get_buffer().set_text(instructions if instructions is not None else settings.get('instructions',''))
        fields.append(notes)
        statusrow = box(spacing=8)
        dot = box(css='deploy-indicator working')
        dot.set_valign(Gtk.Align.CENTER); statusrow.append(dot)
        feedback = label('','small',True)
        statusrow.append(feedback); card.append(statusrow)
        row = box(spacing=12)
        row.set_halign(Gtk.Align.END)
        card.append(row)
        close = button('Cancel',lambda:shell.dismiss_dialog(form),tone='plain')
        row.append(close)
        request = str(uuid4())
        sent = False
        tracking = job['id'] if job.get('active') else None
        def submit():
            nonlocal sent,tracking
            current = (displayed_project().get('deployJob') or {})
            if current.get('active'):
                if current.get('phase')=='approval' and not remote:
                    shell.service.send('deploy',projectId=project_key,job=current['id'],approve=True)
                else:
                    shell.service.send('stopDeploy',projectId=project_key,job=current['id'])
                return
            if sent: return
            buf = notes.get_buffer()
            fields_to_send = dict(job=request,projectId=project_key,baseRevision=project['revision'],
                                  name=name.get_text().strip(),targets=[k for k,v in choices.items() if v.get_active()],
                                  instructions=buf.get_text(*buf.get_bounds(),False))
            if changed_icon is not None: fields_to_send['icon']=changed_icon
            tracking = request
            sent = shell.service.send('deploy',**fields_to_send)
            sync()
        action = button('Deploy now',submit,tone='dark')
        row.append(action)
        from ui import button_text
        def sync(*unused):
            nonlocal sent
            if form.closed: return
            if displayed_project().get('id') != project_key:
                shell.dismiss_dialog(form); return
            current = (displayed_project().get('deployJob') or {})
            if tracking and current.get('id')==tracking:
                sent=False
                if not current.get('active'):
                    shell.dismiss_dialog(form)
                    if current.get('phase')=='failed': shell.show_error(self.job_caption(current))
                    return
            if not tracking and current.get('phase') == 'approval' and not remote:
                shell.dismiss_dialog(form)
                return
            sync_devices(current)
            active = current.get('active',False)
            fields.set_sensitive(not (active or sent))
            feedback.set_text(self.job_caption(current) if active else ('Preparing application…' if sent else ''))
            statusrow.set_visible(active or sent)
            button_text(close,'Close' if active or sent else 'Cancel')
            approve = active and current['phase']=='approval' and not remote
            button_text(action,'Approve deployment' if approve else 'Stop deployment' if active else 'Deploy now')
            action.set_sensitive(not sent and bool(name.get_text().strip()) and any(v.get_active() for v in choices.values()) and
                                 (not active or local_member in ('host', current.get('origin'))))
        self.update_form = sync
        def closed():
            self.update_form = None
            for member in choices:
                shell.targets.pop('deploy-target-' + member, None)
        form.on_close = closed
        name.connect('changed',sync)
        shell.targets.update({'deploy-name':name,'deploy-submit':action,'deploy-close':close,'deploy-version':release_version})
        sync()
        form.present(close if job.get('active') else name)
        return False

    @staticmethod
    def job_caption(job):
        phase = job.get('phase')
        if phase in ('preparing','provisioning','validating','packaging'):
            return caption(dict(phase='deploy_'+phase,startedAt=job.get('startedAt')))
        return {'approval':'Waiting for Host approval…','cancelled':'Deployment stopped.','interrupted':'Deployment was interrupted.',
                'available':'Release available. Manage installation and updates in Apps.'}.get(phase,job.get('error','Preparing application…'))

    def job_card(self, column, message, body, head):
        project = self.owner.project
        job = (project.get('deployJob') or {})
        request = message.get('clientId')
        if job.get('id') != request: job = (project.get('deployJobs') or {}).get(request,{})
        if not job: return
        dot = box(css='deploy-indicator')
        dot.add_css_class('working' if job.get('active') else 'available' if job['phase']=='available' else 'failed')
        dot.set_valign(Gtk.Align.CENTER)
        head.append(dot)
        body.set_text(f"{job['name']} {version(job)}\n{self.job_caption(job)}")
        offer = self.offers.get(job.get('digest'))
        if job.get('active'):
            column.append(button('View deployment',self.form,tone='plain'))
        elif offer:
            here = self.local.get(offer['project'],{}).get('digest') == offer['digest']
            column.append(button('Open '+offer['name'] if here else 'Install application',
                                 lambda:self.open(offer) if here else self.confirm(offer),tone='plain'))
        outcomes = (project.get('releases') or {}).get(job.get('digest'),{}).get('outcomes',{})
        if outcomes:
            people = {p['id']:p.get('displayName') or p['name'] for p in project.get('sharing',{}).get('participants',[])}
            column.append(label(' · '.join((people.get(k,'Host' if k=='host' else 'Guest')+' — '+v) for k,v in outcomes.items()),'small muted',True))

    def confirm(self, offer, remove=False):
        shell = self.owner
        title = 'Please confirm uninstall' if remove else 'Are you ready to install this app?'
        name = offer['name']
        description = ('Only the app will be removed.\nYour source and documents will be kept.'
                       if remove else f'Centaur has deployed {name}.\nWould you like to install it now?')
        def later():
            if not remove:
                decide(self.root,offer,'deferred')
                self.report(offer,'deferred')
        def yes():
            if remove: self.work(offer,True)
            else: self.start(offer)
            return True
        form=shell.confirm_project_action(title,title,description,'Yes, uninstall' if remove else 'Yes, install',
                                          yes,'app',cancel_label='Cancel' if remove else 'Not now',
                                          on_cancel=later,destructive=remove)
        form.on_close = lambda:GLib.idle_add(self.next_invitation)
        shell.targets['app-not-now']=shell.targets['app-cancel']

    def start(self, offer):
        digest = offer['digest']
        if digest in self.pending: return
        offer = self.offers.get(digest,{})
        if not offer.get('connected'):
            self.owner.show_error('Reconnect to the project Host to install this release.'); return
        decide(self.root,offer,'install')
        task = dict(running=False,cancel=threading.Event())
        self.pending[digest] = task
        self.report(offer,'installing')
        if release_file(folder(self.root,offer),digest).is_file(): self.activate(offer)
        elif offer['remote']:
            self.owner.service.send('getRelease',projectId=offer['project'],digest=digest)
            def timeout():
                if self.pending.get(digest) is task and not task['running']:
                    self.finished(offer,'The transfer did not finish. Reconnect and retry.',False)
                return False
            GLib.timeout_add_seconds(30,timeout)
        else: self.finished(offer,'The local release file is missing.',False)
        self.render()

    def stop_install(self, offer):
        task=self.pending.get(offer['digest'])
        if not task: return
        task['cancel'].set()
        decide(self.root,offer,'cancelled')
        if not task['running']:
            self.pending.pop(offer['digest'],None)
            self.report(offer,'cancelled')
            self.render()

    def activate(self, offer):
        self.pending[offer['digest']]['running'] = True
        self.work(offer,False)

    def work(self, offer, remove):
        def execute():
            try:
                if remove: uninstall(offer['project'])
                else:
                    source,icon = contents(self.root,offer)
                    event = self.pending[offer['digest']]['cancel']
                    def authorise():
                        membership(self.root,offer)
                        if decision(self.root,offer) != 'install': raise ValueError('Installation consent changed.')
                    install(offer,source,icon,authorise,event.is_set)
                error = ''
            except Exception as exc:
                error = str(exc) if isinstance(exc,(ValueError,InterruptedError)) else 'Could not complete installation management. Check storage and retry.'
            GLib.idle_add(self.finished,offer,error,remove)
        threading.Thread(target=execute,daemon=True).start()

    def finished(self, offer, error, remove):
        task=self.pending.pop(offer['digest'],None)
        stopped=bool(task and task['cancel'].is_set() and error)
        self.local = local_apps()
        if offer['digest'] in self.offers:
            outcome = 'cancelled' if stopped else 'failed' if error else 'uninstalled' if remove else 'installed'
            decide(self.root,offer,outcome)
            self.report(offer,outcome)
        if self.owner.closing: return False
        if error and not stopped: self.owner.show_error(error)
        elif not error and not remove:
            self.recent_installs.add(offer['digest'])
            def settled():
                self.recent_installs.discard(offer['digest'])
                self.render()
                return False
            GLib.timeout_add_seconds(3,settled)
        self.render()
        if self.owner.project: self.owner.message_key=None; self.owner.refresh_messages()
        return False

    def open(self, offer):
        desktop = data_dir()/'applications'/(app_id(offer['project'])+'.desktop')
        entry = Gio.DesktopAppInfo.new_from_filename(str(desktop))
        try:
            if not entry or not entry.launch([],None): raise ValueError('The installed application could not be opened.')
        except (GLib.Error,ValueError) as exc: self.owner.show_error(str(exc))

    def source_directory(self, offer):
        digest = offer.get('digest', '')
        if not HASH.fullmatch(digest):
            return None
        # An installed generation retains the exact source even after disconnection.
        slots = [data_dir()/'centaur-apps'/app_id(offer['project'])/digest]
        if digest in self.offers:
            slots.append(folder(self.root, offer))
        for directory in slots:
            try:
                source = directory/'App.gtk.json'
                if source.is_file() and not source.is_symlink() and sha(read_limit(source, 256000)) == offer.get('sourceSHA256'):
                    return directory
            except (OSError, ValueError):
                continue
        return None

    def source(self, offer):
        path = self.source_directory(offer)
        if path:
            launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(str(path)))
            def opened(sender, result):
                try: sender.launch_finish(result)
                except GLib.Error as error: self.owner.show_error(error.message)
            launcher.launch(self.owner.window, None, opened)

    def edit(self, offer):
        if self.owner.project.get('id')==offer['project']: self.form()
        else:
            self.edit_project = offer['project']
            self.owner.open_project(offer['project'])

    def render(self):
        latest = self.latest()
        items = {**self.local,**latest}
        key = repr((items,self.local,sorted(self.pending),sorted(self.recent_installs)))
        if key==self.catalog_key: return
        self.catalog_key = key
        self.cards.clear()
        self.empty.set_visible(not items)
        for project,offer in sorted(items.items(),key=lambda x:x[1]['name'].casefold()):
            current = self.local.get(project,{})
            busy = offer['digest'] in self.pending
            same = current.get('digest') == offer['digest']
            status = ('Installing…' if busy else 'Installed' if same else 'Update available' if current else 'Available to install')
            if not busy and not same and offer.get('outcomes',{}).get(offer.get('member'))=='failed': status='Installation failed · Retry'
            card = box(True,0,'app-release-card')
            card.set_overflow(Gtk.Overflow.HIDDEN)
            hero = Gtk.Overlay()
            hero.set_size_request(-1,208)
            card.append(hero)
            details = box(spacing=16,css='app-release-details')
            card.append(details)
            menu = Gtk.MenuButton(css_classes=['meatball'],valign=Gtk.Align.CENTER)
            menu_art=OriginalSvg('v2/a7b49.svg',16)
            menu_art.set_content_height(4)
            menu.set_child(menu_art)
            accessible(menu,'Application options')
            actions = box(True,0)
            pop = Gtk.Popover(has_arrow=False,css_classes=['project-menu'])
            pop.set_child(actions); menu.set_popover(pop)
            def action(text, callback, enabled, pop=pop, actions=actions):
                def invoke(): pop.popdown(); callback()
                item=button(text,invoke,tone='plain',height=24)
                item.get_child().set_halign(Gtk.Align.START)
                item.set_sensitive(enabled); actions.append(item)
                return item
            action('Edit',lambda o=offer:self.edit(o),project in latest)
            source_item = action('Show source',lambda o=offer:self.source(o),False)
            def check_folder(p, unused, o=offer, item=source_item):
                if p.get_visible(): item.set_sensitive(self.source_directory(o) is not None)
            pop.connect('notify::visible', check_folder)
            repo=offer.get('repo','')
            action('Open repo',lambda url=repo:Gtk.UriLauncher.new(url).launch(self.owner.window,None,None),bool(re.fullmatch(r'https://github\.com/[\w.-]+/[\w.-]+',repo)))
            action('Uninstall',lambda o=current:self.confirm(o,True),bool(current))
            image = data_dir()/'centaur-apps'/app_id(project)/'current/icon.png'
            preview=offer.get('iconPreview','')
            if preview and len(preview)<=40000:
                try:
                    raw=base64.b64decode(preview,validate=True)
                    texture=Gdk.Texture.new_from_bytes(GLib.Bytes.new(raw))
                    art=Gtk.Picture.new_for_paintable(texture)
                    art.set_size_request(80,80)
                except (GLib.Error,ValueError):
                    art=picture(ASSETS/'v2/dc3c7.png',80)
            else:
                art=picture(image if current and image.is_file() else ASSETS/'v2/dc3c7.png',80)
            art.set_size_request(122,122)
            art.set_halign(Gtk.Align.CENTER); art.set_valign(Gtk.Align.CENTER)
            hero.set_child(box())
            if current:
                open_button=button('',lambda o=current:self.open(o),tone='plain')
                open_button.add_css_class('app-tile-control')
                open_button.set_child(art)
                open_button.set_halign(Gtk.Align.CENTER); open_button.set_valign(Gtk.Align.CENTER)
                accessible(open_button,'Open '+current['name'])
                open_button.set_tooltip_text('Open '+current['name'])
                hero.add_overlay(open_button)
            else:
                hero.add_overlay(art)
            badge=label(status,'app-release-status')
            if same or current: badge.add_css_class('available')
            if status.startswith('Installation failed'): badge.add_css_class('failed')
            badge.set_halign(Gtk.Align.END); badge.set_valign(Gtk.Align.START)
            badge.set_margin_top(8); badge.set_margin_end(8)
            hero.add_overlay(badge)
            if same:
                activity_icon='2f197.svg' if offer['digest'] in self.recent_installs else '7b823.svg'
            else:
                activity_icon='0fd85.svg' if busy else 'f407f.svg'
            def control(o=offer,waiting=busy,is_current=same):
                if waiting: self.stop_install(o)
                elif is_current: self.open(o)
                else: self.confirm(o)
            item=button('',control,tone='plain',width=24,height=24)
            item.add_css_class('app-tile-control')
            item.set_child(illustration(activity_icon,24))
            item.set_valign(Gtk.Align.CENTER)
            accessible(item,'Stop installation' if busy else 'Open application' if same else 'Install release')
            item.set_tooltip_text('Stop installation' if busy else 'Open application' if same else 'Install release')
            item.set_sensitive(same or busy or offer.get('connected',False))
            details.append(item)
            text=box(True,5)
            text.set_hexpand(True); text.set_valign(Gtk.Align.CENTER)
            name=label(offer['name'],'project-title')
            name.set_ellipsize(Pango.EllipsizeMode.END)
            text.append(name)
            meta=box(spacing=8)
            meta.append(label('GTK4 app','project-meta muted'))
            meta.append(label(version(offer),'app-release-version'))
            text.append(meta)
            details.append(text); details.append(menu)
            self.cards.append(card)
