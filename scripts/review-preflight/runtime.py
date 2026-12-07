"""Probe the signed OMP executable using one loopback-only synthetic request."""
import hashlib
import json
import os
from pathlib import Path
import queue
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NAME = "read_app_files"
FILE = "style.css"
PROMPT = "Read the stylesheet, then confirm. Fixture request 3acf."
TOOL = {
    "name": NAME, "label": "Read application file", "description": "Read the test bundle's stylesheet.",
    "loadMode": "essential",
    "parameters": {"type": "object", "properties": {"file": {"type": "string", "enum": [FILE]}},
                   "required": ["file"], "additionalProperties": False},
}


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        state = self.server
        if self.path != "/v1/chat/completions" or int(self.headers["Content-Length"]) > 524288:
            self.send_error(400)
            return
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        names = [t["function"]["name"] for t in body.get("tools", [])]
        messages = body["messages"]
        is_request = PROMPT in json.dumps(messages)
        if is_request:
            state.offers.append(names)
        else:
            state.other.append(names)
        turn = len(state.offers)
        if (is_request and (names != [NAME] or turn > 2)) or (not is_request and names):
            self.send_error(400)
            return
        if not is_request:
            delta = {"content": "Available."}
            reason = "stop"
        elif turn == 1:
            if state.css in json.dumps(messages, ensure_ascii=False) or "font-size: 14px" in str(messages):
                self.send_error(400)
                return
            delta = {"tool_calls": [{"index": 0, "id": "call_css", "type": "function", "function":
                     {"name": NAME, "arguments": json.dumps({"file": FILE})}}]}
            reason = "tool_calls"
        else:
            state.received = any(m["role"] == "tool" and m.get("tool_call_id") == "call_css"
                                 and state.css.strip() in str(m.get("content")) for m in messages)
            delta = {"content": "Read confirmed."}
            reason = "stop"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for fragment, end in [({"role": "assistant"}, None), (delta, None), ({}, reason)]:
            data = {"id": "synthetic", "model": "inkpad", "choices": [{"index": 0, "delta": fragment, "finish_reason": end}]}
            self.wfile.write(("data: " + json.dumps(data) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")


def probe(exe, work, server):
    config = work / "agent"
    config.mkdir()
    model = {"providers": {"fixture": {"baseUrl": f"http://127.0.0.1:{server.server_port}/v1",
             "api": "openai-completions", "apiKey": "disposable-fixture", "models": [
             {"id": "inkpad", "name": "Inkpad", "input": ["text"], "contextWindow": 65536, "maxTokens": 2048}]}}}
    (config / "models.yml").write_text(json.dumps(model))
    env = {"HOME": str(work), "PATH": os.defpath, "PI_CODING_AGENT_DIR": str(config),
           "PI_OFFLINE": "1", "DISABLE_AUTOUPDATER": "1", "NO_COLOR": "1", "LANG": "C.UTF-8"}
    assert subprocess.check_output([exe, "--version"], cwd=work, env=env, text=True).strip() == "omp/19.3.0"
    flags = ["--mode", "rpc", "--no-session", "--no-skills", "--no-rules", "--no-context-files",
             "--no-tools", "--no-extensions", "--no-lsp", "--no-title", "--model", "fixture/inkpad"]
    proc = subprocess.Popen([exe, *flags], env=env, cwd=work, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    frames = queue.Queue(256)
    def read():
        while True:
            line = proc.stdout.readline(1024 * 1024 + 1)
            if not line or len(line) > 1024 * 1024:
                frames.put(None)
                return
            frames.put(json.loads(line))
    threading.Thread(target=read, daemon=True).start()
    def send(value):
        proc.stdin.write((json.dumps(value) + "\n").encode())
        proc.stdin.flush()
    registered = called = answered = False
    deadline = time.monotonic() + 80
    try:
        send({"id": "register", "type": "set_host_tools", "tools": [TOOL]})
        while time.monotonic() < deadline:
            try:
                event = frames.get(timeout=1)
            except queue.Empty:
                continue
            if event is None:
                break
            kind = event.get("type")
            if kind == "response" and event.get("id") == "register":
                assert event.get("success") and event["data"]["toolNames"] == [NAME]
                registered = True
                send({"id": "turn", "type": "prompt", "message": PROMPT})
            elif kind == "host_tool_call":
                assert registered and not called and event.get("toolName") == NAME
                assert event.get("arguments") == {"file": FILE}
                called = True
                send({"id": event["id"], "type": "host_tool_result", "result": {
                      "content": [{"type": "text", "text": server.css}]}})
            elif kind == "message_end":
                msg = event.get("message", {})
                if msg.get("role") == "assistant" and msg.get("stopReason") == "stop":
                    answered = any(p.get("text") == "Read confirmed." for p in msg.get("content", []))
            elif kind == "agent_end":
                break
        result = {"version": "19.3.0", "processes": 1, "registrationAcknowledged": registered,
                  "advertisedToModel": server.offers, "otherCalls": len(server.other),
                  "otherCallsWithTools": sum(bool(tools) for tools in server.other), "hostToolCalled": called,
                  "resultReturnedToModel": server.received, "finalAnswer": answered}
        print(json.dumps(result), flush=True)
        return (registered and called and server.received and answered and not any(server.other)
                and server.offers == [[NAME], [NAME]])
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=5)


if __name__ == "__main__":
    assert {name for _, name in socket.if_nameindex()} == {"lo"}
    fixture = Path(sys.argv[2])
    initial = hashlib.sha256(fixture.read_bytes()).digest()
    with tempfile.TemporaryDirectory() as work, ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
        server.offers = []
        server.other = []
        server.received = False
        server.css = json.loads(fixture.read_bytes())["files"][FILE]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            success = probe(sys.argv[1], Path(work), server)
        finally:
            server.shutdown()
    assert hashlib.sha256(fixture.read_bytes()).digest() == initial
    sys.exit(0 if success else 1)
