"""Settings and version entry points for disposable deterministic agent fixtures."""
import json
from pathlib import Path
import sys

VERSION_QUERY = '''import sys
if sys.argv[1:] == ['--version']:
    print('omp/19.3.0')
    sys.exit(0)
'''

CONFIGURED_SETTINGS = VERSION_QUERY + '''import json
if '--mode' in sys.argv and sys.argv[sys.argv.index('--mode')+1] == 'rpc':
    model = {'provider':'anthropic','id':'fixture-model','name':'Disposable test model'}
    replies = {'get_state': {'model':model}, 'get_available_models': {'models':[model]},
               'get_login_providers': {'providers':[{'id':'anthropic','authenticated':True}]}}
    for line in sys.stdin:
        command = json.loads(line)
        kind = command['type']
        print(json.dumps({'type':'response','command':kind,'id':command['id'],
                          'success':kind in replies,'data':replies.get(kind,{})}),flush=True)
    sys.exit(0)
'''


def sample_app():
    installed = Path(__file__).with_name('sample-app.gtk.json')
    path = installed if installed.is_file() else Path(__file__).resolve().parents[2]/'templates/App.gtk.json'
    return json.loads(path.read_bytes())


def build_app_fixture(executable, bundle=None):
    """A disposable provider that returns one complete, natively validated app."""
    reply = json.dumps(dict(kind='proposal', message='Create the requested test app', conflict=None,
                            gtk=sample_app() if bundle is None else bundle))
    executable.write_text('#!'+sys.executable+'\n'+CONFIGURED_SETTINGS+'print('+repr(reply)+')\n')
    executable.chmod(0o700)


def blank_settings_fixture(executable,audit):
    import sys
    executable.write_text('#!'+sys.executable+'\n'+VERSION_QUERY+'''
import json,pathlib,sys,time
audit=pathlib.Path(AUDIT)
def record(text):
    with audit.open('a') as stream: stream.write(text+'\\n')
record('argv '+json.dumps(sys.argv[1:]))
if '--model' not in sys.argv:
    print('No default model selected. Use /login.',file=sys.stderr)
    sys.exit(1)
saved=audit.with_suffix('.connected')
connected=saved.is_file()
external=audit.with_suffix('.external').is_file()
model={'provider':'openai','id':'gpt-6.1-sol'}
for line in sys.stdin:
    request=json.loads(line)
    name=request['type']
    record(name)
    if name=='get_state': data={'model':model}
    elif name=='get_login_providers': data={'providers':[{'id':'anthropic','authenticated':connected}]}
    elif name=='get_available_models':
        if audit.with_suffix('.read-error').is_file():
            print(json.dumps({'id':request['id'],'type':'response','success':False}),flush=True)
            continue
        models=[{'provider':'anthropic','id':'chosen'},{'provider':'openai','id':'gpt-6.1-sol'}] if connected else []
        if external: models.extend({'provider':'openai-codex','id':model_id} for model_id in ('gpt-6.1-sol','gpt-6.2-sol','gpt-6.2-astra'))
        data={'models':models}
    elif name=='login':
        if audit.with_suffix('.browser').is_file():
            print(json.dumps({'type':'extension_ui_request','method':'open_url','id':'browser',
                              'url':'https://example.invalid/authorize'}),flush=True)
        print(json.dumps({'type':'extension_ui_request','method':'input','id':'fixture-confirm',
                          'title':'Confirm disposable connection'}),flush=True)
        if audit.with_suffix('.browser').is_file():
            deadline=time.monotonic()+10
            while not audit.with_suffix('.browser-complete').is_file() and time.monotonic()<deadline: time.sleep(.02)
            connected=audit.with_suffix('.browser-complete').is_file()
        else:
            answer=json.loads(next(sys.stdin))
            connected=answer.get('id')=='fixture-confirm' and answer.get('value')=='test'
        data={}
        if not connected: sys.exit(2)
        saved.touch()
    elif name=='get_logout_accounts': data={'accounts':[{'label':'Disposable account','credentialId':1}]}
    elif name=='logout':
        saved.unlink(); connected=False; data={}
    elif name=='set_model': model={'provider':request['provider'],'id':request['modelId']}; data=model
    else: sys.exit(2)
    print(json.dumps({'id':request['id'],'type':'response','success':True,'data':data}),flush=True)
'''.replace('AUDIT',repr(str(audit))))
    executable.chmod(0o700)
