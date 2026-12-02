"""Device-local setup presentation shared by Projects, Settings and the modal."""
from gi.repository import Gtk
from ui import ASSETS, box, button, button_text, label, original, picture
from v2_ui import field, form_card


def transfer_text(done, total):
    if total:
        return f'{done / 1_000_000:.1f} of {total / 1_000_000:.1f} MB'
    return f'{done / 1_000_000:.1f} MB downloaded' if done else ''


class SetupRow:
    def __init__(self, setup, modal=False):
        self.modal = modal
        self.widget = box(spacing=8, css='agent-install-row')
        self.widget.set_size_request(-1, 64)
        self.widget.append(original('agent-setup.svg', 32))
        column = box(True, 3)
        column.set_hexpand(True)
        column.set_valign(Gtk.Align.CENTER)
        self.widget.append(column)
        header = box(spacing=6)
        self.title = label('', 'agent-install-title', True)
        self.title.set_hexpand(True)
        header.append(self.title)
        self.count = label('', 'small muted')
        header.append(self.count)
        column.append(header)
        self.detail = label('', 'small muted', True)
        column.append(self.detail)
        self.bar = Gtk.ProgressBar(css_classes=['setup-progress'])
        column.append(self.bar)
        self.action = button('Install', setup.row_action, height=32)
        if not modal:
            self.widget.add_css_class('settings-action-row')
            self.action.add_css_class('settings-inline-action')
        self.action.set_valign(Gtk.Align.CENTER)
        self.widget.append(self.action)

    def render(self, runtime, job):
        phase = job['phase']
        running = job['active']
        broken = runtime.get('status') == 'brokenExplicit'
        installed = runtime.get('status') == 'ready'
        title, detail = 'Set up the agent on this device', 'Installs OMP on this device'
        action, enabled = 'Install', job['available']
        if running:
            title = {'downloading':'Downloading…', 'verifying':'Verifying…',
                     'activating':'Installing…'}.get(phase, 'Preparing installation…')
            if phase == 'downloading' and job.get('message') == 'Checking the signed agent download…':
                title = 'Checking the signed download…'
            if phase == 'downloading' and not job['cancellable']:
                title = 'Cancelling…'
            detail, action, enabled = '', 'Cancel', job['cancellable']
        elif broken:
            title, detail, action, enabled = 'Check your agent runtime', runtime['message'], 'Recheck', True
        elif installed:
            title = 'Centaur agent installed'
            version = runtime.get('version') or job.get('version')
            detail = ('Connect an LLM account and choose a model in Settings' if self.modal else
                      f'OMP {version}' if version else 'OMP is available on this device')
        elif phase in ('failed', 'cancelled'):
            title = 'Could not install the agent' if phase == 'failed' else 'Installation cancelled'
            detail, action = job.get('message') or '', 'Retry'
        elif not enabled:
            detail = job.get('message') or 'The verified agent download is currently unavailable.'
        elif runtime.get('status') == 'incompatible':
            detail = runtime['message']
        elif job.get('bytesTotal'):
            detail = f'Estimated download: {job["bytesTotal"] / 1_000_000:.1f} MB'
        self.title.set_text(title)
        self.detail.set_text(detail)
        self.detail.set_visible(bool(detail))
        (self.detail.add_css_class if phase == 'failed' or broken else self.detail.remove_css_class)('error')
        count = transfer_text(job['bytesDone'] or 0, job['bytesTotal']) if phase == 'downloading' else ''
        self.count.set_text(count)
        self.count.set_visible(bool(count))
        self.bar.set_visible(running)
        if running:
            if phase == 'downloading' and job['bytesTotal']:
                self.bar.set_fraction(min(1, (job['bytesDone'] or 0) / job['bytesTotal']))
            else:
                self.bar.pulse()
        if (not runtime.get('status') or phase == 'discovering') and not running and not installed:
            self.detail.set_text('Checking for an existing agent…')
            enabled = False
        self.action.set_visible((not installed or running) and (not self.modal or running))
        button_text(self.action, action)
        self.action.set_sensitive(enabled)
        return action, enabled


class AgentSetup:
    def __init__(self, owner, install):
        self.owner = owner
        self.install = install
        self.settings_row = SetupRow(self)
        self.modal = self.modal_row = None
        self.previous_phase = None
        self.discovering = False
        self.previous_state = None
        self.interrupted = {}

    @property
    def runtime(self):
        return self.owner.data.get('localAgentRuntime', {})

    def ready(self):
        return self.runtime.get('status') == 'ready' and self.owner.settings.model_ready()

    def row_action(self):
        job = self.install.snapshot()
        if job['active']:
            if job['cancellable']:
                self.install.cancel()
        elif self.runtime.get('status') == 'brokenExplicit':
            self.owner.service.send('refreshAgentRuntime')
        elif not self.discovering and self.runtime.get('status') in ('missing', 'incompatible') and job['available']:
            self.install.start()
        self.refresh()

    def projects_action(self):
        if self.ready():
            self.owner.new_project()
        elif self.runtime.get('status') == 'ready' and not self.install.snapshot()['active']:
            self.owner.settings.open_models()
        else:
            self.show_install()

    def refresh(self, snapshot_received=False):
        owner = self.owner
        job = self.install.snapshot()
        runtime = self.runtime
        phase = job['phase']
        if snapshot_received:
            self.discovering = False
        if phase == 'installed' and self.previous_phase != phase:
            self.discovering = True
            owner.service.send('refreshAgentRuntime')
        self.previous_phase = phase
        if phase == 'installed' and runtime.get('status') != 'ready':
            job['phase'] = 'discovering' if self.discovering else 'idle'
        ready = self.ready()
        has_projects = bool(owner.data.get('projects'))
        state = (job.copy(), runtime.copy(), ready, has_projects, self.modal)
        if state == self.previous_state and not job['active']:
            return
        self.previous_state = state
        main = owner.targets['create-main']
        button_text(main, 'Create' if ready else 'Set up agent')
        owner.targets['project-menu'].set_visible(ready)
        main.get_child().set_halign(Gtk.Align.START if ready else Gtk.Align.CENTER)
        (main.remove_css_class if ready else main.add_css_class)('setup-only')
        main.centaur_label.set_size_request(39 if ready else -1, 16)
        main.set_size_request(64 if ready else 96, 32)
        owner.empty_projects.status.set_text('Create, import or join one' if ready else
            'Set up your agent to start building.')
        owner.empty_join.set_visible(not ready)
        owner.join_shortcut.set_visible(not ready and has_projects)
        owner.empty_projects.status.set_justify(Gtk.Justification.CENTER)
        available_runtime = runtime.get('status') == 'ready'
        self.settings_row.widget.set_visible(not ready or job['active'])
        self.settings_row.render(runtime, job)
        owner.settings.set_provider_visibility(available_runtime)
        if self.modal_row:
            action, enabled = self.modal_row.render(runtime, job)
            if job['active']:
                action, enabled = 'Installing…', False
            elif available_runtime:
                action, enabled = 'Go to Settings', True
            button_text(self.modal_action, action)
            self.modal_action.set_sensitive(enabled)

    def show_install(self):
        owner = self.owner
        modal, contents, footer = form_card(owner, 'An agent is needed to build apps')
        self.modal, self.modal_row = modal, SetupRow(self, modal=True)
        field(contents, 'Install your agent', self.modal_row.widget)
        later = button('Not now', lambda: owner.dismiss_dialog(modal), tone='plain', width=69)
        footer.append(later)
        def primary():
            if self.runtime.get('status') == 'ready':
                owner.dismiss_dialog(modal)
                owner.settings.open_models()
            else:
                self.row_action()
        self.modal_action = button('Install', primary, tone='dark', width=104)
        footer.append(self.modal_action)
        owner.targets.update({'setup-install': self.modal_action, 'setup-later': later,
                              'setup-cancel-transfer': self.modal_row.action})
        def closed():
            self.modal = self.modal_row = None
            for key in ('setup-install', 'setup-later', 'setup-cancel-transfer'):
                owner.targets.pop(key, None)
        modal.on_close = closed
        self.refresh()
        modal.present(later)

    def resume_form(self, key):
        form = self.interrupted.pop(key, None)
        if form:
            self.owner.active_form = form
            form.present()
        return bool(form)

    def close(self):
        for form in self.interrupted.values():
            form.destroy()
        self.interrupted.clear()

    def require(self, form_key=None):
        if self.ready():
            return True
        owner = self.owner
        if form_key is not None and owner.active_form:
            previous = owner.active_form
            self.interrupted[form_key] = previous
            previous.root.set_visible(False)
            owner.active_form = None
        modal, card = owner.dialog('Please set up your Centaur agent', 288)
        owner.clear(card)
        card.add_css_class('agent-required')
        card.set_spacing(0)
        hero = box(css='agent-required-hero')
        hero.set_size_request(-1, 128)
        mark = picture(ASSETS/'v2/dc3c7.png', 72)
        mark.set_valign(Gtk.Align.CENTER)
        mark.set_halign(Gtk.Align.CENTER)
        mark.set_hexpand(True)
        hero.append(mark)
        card.append(hero)
        title = label('Please set up your Centaur agent', 'dialog-title', True)
        title.set_margin_top(24)
        title.set_xalign(.5)
        card.append(title)
        text = ('Connect an LLM account and choose a model in Settings.' if self.runtime.get('status') == 'ready'
                else 'Centaur needs to install some components to enable your agent')
        detail = label(text, 'agent-required-copy', True)
        detail.set_justify(Gtk.Justification.CENTER)
        detail.set_margin_start(24)
        detail.set_margin_end(24)
        detail.set_margin_top(6)
        card.append(detail)
        row = box(spacing=16)
        row.set_halign(Gtk.Align.CENTER)
        row.set_margin_top(18)
        row.set_margin_bottom(24)
        card.append(row)
        later = button('Not now', lambda: owner.dismiss_dialog(modal), width=112)
        def settings():
            modal.after_dismiss = None
            owner.dismiss_dialog(modal)
            owner.settings.open_models()
        go = button('Open Settings', settings, tone='dark', width=112)
        row.append(later)
        row.append(go)
        if form_key is not None:
            modal.after_dismiss = lambda: self.resume_form(form_key)
        owner.targets.update({'agent-required-settings': go, 'agent-required-later': later})
        modal.present(later)
        return False
