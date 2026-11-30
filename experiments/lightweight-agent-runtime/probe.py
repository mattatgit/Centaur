"""Compare client transports on one loopback SSE fixture, with empty per-client homes."""
import argparse
import base64
import contextlib
import http.server
import json
import os
from pathlib import Path
import queue
import re
import signal
import subprocess
import tempfile
import threading
import time

FLAGS = ["-p", "--mode", "json", "--no-session", "--no-skills", "--no-rules",
         "--no-tools", "--no-title", "--no-extensions", "--no-lsp"]
PI_FLAGS = ["-p", "--mode", "json", "--no-session", "--no-skills", "--no-tools",
            "--no-extensions", "--no-context-files", "--no-prompt-templates"]
INSTRUCTION = "Follow the attached Centaur request. Return only the required JSON."
# Validated 96px red PNG from the Centaur responsiveness benchmark.
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAGAAAABgCAIAAABt+uBvAAABDElEQVR4nO3OMQ0AIAAEsffvlx0HrL2BpAK6s30PfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4Q5wdxfhDnB3F+EOcHcX4QdwEMwnX/ivh3egAAAABJRU5ErkJggg==")

class Provider(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self.send_error(404)
            return
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        body = json.dumps(request["messages"], ensure_ascii=False)
        # Only booleans and counts leave the fixture. Do not store prompt or image data.
        self.server.seen.append(dict(image="data:image/" in body, tools=bool(request.get("tools")),
                                     model=request["model"], credential=self.headers.get("Authorization")=="Bearer disposable-fixture"))
        if getattr(self.server, "failure", None):
            self.send_error(self.server.failure, "fixture-diagnostic-must-stay-private")
            return
        reply = self.server.answer(body)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        def chunk(delta, finish=None):
            data = dict(id="test", model="inkpad", choices=[dict(index=0, delta=delta, finish_reason=finish)])
            self.wfile.write(("data: " + json.dumps(data) + "\n\n").encode())
            self.wfile.flush()
        try:
            chunk({"role":"assistant"})
            if "hold-open-fixture" in body:
                self.server.hold.set()
                self.server.release.wait(12)
            chunk({"content":reply[:8]})
            chunk({"content":reply[8:]}, "stop")
            self.wfile.write(b"data: [DONE]\n\n")
        except (BrokenPipeError, ConnectionResetError):
            pass

@contextlib.contextmanager
def provider(answer):
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
        server.seen, server.hold, server.release = [], threading.Event(), threading.Event()
        server.answer = answer
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.release.set()
            server.shutdown()
            thread.join()

def environment(home, server):
    env = dict(HOME=str(home), PATH=os.defpath + ":" + os.environ.get("PATH",""),
               PI_CODING_AGENT_DIR=str(home/"agent"), XDG_CONFIG_HOME=str(home/"config"),
               TMPDIR=str(home/"tmp"), CENTAUR_FIXTURE_PORT=str(server.server_port),
               NO_COLOR="1", PI_OFFLINE="1", DO_NOT_TRACK="1", NO_PROXY="localhost,127.0.0.1",
               HTTPS_PROXY="http://127.0.0.1:1", HTTP_PROXY="http://127.0.0.1:1",
               AWS_EC2_METADATA_DISABLED="true", DISABLE_AUTOUPDATER="1")
    for d in ["agent","tmp","config"]: (home/d).mkdir(parents=True, exist_ok=True)
    config = {"providers":{"fixture":{"baseUrl":f"http://127.0.0.1:{server.server_port}/v1",
              "api":"openai-completions","apiKey":"disposable-fixture","models":[
              {"id":"inkpad","name":"Inkpad","input":["text","image"],"contextWindow":65536,"maxTokens":8192}]}}}
    for name in ["models.yml","models.json"]:
        (home/"agent"/name).write_text(json.dumps(config))
    return env

def rpc(cli, flags, env, cwd, timeout=12):
    commands = {"get_state": {}, "get_available_models": {}, "get_login_providers": {},
                "get_logout_accounts": {"providerId": "openai-codex"},
                "set_model": {"provider": "fixture", "modelId": "inkpad"}}
    proc = subprocess.Popen([cli, "--mode", "rpc", *flags], cwd=cwd, env=env, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True)
    lines = queue.Queue()
    threading.Thread(target=lambda:[lines.put(s) for s in proc.stdout],daemon=True).start()
    result = {}
    try:
        for cmd in commands:
            proc.stdin.write(json.dumps(dict(type=cmd,id=cmd,**commands[cmd]))+"\n")
        proc.stdin.flush()
        end = time.monotonic()+timeout
        while time.monotonic()<end and any(cmd not in result for cmd in commands):
            try: event=json.loads(lines.get(timeout=.3))
            except (ValueError,queue.Empty):
                if proc.poll() is not None: break
                continue
            if event.get("type")=="response" and event.get("id") in commands:
                result[event["id"]]=event.get("success")
                if event["id"]=="get_login_providers" and event.get("success"):
                    items = event.get("data",{}).get("providers",[])
                    result["loginProviderIds"]=[p["id"] for p in items if isinstance(p,dict) and "id" in p]
    except (OSError,BrokenPipeError):
        pass
    finally:
        if proc.poll() is None: os.killpg(proc.pid,signal.SIGKILL)
        proc.communicate()
    return result

def trial(command, env, work, server, cancel=False, timeout=18):
    before,len_before = time.monotonic(),len(server.seen)
    proc = subprocess.Popen(command, cwd=work, env=env, stdout=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    rss, first, answer, errors = [], [], [], []
    def read():
        for line in proc.stdout:
            try: event=json.loads(line)
            except ValueError: continue
            if event.get("type")=="message_update" and event.get("assistantMessageEvent",{}).get("type") in ("text_start","text_delta","thinking_start","thinking_delta") and not first:
                first.append(round((time.monotonic()-before)*1000))
            msg=event.get("message",{})
            if event.get("type")=="message_end" and msg.get("role")=="assistant":
                if msg.get("stopReason") in ("aborted","error"):
                    label=msg.get("errorMessage")
                    errors.append(label if label in ("authentication","rate_limit","provider_unavailable","cancelled","timeout","provider","input") else "unspecified")
                try: answer.append(json.loads("".join(c["text"] for c in msg["content"] if c.get("type")=="text")))
                except (KeyError,ValueError): pass
    reader=threading.Thread(target=read,daemon=True)
    reader.start()
    stopped=None
    forced=False
    while proc.poll() is None:
        if cancel and server.hold.is_set() and stopped is None:
            stopped=time.monotonic()
            os.killpg(proc.pid,signal.SIGTERM)
        if time.monotonic()-before>timeout or (stopped and time.monotonic()-stopped>2):
            os.killpg(proc.pid,signal.SIGKILL)
            forced=True
            break
        ps=subprocess.run(["ps","-o","rss=","-p",str(proc.pid)],capture_output=True,text=True)
        if ps.stdout.strip().isdigit(): rss.append(int(ps.stdout.strip()))
        time.sleep(.02)
    proc.wait()
    reader.join(2)
    return dict(exit=proc.returncode, firstMs=first[0] if first else None, totalMs=round((time.monotonic()-before)*1000),
                peakSampleKiB=max(rss,default=0), correct=answer==[{"kind":"question","message":"600"}],
                http=server.seen[len_before:], cancelMs=round((time.monotonic()-stopped)*1000) if stopped else None,
                forced=forced, errors=errors)

def main():
    parser=argparse.ArgumentParser()
    for key in ("omp","pi","adapter","out"): parser.add_argument(key,type=Path)
    parser.add_argument("--emulated", action="store_true", help="Allow slower startup on software-emulated guests")
    args=parser.parse_args()
    operation_timeout=90 if args.emulated else 18
    versions={}
    with tempfile.TemporaryDirectory() as tmp, provider(lambda _:json.dumps({"kind":"question","message":"600"})) as server:
        root=Path(tmp)
        for name in ("omp","pi","adapter"):
            cli=str(getattr(args,name).resolve())
            work=root/name
            private=work/".centaur"
            private.mkdir(parents=True)
            env=environment(work/"isolated",server)
            flags=PI_FLAGS if name=="pi" else FLAGS
            prompt=private/"request-sample.txt"
            image=private/"sample.png"
            image.write_bytes(PNG)
            cmd=[cli,*flags,"--model","fixture/inkpad","@"+str(image),"@"+str(prompt),INSTRUCTION]
            prompt.write_text("Which default width is shown?")
            record={"trials":[trial(cmd,env,work,server,timeout=operation_timeout) for _ in range(3)]}
            if name!="adapter": record["settings"]=rpc(cli,flags[3:],env,work,timeout=60 if args.emulated else 12)
            server.hold.clear()
            server.release.clear()
            prompt.write_text("hold-open-fixture")
            record["cancellation"]=trial(cmd,env,work,server,True,timeout=operation_timeout)
            server.release.set()
            if name=="adapter":
                prompt.write_text("Exercise a provider failure.")
                record["failures"]={}
                for status in (401,429,503):
                    server.failure=status
                    record["failures"][str(status)]=trial(cmd,env,work,server,timeout=operation_timeout)
                server.failure=None
            versions[name]=record
            print(name, [(t["correct"],t["firstMs"]) for t in record["trials"]], flush=True)
    args.out.write_text(json.dumps(versions,indent=2)+"\n")
    if not all(t["correct"] and any(h["image"] for h in t["http"]) and all(not h["tools"] for h in t["http"]) for t in versions["adapter"]["trials"]):
        raise SystemExit("Adapter did not complete the fixture exchange")

if __name__=="__main__": main()
