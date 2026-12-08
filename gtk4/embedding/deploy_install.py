"""Local, consent-driven activation. Shared project data is never an installation directory."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time
import uuid

from deploy_release import ABI, HASH, MANIFEST, app_id, atomic_file, encode, fsync_dir, local_deploy_system, read_limit, sha


def runtime_config(cancelled=None, progress=None):
    config = json.loads(MANIFEST.read_bytes())
    runtime = Path(config['runtime'])
    system = local_deploy_system()
    if (config['version'] != 1 or config['abi'] != ABI or not system or config['system'] != system
            or runtime.parent != Path('/nix/store') or not re.fullmatch(r'[0-9a-z]{32}-centaur-standalone-gtk4-[0-9.]+',runtime.name)):
        raise ValueError('This computer requires a compatible native application runtime.')
    if not runtime.is_dir():
        if progress: progress('provisioning')
        nix = ['/run/current-system/sw/bin/nix','--extra-experimental-features','nix-command',
               '--option','require-sigs','true','--option','extra-trusted-public-keys',config['cacheKey']]
        # Copy an exact public output. No expression, source build or private release is supplied to Nix.
        for command in ([*nix,'copy','--from',config['cache'],str(runtime)],
                        [*nix,'store','verify','--sigs-needed','1',str(runtime)]):
            with subprocess.Popen(command,start_new_session=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL) as child:
                try:
                    limit = time.monotonic()+180
                    while child.poll() is None:
                        if cancelled and cancelled(): raise InterruptedError('Runtime preparation stopped.')
                        if time.monotonic()>=limit: raise TimeoutError('Runtime download timed out.')
                        time.sleep(.1)
                    if child.returncode:
                        raise ValueError('The signed native runtime is unavailable. Retry after it is provisioned.')
                finally:
                    if child.poll() is None:
                        with contextlib.suppress(ProcessLookupError): os.killpg(child.pid,signal.SIGKILL)
    if runtime.resolve(strict=True)!=runtime or not (runtime/'bin/standalone-launch').is_file():
        raise ValueError('The approved native runtime could not be verified.')
    measured = subprocess.run(['/run/current-system/sw/bin/nix','--extra-experimental-features','nix-command',
                               'hash','path',str(runtime)],check=True,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=20)
    if measured.stdout.decode('ascii').strip()!=config['narHash']:
        raise ValueError('The installed runtime differs from the reviewed native package.')
    return config


class NativeCheckError(ValueError):
    def __init__(self, code):
        super().__init__('The saved application failed native GTK validation. Ask @build to correct the app.')
        self.code = code


def validate(config, identity, source, cancelled=None, *, inspect_documents=False, worker_stderr=subprocess.DEVNULL, worker_stdout=subprocess.DEVNULL):
    unit = 'centaur-deploy-' + uuid.uuid4().hex + '.scope'
    command = [config.get('systemdRun', '/run/current-system/sw/bin/systemd-run'), '--user', '--scope', '--collect', '--quiet', '--unit', unit,
               '-p', 'MemoryMax=768M', '-p', 'TasksMax=96', '-p', 'CPUQuota=100%', '-p', 'RuntimeMaxSec=30s',
               *(config['privateDisplay'] if 'privateDisplay' in config else
                 [config['xvfb'], '-a', '-s', '-screen 0 800x600x24 -nolisten tcp']),
               config['runtime'] + '/bin/standalone-launch', 'inspect' if inspect_documents else 'validate', identity, str(source)]
    with tempfile.TemporaryDirectory() as temp:
        run = f'/run/user/{os.getuid()}'
        env = dict(HOME=temp, TMPDIR=temp, PATH=config['validationPath'], XDG_RUNTIME_DIR=run,
                   DBUS_SESSION_BUS_ADDRESS='unix:path='+run+'/bus')
        with subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=worker_stdout,
                              stderr=worker_stderr, start_new_session=True) as child:
            try:
                deadline = time.monotonic() + 35
                while child.poll() is None:
                    if cancelled and cancelled():
                        raise InterruptedError('Deployment stopped.')
                    if time.monotonic() >= deadline:
                        raise TimeoutError('Application validation timed out.')
                    time.sleep(.05)
                if inspect_documents and child.returncode == 10:
                    return ('text/markdown',)
                if child.returncode:
                    raise NativeCheckError(child.returncode)
                return ()
            finally:
                interrupted = child.poll() is None
                if interrupted:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(child.pid, signal.SIGKILL)
                if interrupted or config.get('stopScope'):
                    subprocess.run([config.get('systemctl', '/run/current-system/sw/bin/systemctl'), '--user', 'stop', unit],
                                   env=env, timeout=8, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def data_dir():
    return Path(os.environ.get('XDG_DATA_HOME', Path.home()/'.local/share'))


@contextlib.contextmanager
def lock(root):
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (root/'lock').open('ab') as fd:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError('Close the running application before changing its installation.') from error
        yield


def desktop_entry(root, identity, name, document_types=()):
    executable = str(root/'current/runtime/bin/standalone-launch')
    if not re.fullmatch(r'[/a-zA-Z0-9_. +\-]+', executable):
        raise ValueError('This desktop installation path is unsupported.')
    title = name.replace('\\', '\\\\')
    markdown = 'text/markdown' in document_types
    file_arg = ' %f' if markdown else ''
    mime = 'MimeType=text/markdown;\n' if markdown else ''
    actions = 'OpenDocument;About;' if markdown else 'About;'
    open_action = (f'\n[Desktop Action OpenDocument]\nName=Open document…\n'
                   f'Exec="{executable}" open-chooser {identity}\n') if markdown else ''
    return (f'[Desktop Entry]\nType=Application\nName={title}\n'
            f'Exec="{executable}" open {identity}{file_arg}\nIcon={root}/current/icon.png\n'
            f'Terminal=false\nCategories=Utility;\n{mime}Actions={actions}\n{open_action}'
            f'\n[Desktop Action About]\nName=About {title}\nExec="{executable}" about {identity}\n').encode()


def select(root, desktop, digest):
    old_claim = desktop.is_file() and b'MimeType=' in read_limit(desktop, 16384)
    if not digest:
        desktop.unlink(missing_ok=True)
        fsync_dir(desktop.parent)
        (root/'current').unlink(missing_ok=True)
    else:
        if not HASH.fullmatch(digest):
            raise ValueError('Invalid activation record.')
        link = root/'.next'
        link.unlink(missing_ok=True)
        link.symlink_to(digest)
        link.replace(root/'current')
        atomic_file(desktop, read_limit(root/digest/'application.desktop', 16384))
    if old_claim or (digest and b'MimeType=' in read_limit(desktop, 16384)):
        with (root.parent/'.desktop-cache.lock').open('ab') as cache:
            fcntl.flock(cache, fcntl.LOCK_EX)
            subprocess.run(['update-desktop-database', '-q', str(desktop.parent)], check=True, timeout=10)
    fsync_dir(root)


def recover(root, desktop):
    journal = root/'activating'
    if journal.exists():
        previous = journal.read_text()
        select(root, desktop, previous)
        journal.unlink()
        fsync_dir(root)
    for stage in root.glob('.stage-*'):
        shutil.rmtree(stage)


def installed(project):
    identity = app_id(project)
    root = data_dir()/'centaur-apps'/identity
    active = root/'current'
    if (root/'activating').exists():
        digest = (root/'activating').read_text()
        if not HASH.fullmatch(digest):
            return {}
        active = root/digest
    try:
        return json.loads((active/'offer.json').read_bytes())
    except FileNotFoundError:
        return {}


def pin_runtime(root, runtime):
    roots = root/'runtime-roots'
    roots.mkdir(exist_ok=True)
    pin = roots/Path(runtime).name
    if pin.is_symlink() and pin.resolve(strict=True) == Path(runtime):
        return
    subprocess.run(['/run/current-system/sw/bin/nix-store', '--realise', runtime, '--add-root', str(pin), '--indirect'],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, check=True)
    if pin.resolve(strict=True) != Path(runtime):
        raise ValueError('The native runtime could not be retained.')
    fsync_dir(roots)


def install(offer, source, icon, authorise, cancelled=None):
    config = runtime_config(cancelled)
    identity, digest = app_id(offer['project']), offer['digest']
    if not HASH.fullmatch(digest):
        raise ValueError('Invalid release digest.')
    root = data_dir()/'centaur-apps'/identity
    desktop = data_dir()/'applications'/(identity + '.desktop')
    desktop.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with lock(root):
        recover(root, desktop)
        previous = os.readlink(root/'current') if (root/'current').is_symlink() else ''
        if previous == digest:
            authorise()
            if (not desktop.is_file() or not (root/'current/runtime/bin/standalone-launch').is_file()
                    or sha(read_limit(root/'current/App.gtk.json', 256000)) != sha(source)):
                raise ValueError('The installed release could not be verified.')
            return
        if previous:
            prior = installed(offer['project'])
            if prior.get('publisher') != offer.get('publisher'):
                raise ValueError('The project publisher changed. Review the new invitation and uninstall the previous publisher’s application before installing.')
            if prior['version'] >= offer['version']:
                raise ValueError('A newer or conflicting version is installed.')
        with tempfile.TemporaryDirectory(prefix='.stage-', dir=root) as tmp:
            stage = Path(tmp)/'release'
            stage.mkdir(mode=0o700)
            for filename, data in [('App.gtk.json', source), ('icon.png', icon), ('offer.json', encode(offer))]:
                atomic_file(stage/filename, data)
            (stage/'runtime').symlink_to(config['runtime'])
            fsync_dir(stage)
            types = validate(config, identity, stage/'App.gtk.json', cancelled, inspect_documents=True)
            atomic_file(stage/'application.desktop', desktop_entry(root, identity, offer['name'], types))
            pin_runtime(root, config['runtime'])
            if (root/digest).exists():
                shutil.rmtree(root/digest)
            stage.rename(root/digest)
            fsync_dir(root)
        authorise()
        if cancelled and cancelled():
            raise InterruptedError('Installation stopped.')
        journal = root/'activating'
        atomic_file(journal, previous.encode('ascii'))
        try:
            select(root, desktop, digest)
            if os.readlink(root/'current') != digest or sha(read_limit(root/'current/App.gtk.json', 256000)) != sha(source):
                raise ValueError('The installation could not be verified.')
            journal.unlink()
            fsync_dir(root)
        except BaseException:
            recover(root, desktop)
            raise


def uninstall(project):
    identity = app_id(project)
    root = data_dir()/'centaur-apps'/identity
    desktop = data_dir()/'applications'/(identity + '.desktop')
    desktop.parent.mkdir(parents=True, exist_ok=True)
    with lock(root):
        recover(root, desktop)
        previous = os.readlink(root/'current') if (root/'current').is_symlink() else ''
        atomic_file(root/'activating', previous.encode('ascii'))
        select(root, desktop, '')
        (root/'activating').unlink()
        fsync_dir(root)
        for slot in root.iterdir():
            if HASH.fullmatch(slot.name) or slot.name == 'runtime-roots':
                shutil.rmtree(slot)
        fsync_dir(root)
