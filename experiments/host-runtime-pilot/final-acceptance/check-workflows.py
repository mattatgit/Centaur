"""Exercise a personally authorised, disposable OMP session through Centaur.

Start this only after the operator has approved the displayed provider consent.
Never open OMP account files or print RPC payloads.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "lightweight-agent-runtime"))
import inkpad

INKPAD = "44ee77597c39eb2634478d7d5c4dddfc32fb76e91c562b097b2d74ec00e3f96d"
PROVIDER = "openai-codex"
MODEL = "gpt-6.1-sol"


def run(args):
    sys.path.insert(0, str(args.settings_dir))
    from omp_settings import OmpSettings
    if args.profile == Path.home().resolve() or not args.profile.is_dir():
        raise ValueError("Supply the separate test account profile")
    if hashlib.sha256(args.editor.read_bytes()).hexdigest() != INKPAD:
        raise ValueError("Expected the accepted disposable Inkpad revision")
    test_env = {k: os.environ[k] for k in ("PATH", "DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR",
                "DBUS_SESSION_BUS_ADDRESS", "GDK_BACKEND", "SSL_CERT_FILE") if k in os.environ}
    test_env.update(HOME=str(args.profile), PI_CODING_AGENT_DIR=str(args.profile / ".omp/agent"),
                    TMPDIR=str(args.profile / "tmp"), DISABLE_AUTOUPDATER="1")
    os.environ.clear()
    os.environ.update(test_env)
    service = OmpSettings(str(args.omp), lambda _: None, lambda f,*a: f(*a))
    def call(kind, **fields):
        result = queue.Queue()
        service.request(kind, result.put, **fields)
        response = result.get(timeout=55)
        if not response.get("success"):
            raise RuntimeError("Settings could not complete " + kind)
        return response.get("data", {})
    try:
        accounts = call("get_logout_accounts", providerId=PROVIDER).get("accounts", [])
        if len(accounts) != 1:
            raise ValueError("Expected exactly one freshly connected test account")
        if args.logout:
            call("logout", providerId=PROVIDER, credentialId=accounts[0]["credentialId"])
            assert not call("get_logout_accounts", providerId=PROVIDER).get("accounts")
            print(json.dumps(dict(loggedOut=True)))
            return
        models = call("get_available_models").get("models", [])
        if not any(m.get("provider") == PROVIDER and m.get("id") == MODEL for m in models):
            raise ValueError("The target model is unavailable to this test account")
        call("set_model", provider=PROVIDER, modelId=MODEL)
        state = call("get_state").get("model") or {}
        assert state.get("provider") == PROVIDER and state.get("id") == MODEL
        print(json.dumps(dict(modelSelected=True, settingsRefresh=True)), flush=True)
    finally:
        service.close()
    with tempfile.TemporaryDirectory(prefix="ch-", dir="/tmp") as temp:
        stage = Path(temp)
        for task in ("info", "edit", "visual", "recovery", "cancel"):
            cli = str(args.omp)
            if task == "recovery":
                cli = stage / "first-invalid"
                cli.write_text(f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
try:
    Path({str(stage / 'injected')!r}).touch(exist_ok=False)
except FileExistsError:
    os.execv({str(args.omp)!r}, [{str(args.omp)!r}] + sys.argv[1:])
print(json.dumps(dict(type="message_end", message=dict(role="assistant", stopReason="stop", content=[dict(type="text", text="invalid edit")]))))
""")
                cli.chmod(0o700)
            row = inkpad.run(args, task, stage / task, test_env, str(cli), model=PROVIDER + "/" + MODEL)
            if task == "recovery":
                row["observedCorrection"] = any("correct" in phase for phase, ms in row["phases"])
                row["verified"] = row["verified"] and row["observedCorrection"] and row.get("revision") == 2
            report = {k: row[k] for k in ("task", "verified", "unchanged", "revision", "stopToSettledMs",
                                           "observedCorrection", "errorCodes") if k in row}
            print(json.dumps(report), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("profile", "omp", "bin-dir", "settings-dir", "checker", "editor"):
        parser.add_argument("--" + name, type=lambda s: Path(s).resolve(), required=True)
    parser.add_argument("--logout", action="store_true")
    run(parser.parse_args())
