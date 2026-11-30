"""One end of a two-machine test. The coordinator relays a disposable invitation over stdin."""
import argparse
import contextlib
import hashlib
import json
from pathlib import Path
import platform
import sys
import tempfile
import uuid

from peers import Peer, provider, answer


def send_record(**record):
    print(json.dumps(record), flush=True)


def read_record():
    return json.loads(input())


def digest(document):
    return hashlib.sha256(json.dumps(document, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=("Host", "Guest"))
    parser.add_argument("--bin", type=Path, required=True)
    parser.add_argument("--omp", type=Path)
    args = parser.parse_args()
    host = args.role == "Host"
    if host and (args.omp is None or not args.omp.is_file()):
        parser.error("The Host requires the verified executable")
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp, provider(answer) as endpoint, contextlib.ExitStack() as stack:
        work = Path(tmp)
        executable = args.omp if host else work / "no-guest-runtime"
        peer = Peer(args.bin, work, args.role, endpoint, executable, args.bin / "centaur-gtk4-preview")
        stack.callback(peer.close)
        start = peer.wait("startup", lambda s: s["snapshotReady"])
        assert bool(start["agentAvailable"]) == host
        if host:
            peer.send("create", name="Signed package collaboration", description="")
            project = peer.wait("create", lambda s: s["project"].get("name") == "Signed package collaboration")
            wanted = json.loads(Path(project["sourcePath"]).read_bytes())
            wanted["width"] = 612
            peer.send("invite", address="127.0.0.1")
            invitation = peer.wait("invitation", lambda s: s.get("invitation"))["invitation"]
            send_record(invitation=invitation)
        else:
            peer.send("join", code=read_record()["invitation"], name="Guest")
            project = peer.wait("connect", lambda s: s.get("remote") and s.get("connected") and s["project"].get("id"))
            wanted = json.loads(Path(project["sourcePath"]).read_bytes())
            wanted["width"] = 612
        base = project["project"]["revision"]
        project_id = project["project"]["id"]
        if not host:
            peer.send("message", text="@centaur Change only the width to 612.", projectId=project_id,
                      clientId=str(uuid.uuid4()))
        changed = peer.wait("synchronized edit", lambda s: s["project"].get("revision") == base + 1 and any(
            m.get("agentDiagnostics", {}).get("recoveryOutcome") == "committed" for m in s["project"]["messages"]))
        assert json.loads(Path(changed["sourcePath"]).read_bytes()) == wanted
        correction_ids = {req for phase, req in peer.phases if phase == "correcting"}
        assert len(correction_ids) == 1
        if host:
            peer.send("message", text="@centaur hold-open-fixture", projectId=project_id, clientId=str(uuid.uuid4()))
            assert endpoint.hold.wait(100)
            send_record(active=True)
        else:
            active = peer.wait("active request", lambda s: s["project"].get("agentActivity", {}).get("requestId"))
            assert read_record().get("active") is True
            peer.send("cancel", projectId=project_id, requestId=active["project"]["agentActivity"]["requestId"])
        final = peer.wait("shared Stop", lambda s: not s["project"].get("agentActivity") and any(
            "stopped the agent" in m.get("text", "") for m in s["project"]["messages"]))
        endpoint.release.set()
        messages = final["project"]["messages"]
        assert sum("stopped the agent" in m.get("text", "") for m in messages) == 1
        assert final["project"]["revision"] == base + 1 and json.loads(Path(final["sourcePath"]).read_bytes()) == wanted
        send_record(system=platform.machine(), role=args.role, source=digest(wanted), messages=digest([m["id"] for m in messages]),
                    correctingRequest=digest(sorted(correction_ids)), newRevisions=1, width=612, stopMessages=1,
                    localProviderRequests=len(endpoint.seen))
        assert read_record().get("finish") is True


if __name__ == "__main__":
    main()
