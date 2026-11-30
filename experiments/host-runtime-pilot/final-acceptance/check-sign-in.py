"""Check an empty desktop profile using the Settings startup flags and upstream login.

Linux guests run headless. No browser, account, callback or credential is used.
Only an allowlist of observations leaves the temporary directory.
"""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import threading
from urllib.parse import parse_qs, urlsplit


def observe_startup(omp, env, home):
    flags = ["--mode", "rpc", "--no-session", "--no-skills", "--no-rules", "--no-tools",
             "--no-extensions", "--no-lsp", "--no-title"]
    reply = subprocess.run([omp, *flags], input='{"id":"check","type":"get_login_providers"}\n',
                           text=True, cwd=home, env=env, capture_output=True, timeout=55)
    providers = [json.loads(line) for line in reply.stdout.splitlines() if line.startswith("{")]
    return dict(settingsExit=reply.returncode,
                settingsListedProviders=any(p.get("id") == "check" and p.get("success") for p in providers),
                missingDefaultModel="No default model selected" in reply.stderr)


def observe_login(omp, env, home):
    process = subprocess.Popen([omp, "login", "openai-codex"], cwd=home, env=env,
                               start_new_session=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True)
    def stop():
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    deadline = threading.Timer(45, stop)
    deadline.start()
    try:
        for line in process.stdout:
            line = re.sub(r"\x1b\[[0-9;]*m", "", line).strip()
            if not line.startswith("https://"):
                continue
            url = urlsplit(line)
            q = parse_qs(url.query)
            return dict(loginCommandOfferedBrowser=True, openaiHTTPS=url.hostname == "auth.openai.com",
                        registeredClient=q.get("client_id") == ["dynamic_agent_client"],
                        dedicatedHost="ext_agent_host_id" in q,
                        planPermission="chatgpt.tokens.use.direct" in q.get("scope", [""])[0].split(),
                        codexCLI=q.get("codex_cli_simplified_flow") == ["true"],
                        identifiesOMP=q.get("originator") == ["omp"])
        return {"loginCommandOfferedBrowser": False}
    finally:
        deadline.cancel()
        stop()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        process.stdin.close()
        process.stdout.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("omp", type=Path)
    parser.add_argument("--headless-linux-login", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as home:
        env = dict(HOME=home, TMPDIR=home, PI_CODING_AGENT_DIR=home + "/agent",
                   PATH="/run/current-system/sw/bin:/usr/bin:/bin", DISABLE_AUTOUPDATER="1")
        result = observe_startup(args.omp.resolve(), env, home)
        if args.headless_linux_login:
            if not Path("/etc/NIXOS").is_file():
                raise SystemExit("Use a disposable headless NixOS guest")
            picker = subprocess.run([args.omp, "login"], input="0\n", cwd=home, env=env,
                                    text=True, capture_output=True, timeout=45)
            result["guideOpenedProviderPicker"] = (
                "Select a provider:" in picker.stdout and "Codex Subscription" in picker.stdout
            )
            result.update(observe_login(args.omp.resolve(), env, home))
        print(json.dumps(result))


if __name__ == "__main__":
    main()
