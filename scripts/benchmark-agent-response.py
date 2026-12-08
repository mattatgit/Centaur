"""Compare the coordinator with direct OMP using identical request bytes and flags.

Pass a disposable GTK editor bundle. An optional --runner supplies its native
checker (required for edits). Only aggregate metadata is printed. All prompts,
image copies and generated source stay in a private temporary directory.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zlib


def milliseconds(start):
    return round((time.monotonic() - start) * 1000)


def invoke(omp, args, forward):
    start = time.monotonic()
    metrics = {}
    with subprocess.Popen([omp, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as child:
        for line in child.stdout:
            if forward:
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
            event = json.loads(line)
            kind = event.get('type')
            if kind == 'session':
                metrics.setdefault('sessionMs', milliseconds(start))
            if kind == 'message_update':
                subtype = event.get('assistantMessageEvent', {}).get('type')
                if subtype in ('text_start', 'text_delta', 'thinking_start', 'thinking_delta'):
                    metrics.setdefault('firstActivityMs', milliseconds(start))
                if subtype == 'text_delta':
                    metrics.setdefault('firstTextMs', milliseconds(start))
            if kind == 'message_end':
                msg = event.get('message', {})
                if msg.get('role') == 'assistant':
                    metrics['modelMatches'] = (msg.get('provider', '') + '/' + msg.get('model', '')) == os.environ['CENTAUR_MODEL']
                    answer = ''.join(block.get('text', '') for block in msg['content'] if block.get('type') == 'text')
                    try:
                        reply = json.loads(answer)
                        metrics['kind'] = reply.get('kind') if reply.get('kind') in ('question', 'patch', 'proposal') else 'other'
                        expect = os.environ['BENCH_EXPECT']
                        if expect:
                            metrics['expectedDetail'] = expect in reply.get('message', '').lower()
                        else:
                            metrics['expectedDetail'] = reply.get('windowSize', {}).get('width') == 612
                    except (ValueError, AttributeError):
                        metrics['kind'] = 'other'
        code = child.wait()
    metrics.update(totalMs=milliseconds(start), exitCode=code)
    return metrics


def observe(args):
    if args == ["--version"]:
        os.execv(os.environ["BENCH_OMP"],[os.environ["BENCH_OMP"],"--version"])
    root = Path(os.environ['BENCH_PRIVATE'])
    folder = Path(tempfile.mkdtemp(dir=root))
    replay = []
    for index, arg in enumerate(args):
        if arg.startswith('@'):
            src = Path(arg[1:])
            slot = folder / str(index)
            slot.mkdir()
            dest = slot / src.name
            shutil.copyfile(src, dest)
            replay.append('@' + str(dest))
        else:
            replay.append(arg)
    (folder / 'args').write_text(json.dumps(replay))
    result = invoke(os.environ['BENCH_OMP'], args, True)
    (folder / 'metrics').write_text(json.dumps(result))
    return result['exitCode']


def reference_png():
    # A known colour for an objectively checkable visual task.
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    pixels = (b'\0' + bytes([245, 0, 0]) * 96) * 96
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 96, 96, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(pixels)) + chunk(b'IEND', b''))


TASKS = {
    'info': ('What is the current default window width in pixels? Reply with the number. Do not edit.', '600'),
    'edit': ('Change only the default window width from 600 to 612 pixels. Keep all other content intact.', ''),
    'visual': ('What colour fills the attached image? Reply with the colour and do not edit.', 'red'),
}


def sample(args, root, task, fixture=None, *, replay_direct=True, timeout_seconds=245):
    bindir = args.bin_dir.resolve()
    sandbox = root / task
    sandbox.mkdir()
    runs = sandbox / 'calls'
    runs.mkdir()
    data = sandbox / 'data'
    pid = str(uuid.uuid4())
    project = data / 'projects' / pid
    private = project / '.centaur'
    private.mkdir(parents=True)
    before = args.editor.read_bytes()
    source = project / 'App.gtk.json'
    missing_source = bool(fixture and fixture.get("noSavedSource"))
    if not missing_source:
        source.write_bytes(b"" if fixture and fixture["state"].get("creationPending") else before)
    state = dict(id=pid, name='Timing editor', agentName='centaur', appFormat='gtk4-v1',
                 revision=1, epoch=0, messages=[], annotations=[], decisions=[], proposal={})
    if fixture:
        state.update(fixture['state'])
    (private / 'state.json').write_text(json.dumps(state))
    text, expect = (fixture['text'], '') if fixture else TASKS[task]
    env = dict(os.environ, CENTAUR_AGENT=str(root/'observer'), CENTAUR_HOST=str(bindir/'centaur-host'),
               CENTAUR_MODEL=args.model, BENCH_OMP=args.omp, BENCH_PRIVATE=str(runs), BENCH_EXPECT=expect,
               CENTAUR_ACTIVITY_TIMING_DIR=str(sandbox))
    if args.runner:
        env['CENTAUR_GTK_RUNNER'] = str(args.runner.resolve())
    commands = [['init', '-q']]
    if not missing_source:
        commands.append(['add', '--', 'App.gtk.json'])
    commands.append(['-c', 'user.name=Benchmark', '-c', 'user.email=bench@invalid',
                     'commit', '--allow-empty', '-qm', 'Start editor'])
    for command in commands:
        subprocess.run(['git', '-C', str(project), *command], check=True, stdout=subprocess.DEVNULL)
    fields = {}
    if fixture and fixture.get("inspectDraft"):
        fields["inspectionModel"] = args.model
    if task == 'visual' or (fixture and fixture.get('image')):
        image = reference_png()
        digest = hashlib.sha256(image).hexdigest()
        images = private / 'attachments'
        images.mkdir()
        (images / (digest + '.png')).write_bytes(image)
        fields['attachments'] = [dict(type='image', hash=digest, format='png', width=96, height=96, bytes=len(image))]
    proc = subprocess.Popen([str(bindir/'centaur-gtk4-bridge'), '--data-dir', str(data)], env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    inbox = queue.Queue()
    def read():
        for line in proc.stdout:
            inbox.put(json.loads(line))
    threading.Thread(target=read, daemon=True).start()
    def send(kind, **values):
        proc.stdin.write(json.dumps(dict(type=kind, **values))+'\n')
        proc.stdin.flush()
    def receive(predicate, timeout):
        end = time.monotonic()+timeout
        while True:
            event = inbox.get(timeout=max(.01, end-time.monotonic()))
            if event.get('type') == 'error':
                raise RuntimeError('Bridge rejected benchmark input')
            if predicate(event):
                return event
    try:
        receive(lambda e:e.get('snapshotReady'), 20)
        send('open', projectId=pid)
        receive(lambda e:e.get('project', {}).get('id')==pid, 20)
        if fixture and fixture.get("on_open"):
            fixture["on_open"](data, pid, env)
        start = time.monotonic()
        if fixture and fixture.get("on_submit"):
            fixture["on_submit"](start)
        send('message', text='@centaur '+text, projectId=pid, clientId=str(uuid.uuid4()), **fields)
        phases, observed, first_observed, snapshots = [], {}, {}, 0
        controlled, request_metrics = {}, {}
        requested_stop = False
        def completed(e):
            nonlocal snapshots, requested_stop
            if e.get('type') != 'snapshot':
                return False
            snapshots += 1
            p = e.get('project', {})
            activity = p.get('agentActivity', {})
            phase = activity.get('phase')
            if phase and (not phases or phases[-1][0]!=phase):
                phases.append((phase, milliseconds(start)))
            diagnostics = activity.get('diagnostics', {})
            controlled.update(diagnostics.get('controlledTools', {}))
            if diagnostics.get('runId') and diagnostics.get('promptBytes',0):
                request_metrics[diagnostics['runId']]=diagnostics['promptBytes']
            if phase and fixture and fixture.get('disconnectAt') == phase:
                # Drop the granting local client while capture is in flight.
                proc.stdin.close()
                deadline=time.monotonic()+12
                while time.monotonic()<deadline:
                    journal=json.loads((private/'state.json').read_bytes())
                    if any(m.get('agentDiagnostics',{}).get('code')=='inspection_disconnected' for m in journal.get('messages',[])):
                        e['project']=journal
                        return True
                    time.sleep(.05)
                raise RuntimeError('Disconnected request did not settle')
            if fixture and fixture.get('stopAt') == phase and phase and not requested_stop:
                send('cancel', projectId=pid, requestId=activity['requestId'])
                requested_stop = True
            for k,v in diagnostics.get('timingsMs', {}).items():
                if isinstance(v, int):
                    observed[k] = v
                    first_observed.setdefault(k, v)
            if activity or e.get('busy') or not any(m.get('kind') in ('system','agent') for m in p.get('messages', [])):
                return False
            # A proposal can be visible while the Host still owns the native
            # check. Wait for settlement in this disposable project's journal.
            journal = json.loads((private / 'state.json').read_bytes())
            return not journal.get('activeRequest') and not journal.get('agentQueue')
        result = receive(completed, timeout_seconds)
        total = milliseconds(start)
        messages = result['project']['messages']
        saved = source.read_bytes() if source.is_file() else None
        unchanged = saved is None if missing_source else saved == before
        new = json.loads(saved or b"null")
        expected = dict(json.loads(before), width=612)
        valid = (new==expected if task=='edit' else
                 unchanged and any(expect in m.get('text','').lower() for m in messages if m.get('kind')=='agent'))
        if fixture and "assess" in fixture:
            valid = fixture["assess"](json.loads(before), new, result["project"], unchanged)
        elif fixture:
            valid = (new == fixture['expected'] and result['project'].get('revision') == fixture['revision']
                     and (task != 'question' or unchanged)
                     and any(m.get('text', '') == fixture['message'] for m in messages if m.get('kind') == 'agent'))
        if fixture and fixture.get('stopAt'):
            cancellations = [m for m in messages if m.get('kind') == 'system' and 'stopped' in m.get('text', '')]
            valid = (requested_stop and len(cancellations) == 1 and unchanged
                     and result['project'].get('revision') == state['revision']
                     and not any(m.get('kind') == 'agent' for m in messages))
    finally:
        if fixture and fixture.get("on_finish"):
            fixture["on_finish"]()
        proc.stdin.close()
        proc.wait(timeout=10)
        subprocess.run([str(bindir/'centaur-host'), '--data-dir',str(data),'--stop'],env=env,
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
    records = []
    # Replay each attempt under the original working directory and model settings.
    for folder in (sorted(runs.iterdir(), key=lambda p:p.stat().st_mtime_ns) if replay_direct else []):
        wrapped = json.loads((folder/'metrics').read_text())
        if fixture:
            request_files = list(folder.glob('*/*.txt'))
            wrapped['promptBytes'] = request_files[0].stat().st_size
        replay = json.loads((folder/'args').read_text())
        direct = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--direct', *replay], cwd=project, env=env,
                                capture_output=True, check=True, timeout=185)
        records.append(dict(integrated=wrapped, direct=json.loads(direct.stdout)))
    stages = {}
    events = sandbox / 'events.jsonl'
    if events.exists():
        for line in events.read_text().splitlines():
            entry = json.loads(line)
            stages.setdefault(entry['id'], {})[entry['stage']] = entry['ms']
    spans = {}
    for stage in stages.values():
        for name, first, last in [('context', 'contextStart','contextReady'), ('nativeValidation','validationStart','validationEnd'),
                                  ('save','saveStart','validationSettled'), ('clientToHost','bridgeReceived','hostReceived')]:
            if first in stage and last in stage:
                spans.setdefault(name, []).append(stage[last]-stage[first])
    termination = dict(revision=result['project'].get('revision'), proposal=bool(result['project'].get('proposal')),
                       codes=[m['agentDiagnostics']['code'] for m in messages if m.get('agentDiagnostics', {}).get('code')],
                       kinds=[m.get('kind') for m in messages])
    return dict(task=task, requestBytes=list(request_metrics.values()), controlledTools=controlled, coordinatorMs=total, spansMs=spans, verified=valid, snapshots=snapshots, termination=termination,
                phases=phases, observedMs=observed, firstObservedMs=first_observed, attempts=records)


def main():
    if os.environ.get('BENCH_PRIVATE') and sys.argv[1:2]==['--observe']:
        return observe(sys.argv[2:])
    if os.environ.get('BENCH_PRIVATE') and sys.argv[1:2]==['--direct']:
        print(json.dumps(invoke(os.environ['BENCH_OMP'],sys.argv[2:],False)))
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bin-dir', type=Path, required=True)
    parser.add_argument('--editor', type=Path, required=True)
    parser.add_argument('--runner', type=Path)
    parser.add_argument('--omp', default=shutil.which('omp') or str(Path.home()/'.local/bin/omp'))
    parser.add_argument('--model', default='openai-codex/gpt-6.1-sol')
    parser.add_argument('--tasks', nargs='+', choices=TASKS, default=list(TASKS))
    args=parser.parse_args()
    if json.loads(args.editor.read_bytes()).get('width')!=600:
        parser.error('Expected a 600-pixel wide GTK editor fixture')
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix='centaur-response-benchmark-') as tmp:
        root=Path(tmp)
        import shlex
        observer=root/'observer'
        observer.write_text('#!/bin/sh\nexec '+shlex.join([sys.executable,str(Path(__file__).resolve()),'--observe'])+' "$@"\n')
        observer.chmod(0o700)
        for task in args.tasks:
            print(json.dumps(sample(args,root,task)),flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
