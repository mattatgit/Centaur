"""Exercise the production two-peer bridge, with the signed Host OMP and no Guest OMP."""
import argparse
import contextlib
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lightweight-agent-runtime"))
from probe import environment, provider
from recovery import answer


class Peer:
    def __init__(self, tools, base, role, server, runtime, checker):
        self.tools, self.data = tools, base / role / "data"
        self.data.mkdir(parents=True)
        self.env = environment(base / role / "home", server)
        for key in ("DISPLAY","XAUTHORITY","XDG_RUNTIME_DIR","GDK_BACKEND","DBUS_SESSION_BUS_ADDRESS"):
            if key in os.environ:
                self.env[key] = os.environ[key]
        self.env.update(CENTAUR_AGENT=str(runtime), CENTAUR_HOST=str(tools / "centaur-host"),
                        CENTAUR_GTK_RUNNER=str(checker), CENTAUR_MODEL="fixture/inkpad",
                        CENTAUR_AUTHOR=role, CENTAUR_PORT="0")
        self.proc = subprocess.Popen([tools / "centaur-gtk4-bridge", "--data-dir", self.data],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=self.env)
        self.events = queue.Queue()
        self.phases = []
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        for line in self.proc.stdout:
            try:
                self.events.put(json.loads(line))
            except ValueError:
                pass
        self.events.put(None)

    def send(self, kind, **fields):
        self.proc.stdin.write(json.dumps(dict(type=kind, **fields))+"\n")
        self.proc.stdin.flush()

    def wait(self, label, test, timeout=150):
        end = time.monotonic()+timeout
        while (remaining := end-time.monotonic()) > 0:
            try:
                e = self.events.get(timeout=remaining)
            except queue.Empty:
                break
            if not e or e.get("type")=="error":
                raise RuntimeError("Bridge stopped at " + label + (" (closed)" if not e else " (error event)"))
            if e.get("type") != "snapshot":
                continue
            activity = e.get("project", {}).get("agentActivity", {})
            if activity.get("phase"):
                self.phases.append((activity["phase"], activity.get("requestId")))
            if test(e):
                return e
        raise TimeoutError(label)

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        subprocess.run([self.tools/"centaur-host","--data-dir",self.data,"--stop"], env=self.env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12)


def main():
    args = argparse.ArgumentParser()
    for arg in ("bin", "omp", "checker", "out"):
        args.add_argument("--"+arg, type=Path, required=True)
    a = args.parse_args()
    with tempfile.TemporaryDirectory(dir="/tmp") as d, provider(answer) as server, contextlib.ExitStack() as cleanup:
        base=Path(d)
        host=Peer(a.bin, base, "Host", server, a.omp, a.checker)
        cleanup.callback(host.close)
        guest=Peer(a.bin, base, "Guest", server, base/"absent-guest-omp", a.checker)
        cleanup.callback(guest.close)
        initial_guest=guest.wait("guest startup",lambda s:s["snapshotReady"])
        assert not initial_guest["agentAvailable"]
        host.wait("host startup",lambda s:s["snapshotReady"] and s["agentAvailable"])
        host.send("create",name="Pilot",description="")
        initial=host.wait("create",lambda s:s["project"].get("name")=="Pilot")
        project=initial["project"]["id"]
        revision=initial["project"]["revision"]
        before=json.loads(Path(initial["sourcePath"]).read_bytes())
        host.send("invite",address="127.0.0.1")
        invitation=host.wait("invite",lambda s:s.get("invitation"))["invitation"]
        guest.send("join",code=invitation,name="Guest")
        guest.wait("join",lambda s:s["remote"] and s["connected"] and s["project"].get("id")==project)
        guest.send("message",text="@centaur Set only the width to 612 pixels.",clientId=str(uuid.uuid4()),projectId=project)
        def saved(s):
            rows=s["project"].get("messages",[])
            return s["project"].get("revision")==revision+1 and any(
                row.get("agentDiagnostics",{}).get("recoveryOutcome")=="committed" for row in rows)
        g=guest.wait("shared corrected revision",saved)
        h=host.wait("host corrected revision",saved)
        target={**before,"width":612}
        assert json.loads(Path(h["sourcePath"]).read_bytes())==target
        assert json.loads(Path(g["sourcePath"]).read_bytes())==target
        ids=[{req for phase,req in p.phases if phase=="correcting"} for p in [host,guest]]
        assert len(ids[0])==1 and ids[0]==ids[1]
        messages=lambda s:[r["id"] for r in s["project"]["messages"]]
        assert messages(h)==messages(g)
        host.send("message",text="@centaur hold-open-fixture",clientId=str(uuid.uuid4()),projectId=project)
        running=guest.wait("shared active request",lambda s:s["project"].get("agentActivity",{}).get("requestId"))
        assert server.hold.wait(90)
        req=running["project"]["agentActivity"]["requestId"]
        guest.send("cancel",projectId=project,requestId=req)
        def cancelled(s):
            return not s["project"].get("agentActivity") and any(
                "stopped the agent" in r.get("text","") for r in s["project"].get("messages",[]))
        h=host.wait("host cancelled",cancelled)
        g=guest.wait("guest cancelled",cancelled)
        server.release.set()
        for snap in (h,g):
            assert snap["project"]["revision"]==revision+1
            assert json.loads(Path(snap["sourcePath"]).read_bytes())==target
            assert sum("stopped the agent" in r.get("text","") for r in snap["project"]["messages"])==1
        assert messages(h)==messages(g)
        a.out.write_text(json.dumps(dict(guestRuntimeAbsent=True, joined=True, sharedRecoveryPhases=True,
            guestRequestedEdit=True, exactSavedWidth=612, newRevisions=1, sharedStopConfirmations=1,
            synchronizedMessageIds=True, providerRequests=len(server.seen)),indent=2)+"\n")


if __name__=="__main__":
    main()
