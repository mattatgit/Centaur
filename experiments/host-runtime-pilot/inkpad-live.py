"""Use an exact locally held Inkpad copy, the production bridge and one pinned runtime."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lightweight-agent-runtime"))
import inkpad
from probe import environment, provider
from recovery import answer

EXPECTED = "44ee77597c39eb2634478d7d5c4dddfc32fb76e91c562b097b2d74ec00e3f96d"


def main():
    p=argparse.ArgumentParser()
    for arg in ["omp","editor","bin-dir","checker","out"]:
        p.add_argument("--"+arg,required=True,type=Path)
    p.add_argument("--port",type=int,required=True)
    p.add_argument("--tasks",nargs="+",default=["info","edit","visual","cancel","recovery"],choices=[*inkpad.TASKS,"detailed-width","guided-width"])
    a=p.parse_args()
    if hashlib.sha256(a.editor.read_bytes()).hexdigest()!=EXPECTED:
        raise ValueError("Unexpected editor revision")
    a.omp=a.omp.resolve()
    rows=[]
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp, provider(answer) as recovery:
        for n,task in enumerate(a.tasks):
            path=Path(tmp)/str(n)
            path.mkdir(mode=0o700)
            env=environment(path/"home", recovery if task=="recovery" else SimpleNamespace(server_port=a.port))
            for key in ["DISPLAY","XAUTHORITY","XDG_RUNTIME_DIR","DBUS_SESSION_BUS_ADDRESS","GDK_BACKEND"]:
                if key in os.environ:
                    env[key]=os.environ[key]
            operation="edit" if task in ("detailed-width", "guided-width") else task
            original=inkpad.TASKS[operation]
            try:
                if task=="detailed-width":
                    inkpad.TASKS[operation]=("Set the default window width to 612 pixels. Keep the current height, "
                        "markup, Python and CSS exactly as they are. Use only the focused window-size change "
                        "and copy the current revision fingerprint exactly.")
                if task=="guided-width":
                    inkpad.TASKS[operation] = (
                        "Set Inkpad's default width to 612 pixels while preserving the height and every file. "
                        "Use the focused patch format from your instructions. Leave edits empty, set conflict to null, "
                        "put only width in windowSize and use the exact baseSha256 of the current document."
                    )
                result=inkpad.run(a,operation,path,env,str(a.omp))
            finally:
                inkpad.TASKS[operation]=original
            row={k:result[k] for k in ["task","verified","unchanged","revision","endToEndMs","stopToSettledMs","errorCodes"] if k in result}
            row["task"]=task
            categories=[]
            for state in (path/"data/projects").glob("*/.centaur/state.json"):
                for msg in json.loads(state.read_bytes()).get("messages",[]):
                    diag=msg.get("agentDiagnostics",{})
                    for issue in diag.get("validationFailures",[]):
                        category=issue.get("category","")
                        if re.fullmatch("[a-z_]{1,64}",category):
                            categories.append(category)
            row["validationCategories"]=categories
            row["phaseCategories"]=list(dict.fromkeys(phase for phase,ms in result["phases"]))
            row["provider"]="controlled correction" if task=="recovery" else "local real model"
            rows.append(row)
            a.out.write_text(json.dumps(rows,indent=2)+"\n")
            print(task,row.get("verified"),row.get("revision"),row["endToEndMs"],flush=True)

if __name__=="__main__":
    main()
