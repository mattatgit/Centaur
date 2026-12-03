"""Device-local setup presentation for Projects and Settings."""
from gi.repository import Gtk
from ui import accessible, box, button, button_text, label, original


def transfer_text(done, total):
    if total:
        return f'{done / 1_000_000:.1f} of {total / 1_000_000:.1f} MB'
    return f'{done / 1_000_000:.1f} MB downloaded' if done else ''


class SetupRow:
    def __init__(self, setup):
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
            detail = f'OMP {version}' if version else 'OMP is available on this device'
        elif phase in ('failed', 'cancelled'):
            title = 'Could not install the agent' if phase == 'failed' else 'Installation cancelled'
            detail = job.get('message') or ''
            if detail.rstrip('.').casefold() == title.casefold():
                detail = ''
            action = 'Retry'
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
        measured = running and phase == 'downloading' and bool(job['bytesTotal'])
        self.bar.set_visible(measured)
        if measured:
            self.bar.set_fraction(min(1, (job['bytesDone'] or 0) / job['bytesTotal']))
        if (not runtime.get('status') or phase == 'discovering') and not running and not installed:
            self.detail.set_text('Checking for an existing agent…')
            enabled = False
        self.action.set_visible(not installed or running)
        button_text(self.action, action)
        self.action.set_sensitive(enabled)


class AgentSetup:
    def __init__(self, owner, install):
        self.owner = owner
        self.install = install
        self.settings_row = SetupRow(self)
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
        else:
            self.owner.settings.open_models()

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
        state = (job.copy(), runtime.copy(), ready)
        if state == self.previous_state and not job['active']:
            return
        self.previous_state = state
        main = owner.targets['create-main']
        button_text(main, 'Create' if ready else 'Set up agent')
        accessible(owner.targets['project-menu'], 'Create, import or join a project' if ready else 'Set up agent or join a project')
        owner.targets['setup-option'].set_visible(not ready)
        owner.targets['create'].set_visible(ready)
        owner.targets['import'].set_visible(ready)
        main.centaur_label.set_size_request(39 if ready else -1, 16)
        main.set_size_request(64 if ready else 96, 32)
        if ready:
            owner.empty_projects.status.set_text('Create, import or join one')
        else:
            owner.empty_projects.status.set_markup('<a href="centaur:join">Join a project</a> or set up your agent to start')
        owner.empty_projects.status.set_justify(Gtk.Justification.CENTER)
        available_runtime = runtime.get('status') == 'ready'
        self.settings_row.widget.set_visible(not ready or job['active'])
        self.settings_row.render(runtime, job)
        owner.settings.set_provider_visibility(available_runtime)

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
            previous.suspend()
            owner.active_form = None
        owner.settings.open_models()
        return False
