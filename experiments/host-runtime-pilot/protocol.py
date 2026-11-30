"""Exercise the real Settings client and signed OMP against an isolated image provider."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import sys
import tempfile

here = Path(__file__).resolve()
sys.path.insert(0, str(here.parent.parent / "lightweight-agent-runtime"))
from probe import FLAGS, INSTRUCTION, PNG, environment, provider, trial


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("omp", type=Path)
    parser.add_argument("settings_dir", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--emulated", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0,str(args.settings_dir))
    from omp_settings import OmpSettings

    wait = 120 if args.emulated else 30
    with tempfile.TemporaryDirectory() as temp, provider(lambda _: json.dumps({"kind":"question","message":"600"})) as server:
        work = Path(temp)
        cfg = environment(work / "home", server)
        # Entire process is disposable. No Settings request inherits an account from the runner.
        os.environ.clear()
        os.environ.update(cfg)
        service = OmpSettings(str(args.omp), lambda _: None, lambda f,*values: f(*values))
        def call(command, **opts):
            result=queue.Queue()
            service.request(command,result.put,**opts)
            reply=result.get(timeout=wait)
            assert reply.get("success"),command
            return reply.get("data",{})
        try:
            providers=call("get_login_providers").get("providers",[])
            families={p["id"] for p in providers}
            models=call("get_available_models").get("models",[])
            assert any(m.get("id")=="inkpad" and m.get("provider")=="fixture" for m in models)
            call("get_logout_accounts",providerId="openai-codex")
            call("set_model",provider="fixture",modelId="inkpad")
            state=call("get_state")
            assert state["model"]["id"]=="inkpad"
        finally:
            service.close()
        private=work/".centaur"
        private.mkdir()
        prompt=private/"prompt.txt"
        png=private/"sample.png"
        png.write_bytes(PNG)
        prompt.write_text("What is the default width?")
        cmd=[str(args.omp),*FLAGS,"--model","fixture/inkpad","@"+str(png),"@"+str(prompt),INSTRUCTION]
        ask=trial(cmd,cfg,work,server,timeout=wait)
        assert ask["correct"] and ask["firstMs"] is not None
        assert any(r["image"] and r["credential"] for r in ask["http"])
        assert all(not r["tools"] for r in ask["http"])
        args.out.write_text(json.dumps(dict(fiveSettingsCommands=True, modelSelected=True,
            loginMethods=len(families), imageSynchronized=True, imageSHA256=hashlib.sha256(PNG).hexdigest(),
            fixtureBearerAccepted=True, structuredAnswer=True, toolsAdvertised=False,
            firstActivityMs=ask["firstMs"]),indent=2)+"\n")

if __name__=="__main__":
    main()
