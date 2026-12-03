"""Private Host worker. Prepare only the job already recorded by the coordinator."""
import base64
import json
import os
from pathlib import Path
import signal
import sys
import tempfile

from deploy_install import runtime_config, validate
from deploy_release import (MANIFEST, app_id, atomic_file, cert_pin, icon_bytes, metadata,
                            project_id, read_limit, release_file, sign_release)


def emit(**fields):
    print(json.dumps(fields), flush=True)


def prepare(root, project, request, cancelled):
    folder = root / 'projects' / project_id(project)
    state = json.loads((folder/'.centaur/state.json').read_bytes())
    job = state['deployJob']
    if state['id'] != project or state.get('appFormat') != 'gtk4-v1' or job['id'] != request['job']:
        raise ValueError('The application or deployment job changed.')
    cert = root/'network/certificate.pem'
    fields = metadata(project, job['version'], job['revision'], job['name'], job['targets'], cert_pin(cert))
    config = runtime_config(cancelled,lambda phase:emit(phase=phase))
    raw = request['source'].encode('utf-8')
    if not raw or len(raw) > 256000:
        raise ValueError('This release requires a supported saved GTK application.')
    encoded = state['deploySettings'].get('icon')
    if not encoded:
        icon = read_limit(MANIFEST.with_name('deploy-default.png'), 320000)
    else:
        icon = icon_bytes(encoded)
    emit(phase='validating')
    with tempfile.TemporaryDirectory() as folder_name:
        source_file = Path(folder_name)/'App.gtk.json'
        source_file.write_bytes(raw)
        validate(config, app_id(project), source_file, cancelled)
    if cancelled():
        raise InterruptedError('Deployment stopped.')
    emit(phase='packaging')
    offer, artifact = sign_release(fields, raw, icon, root/'network/key.pem')
    atomic_file(release_file(folder, offer['digest']), artifact)
    return offer


def main():
    import subprocess
    import sys
    os.umask(0o077)
    stopped = False
    def stop(*_):
        nonlocal stopped
        stopped = True
    signal.signal(signal.SIGTERM, stop)
    try:
        if len(sys.argv) != 4 or sys.argv[1] != 'prepare':
            raise ValueError('Unsupported deployment operation.')
        request = json.loads(sys.stdin.buffer.read(800001))
        result = prepare(Path(sys.argv[2]), sys.argv[3], request, lambda: stopped)
        if stopped:
            raise InterruptedError('Deployment stopped.')
        emit(offer=result)
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        message = str(error) if type(error) in (ValueError, InterruptedError) else 'Could not prepare the release. Check storage and the native runtime, then retry.'
        emit(error=message[:300])
        return 1
