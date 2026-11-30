"""Check a direct signed OMP request against the authorized private model, without saving its output."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"lightweight-agent-runtime"))
from probe import FLAGS, PNG, environment


def main():
    p = argparse.ArgumentParser()
    p.add_argument("omp", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--port", type=int, required=True)
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as d:
        work = Path(d)
        env = environment(work/"home", SimpleNamespace(server_port=args.port))
        image = work/"sample.png"
        image.write_bytes(PNG)
        call = [str(args.omp), *FLAGS, "--model", "fixture/inkpad", "@"+str(image),
                "What colour is this picture? Respond with its colour in one word."]
        report = dict(answerIdentifiedColour=False, providerError=False, timedOut=False)
        try:
            res = subprocess.run(call, cwd=work, env=env, input=b"", stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, timeout=100)
            report["exitCode"] = res.returncode
            for line in res.stdout.splitlines():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                msg = event.get("message", {})
                if event.get("type") == "message_end" and msg.get("role") == "assistant":
                    report["providerError"] |= msg.get("stopReason") in ("error", "aborted")
                    text = " ".join(part.get("text","") for part in msg.get("content",[]) if part.get("type")=="text")
                    answer = text.strip(" \r\n\t.*!\"").lower()
                    report["answerIdentifiedColour"] |= bool(re.fullmatch(
                        r"(?:(?:the (?:image|picture|colour|color)|it) is )?(?:solid |bright )?red", answer))
        except subprocess.TimeoutExpired:
            report["timedOut"] = True
        args.out.write_text(json.dumps(report, indent=2)+"\n")


if __name__=="__main__":
    main()
