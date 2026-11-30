"""Compare the same host-mediated design response. The reader is a private test double."""
import argparse
import contextlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
from inkpad import client
from probe import environment, provider
from recovery import answer

def from_design(body):
    if "Editor frame" not in body: return json.dumps({"kind":"question","message":"600"})
    patch=json.loads(answer(body))
    if "baseSha256" not in patch: return json.dumps(patch)
    import re
    match=re.search(r'baseSha256.{1,5}([0-9a-f]{64})',body)
    if not match: return json.dumps({"kind":"question","message":"Design digest missing"})
    return json.dumps(dict(patch,baseSha256=match[1],windowSize={"width":608}))

p=argparse.ArgumentParser()
for k in ("editor","probe","omp","pi","adapter","out"): p.add_argument("--"+k,type=Path,required=True)
p.add_argument("--port",type=int)
a=p.parse_args()
os.umask(0o077)
server=contextlib.nullcontext(SimpleNamespace(server_port=a.port)) if a.port else provider(from_design)
with server as endpoint, tempfile.TemporaryDirectory(prefix="fgr-",dir="/tmp") as tmp, a.out.open("x") as output:
    for name in ("omp","pi","adapter"):
        home=Path(tmp)/name
        env=environment(home,endpoint)
        env.update(CENTAUR_AGENT=str(client(getattr(a,name),name,home)),CENTAUR_FIXTURE_STAGING=env["TMPDIR"])
        result=subprocess.run([str(a.probe),str(a.editor)],env=env,capture_output=True,timeout=125)
        record=json.loads(result.stdout) if result.returncode==0 else {"error":"probe_exit"}
        record.update(client=name,source="local-model" if a.port else "scripted")
        print(json.dumps(record),file=output,flush=True)
        print(name,record.get("verified"),flush=True)
