"""Exercise Centaur's real Settings adapter in an isolated NixOS network namespace."""
import argparse
import json
import os
from pathlib import Path
import queue
import socket
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'gtk4/embedding'))
from omp_settings import OmpSettings, local_model_ready


def check(executable):
    if {name for _,name in socket.if_nameindex()} != {'lo'}:
        raise SystemExit('Run this check in an isolated network namespace with only loopback.')
    with tempfile.TemporaryDirectory(prefix='centaur-rpc-bootstrap-') as home:
        path=os.environ['PATH']
        os.environ.clear()
        os.environ.update(HOME=home,PATH=path,LANG='C.UTF-8')
        def inspect(configured):
            results=queue.Queue()
            def auth_event(event):
                raise AssertionError('Read-only protocol checks cannot open a sign-in')
            rpc=OmpSettings(str(executable),auth_event,lambda callback,*args:callback(*args))
            try:
                def request(kind,**params):
                    rpc.request(kind,results.put,**params)
                    response=results.get(timeout=50)
                    assert response['success'],kind
                    return response['data']
                providers=request('get_login_providers')['providers']
                assert any(p['id']=='anthropic' for p in providers)
                catalog=request('get_available_models')['models']
                if not configured:
                    assert not any(p.get('authenticated') for p in providers)
                    assert not catalog
                    assert not local_model_ready(catalog,request('get_state')['model'])
                    assert rpc.bootstrap
                else:
                    model=next(m for m in catalog if m['provider']=='anthropic')
                    request('set_model',provider=model['provider'],modelId=model['id'])
                    state=request('get_state')['model']
                    assert state['id']==model['id'] and state['provider']=='anthropic'
                    assert local_model_ready(catalog,state)
                return {'providers':len(providers),'availableModels':len(catalog),'bootstrap':rpc.bootstrap}
            finally:
                rpc.close()
        result={'empty':inspect(False)}
        # A synthetic environment credential proves the local catalog and model
        # selection protocol. There is no provider traffic or billable inference.
        os.environ['ANTHROPIC_API_KEY']='test-only-disabled-network'
        result['configured']=inspect(True)
        return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('omp',type=Path)
    print(json.dumps(check(parser.parse_args().omp.resolve(strict=True))))
