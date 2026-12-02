"""Settings and version entry points for disposable deterministic agent fixtures."""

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


def blank_settings_fixture(executable,audit):
    import sys
    executable.write_text('#!'+sys.executable+'\n'+VERSION_QUERY+'''
import json,pathlib,sys
audit=pathlib.Path(AUDIT)
def record(text):
    with audit.open('a') as stream: stream.write(text+'\\n')
record('argv '+json.dumps(sys.argv[1:]))
if '--model' not in sys.argv:
    print('No default model selected. Use /login.',file=sys.stderr)
    sys.exit(1)
connected=False
model={'provider':'openai','id':'gpt-6.1-sol'}
for line in sys.stdin:
    request=json.loads(line)
    name=request['type']
    record(name)
    if name=='get_state': data={'model':model}
    elif name=='get_login_providers': data={'providers':[{'id':'anthropic','authenticated':connected}]}
    elif name=='get_available_models': data={'models':[{'provider':'anthropic','id':'chosen'},{'provider':'openai','id':'gpt-6.1-sol'}] if connected else []}
    elif name=='login':
        print(json.dumps({'type':'extension_ui_request','method':'input','id':'fixture-confirm',
                          'title':'Confirm disposable connection'}),flush=True)
        answer=json.loads(next(sys.stdin))
        connected=answer.get('id')=='fixture-confirm' and answer.get('value')=='test'
        data={}
        if not connected: sys.exit(2)
    elif name=='set_model': model={'provider':request['provider'],'id':request['modelId']}; data=model
    else: sys.exit(2)
    print(json.dumps({'id':request['id'],'type':'response','success':True,'data':data}),flush=True)
'''.replace('AUDIT',repr(str(audit))))
    executable.chmod(0o700)
