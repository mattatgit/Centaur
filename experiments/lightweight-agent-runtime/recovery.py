"""Exercise the real correction gate with a bad digest followed by an exact patch."""
import json
from pathlib import Path
import re
import subprocess
import sys
from probe import provider

def answer(payload):
    parts=[]
    for msg in json.loads(payload):
        if isinstance(msg.get("content"),str): parts.append(msg["content"])
        elif isinstance(msg.get("content"),list):
            parts.extend(c.get("text","") for c in msg["content"] if isinstance(c,dict))
    text="\n".join(parts)
    match=re.search(r'"baseSha256":"([0-9a-f]{64})"',text)
    if not match: return json.dumps(dict(kind="question",message="600"))
    return json.dumps(dict(kind="patch",message="Adjusted default width.",conflict=None,
          baseSha256=match[1] if "CORRECTION: Fulfil the same request" in text else "0"*64,
          edits=[],windowSize={"width":612}))

if __name__=="__main__":
    with provider(answer) as s:
        cmd=[sys.executable,str(Path(__file__).with_name("inkpad.py")),"--port",str(s.server_port),
             "--tasks","recovery",*sys.argv[1:]]
        subprocess.run(cmd,check=True)
