"""Run equivalent requests through Centaur's real bridge and checker, using only a local model."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import uuid

from probe import environment, FLAGS, PI_FLAGS

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("benchmark", REPO/"scripts/benchmark-agent-response.py")
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)
TASKS = {k:v[0] for k,v in benchmark.TASKS.items()}
TASKS["style"] = "In style.css change only the one 14px font-size declaration to 15px. Keep all other content and the window size exactly as they are."
TASKS["recovery"] = TASKS["edit"]
TASKS["cancel"] = TASKS["edit"]

def result_ok(task, before, source, messages):
    after=json.loads(source.read_bytes())
    expected=json.loads(before)
    if task == "cancel":
        confirmations = [m for m in messages if m.get("kind")=="system" and "stopped the agent" in m.get("text","")]
        return source.read_bytes()==before and len(confirmations)==1
    if task in ("edit","recovery"):
        expected["width"]=612
    elif task=="style":
        css=expected["files"]["style.css"]
        if css.count("font-size: 14px;")!=1: raise ValueError("Unexpected CSS fixture")
        expected["files"]["style.css"]=css.replace("font-size: 14px;","font-size: 15px;")
    else:
        detail="600" if task=="info" else "red"
        return source.read_bytes()==before and any(m.get("kind")=="agent" and detail in m.get("text","").lower() for m in messages)
    return after==expected

def run(args, task, parent, env, cli, *, model="fixture/inkpad"):
    clock=time.monotonic
    start=clock()
    data=parent/"data"
    pid=str(uuid.uuid4())
    project=data/"projects"/pid
    private=project/".centaur"
    private.mkdir(parents=True)
    before=args.editor.read_bytes()
    source=project/"App.gtk.json"
    source.write_bytes(before)
    state=dict(id=pid,name="Runtime study",agentName="centaur",appFormat="gtk4-v1",revision=1,
               epoch=0,messages=[],annotations=[],decisions=[],proposal={})
    (private/"state.json").write_text(json.dumps(state))
    for cmd in (["init","-q"],["add","App.gtk.json"],["-c","user.name=Study","-c","user.email=study@invalid","commit","-qm","Start"]):
        subprocess.run(["git","-C",str(project),*cmd],env=env,check=True,stdout=subprocess.DEVNULL)
    fields={}
    if task=="visual":
        png=benchmark.reference_png()
        digest=hashlib.sha256(png).hexdigest()
        (private/"attachments").mkdir()
        (private/"attachments"/(digest+".png")).write_bytes(png)
        fields["attachments"]=[dict(type="image",hash=digest,format="png",width=96,height=96,bytes=len(png))]
    env=dict(env,CENTAUR_AGENT=cli,CENTAUR_MODEL=model,CENTAUR_HOST=str(args.bin_dir/"centaur-host"),
             CENTAUR_GTK_RUNNER=str(args.checker),CENTAUR_FIXTURE_STAGING=env["TMPDIR"],
             CENTAUR_ACTIVITY_TIMING_DIR=str(parent),CENTAUR_STUDY_TASK=task)
    proc=subprocess.Popen([str(args.bin_dir/"centaur-gtk4-bridge"),"--data-dir",str(data)],env=env,
         stdout=subprocess.PIPE,stdin=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
    events=queue.Queue()
    def read():
        for line in proc.stdout:
            try: events.put(json.loads(line))
            except ValueError: pass
        events.put(None)
    threading.Thread(target=read,daemon=True).start()
    def send(**data):
        proc.stdin.write(json.dumps(data)+"\n")
        proc.stdin.flush()
    def receive(predicate,timeout):
        deadline=clock()+timeout
        while clock()<deadline:
            e=events.get(timeout=max(.01,deadline-clock()))
            if e is None: raise RuntimeError("bridge-closed")
            if e.get("type")=="error": raise RuntimeError("bridge-error")
            if predicate(e): return e
        raise TimeoutError
    phases=[]
    stopped=None
    try:
        receive(lambda e:e.get("snapshotReady"),20)
        send(type="open",projectId=pid)
        receive(lambda e:e.get("project",{}).get("id")==pid,20)
        start=clock()
        send(type="message",text="@centaur "+TASKS[task],projectId=pid,clientId=str(uuid.uuid4()),**fields)
        def complete(e):
            nonlocal stopped
            if e.get("type")!="snapshot": return False
            p=e.get("project",{})
            activity=p.get("agentActivity",{})
            phase=activity.get("phase")
            if task=="cancel" and stopped is None and phase in ("processing","responding","receiving_edit"):
                stopped=clock()
                send(type="cancel",projectId=pid,requestId=activity["requestId"])
            if phase and (not phases or phases[-1][0]!=phase):
                phases.append([phase,round((clock()-start)*1000)])
            return not activity and not e.get("busy") and any(m.get("kind") in ("system","agent") for m in p.get("messages",[]))
        final=receive(complete,320)["project"]
        outcome=dict(verified=result_ok(task,before,source,final["messages"]),revision=final.get("revision"),
                     unchanged=source.read_bytes()==before,
                     stopToSettledMs=round((clock()-stopped)*1000) if stopped is not None else None,
                     errorCodes=[m["agentDiagnostics"]["code"] for m in final["messages"]
                                 if m.get("agentDiagnostics",{}).get("code")])
    except (queue.Empty,TimeoutError,RuntimeError) as err:
        outcome=dict(verified=False,failure=str(err) or type(err).__name__,unchanged=source.read_bytes()==before)
    finally:
        elapsed=round((clock()-start)*1000)
        proc.stdin.close()
        try: proc.wait(timeout=5)
        except subprocess.TimeoutExpired: proc.kill();proc.wait()
        subprocess.run([str(args.bin_dir/"centaur-host"),"--data-dir",str(data),"--stop"],env=env,
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=12)
    records=[]
    timing=parent/"events.jsonl"
    if timing.exists():
        for ln in timing.read_text().splitlines():
            entry=json.loads(ln)
            records.append([entry.get("stage"),entry.get("ms")])
    return dict(task=task,endToEndMs=elapsed,phases=phases,timings=records,**outcome)


def client(executable, name, home):
    cli = executable.resolve()
    if name != "pi":
        return cli
    wrapper = home / "pi-centaur-args"
    code = (f"#!{sys.executable}\nimport os,sys\nf={FLAGS!r}\n"
            "if sys.argv[1:1+len(f)] != f: raise SystemExit(2)\n"
            f"os.execv({str(cli)!r},[{str(cli)!r}]+{PI_FLAGS!r}+sys.argv[1+len(f):])\n")
    wrapper.write_text(code)
    wrapper.chmod(0o700)
    return wrapper

def main():
    p=argparse.ArgumentParser()
    for name in ("editor","bin-dir","checker","omp","pi","adapter","out"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--port",type=int,required=True)
    p.add_argument("--trials",type=int,default=1)
    p.add_argument("--clients",nargs="+",default=["omp","adapter","pi"])
    p.add_argument("--tasks",nargs="+",default=["info","edit","visual","style"],choices=list(TASKS))
    args=p.parse_args()
    if hashlib.sha256(args.editor.read_bytes()).hexdigest()!="44ee77597c39eb2634478d7d5c4dddfc32fb76e91c562b097b2d74ec00e3f96d":
        raise SystemExit("Expected the accepted disposable Inkpad revision")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="cis-",dir="/tmp") as temp, args.out.open("x") as output:
        root=Path(temp)
        for trial in range(args.trials):
            for task in args.tasks:
                for name in args.clients[::1 if trial%2==0 else -1]:
                    home=root/name
                    env=environment(home,SimpleNamespace(server_port=args.port))
                    # Native service children receive only these disposable settings.
                    cli=client(getattr(args,name),name,home)
                    result=run(args,task,home/(str(trial)+"-"+task),env,str(cli))
                    result.update(client=name,trial=trial+1)
                    print(json.dumps(result),file=output,flush=True)
                    print(name,task,result["verified"],result["endToEndMs"],flush=True)

if __name__=="__main__":main()
