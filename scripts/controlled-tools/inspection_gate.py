"""Exercise the exact checker, Host and OMP using an offline image-capable provider."""

import argparse
import base64
import copy
import hashlib
import io
import json
import os
import runpy
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
gate = runpy.run_path(str(HERE / "check.py"))
fixture = runpy.run_path(str(HERE / "visual_fixture.py"))


def edit(draft, old, new):
    return {
        "draft": draft,
        "edits": [{"file": "style.css", "find": old, "replace": new}],
    }


def png_url(value):
    if isinstance(value, dict):
        if value.get("type") == "image_url":
            yield value["image_url"]["url"]
        else:
            for child in value.values():
                yield from png_url(child)
    if isinstance(value, list):
        for child in value:
            yield from png_url(child)


class Provider(gate["Provider"]):
    def do_POST(self):
        size = int(self.headers["Content-Length"])
        if self.path != "/v1/chat/completions" or size > 2 * 1024 * 1024:
            self.send_error(400)
            return
        body = json.loads(self.rfile.read(size))
        finish, delta = "stop", {"content": "Available."}
        messages = body["messages"]
        urls = list(png_url(messages))
        if "Inspect this single private GTK draft image" in str(messages):
            assert not body.get("tools") and len(urls) == 1
            assert fixture["BRIEF"] in str(messages)
            assert urls[0].startswith("data:image/png;base64,")
            png = base64.b64decode(urls[0].split(",", 1)[1], validate=True)
            assert 0 < len(png) <= 192 * 1024
            image = Image.open(io.BytesIO(png)).convert("RGB")
            assert image.size == (520, 460)
            # Measure the title in the actual pixels supplied to this model.
            left = next(
                x
                for x in range(image.width)
                if image.getpixel((x, 1)) == (220, 234, 242)
            )
            self.server.edges.append(left)
            (self.server.out / f"draft-{len(self.server.edges)}.png").write_bytes(png)
            self.server.images.append(hashlib.sha256(png).hexdigest())
            delta = {
                "content": f"The title begins at {left} px. The editor starts at 24 px."
            }
        elif fixture["BRIEF"] in str(messages):
            assert not urls, "Pixels entered the editing conversation"
            calls = [m for m in body["messages"] if m["role"] == "tool"]
            n = len(calls)
            assert {t["function"]["name"] for t in body["tools"]} == {
                "edit_app",
                "see_app",
                "submit_change",
                "check_app",
                "app_history",
                "read_app_files",
            }
            steps = [
                ("edit_app", edit(0, "font-size: 15px", "font-size: 21px")),
                ("see_app", {"draft": 1}),
                ("edit_app", edit(1, "margin-left: 4px", "margin-left: 24px")),
                ("see_app", {"draft": 2}),
                (
                    "submit_change",
                    {
                        "draft": 2,
                        "conflict": None,
                        "message": "Aligned the notebook heading.",
                    },
                ),
            ]
            if n in (2, 4):
                expected = 4 if n == 2 else 24
                assert f"title begins at {expected} px" in str(calls[-1])
                assert "sourceSha256" in str(calls[-1])
            if n < len(steps):
                tool, args = steps[n]
                finish = "tool_calls"
                delta = {
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": f"visual{n}",
                            "type": "function",
                            "function": {"name": tool, "arguments": json.dumps(args)},
                        }
                    ]
                }
            else:
                delta = {"content": '{"kind":"submitted"}'}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for fragment, reason in [
            ({"role": "assistant"}, None),
            (delta, None),
            ({}, finish),
        ]:
            data = {
                "id": "fixture",
                "model": "notebook",
                "choices": [{"index": 0, "delta": fragment, "finish_reason": reason}],
            }
            self.wfile.write(("data: " + json.dumps(data) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")


def main():
    p = argparse.ArgumentParser()
    for key in ("bin-dir", "omp", "checker", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--view", required=True, type=Path)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    args.omp = str(args.omp.resolve())
    args.model = "fixture/notebook"
    args.runner = args.bin_dir / "centaur-gtk4-preview"
    template = json.loads(
        (HERE.parents[1] / "tests/fixtures/prompts/editor.json").read_bytes()
    )
    with (
        tempfile.TemporaryDirectory() as directory,
        ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server,
    ):
        root = Path(directory)
        (root / "measure-fonts").touch()
        args.editor = root / "editor.json"
        before = fixture["notebook"](template)
        args.editor.write_text(json.dumps(before))
        after = copy.deepcopy(before)
        after["files"]["style.css"] = (
            after["files"]["style.css"]
            .replace("15px", "21px")
            .replace("4px; background", "24px; background", 1)
        )
        # The source never comes from an owner profile.
        private = root / "agent"
        private.mkdir()
        (root / "observer").symlink_to(args.omp)
        (private / "models.yml").write_text(
            json.dumps(
                {
                    "providers": {
                        "fixture": {
                            "baseUrl": f"http://127.0.0.1:{server.server_port}/v1",
                            "api": "openai-completions",
                            "apiKey": "synthetic",
                            "models": [
                                {
                                    "id": "notebook",
                                    "name": "Notebook",
                                    "input": ["text", "image"],
                                    "contextWindow": 65536,
                                    "maxTokens": 2048,
                                }
                            ],
                        }
                    }
                }
            )
        )
        os.environ.update(
            HOME=directory,
            XDG_CONFIG_HOME=str(root / "config"),
            XDG_STATE_HOME=str(root / "state"),
            XDG_CACHE_HOME=str(root / "cache"),
            XDG_DATA_HOME=str(root / "data"),
            PI_CODING_AGENT_DIR=str(private),
            PI_OFFLINE="1",
            DISABLE_AUTOUPDATER="1",
            CENTAUR_AGENT_TOOLS="iterative",
            CENTAUR_AGENT_DRAFT_CHECKER=str(args.checker.resolve()),
            QT_QPA_PLATFORM="offscreen",
        )
        server.out, server.edges, server.images = args.out, [], []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            spec = {
                "text": fixture["BRIEF"],
                "expected": after,
                "revision": 2,
                "state": {},
                "message": "Aligned the notebook heading.",
                "inspectDraft": True,
            }
            Observer = runpy.run_path(str(HERE / "inspection_live.py"))[
                "ActivityObserver"
            ]
            observer = Observer(
                [args.view, "--private-display", args.bin_dir.resolve().parent], root
            )
            # A fresh console need not have Centaur's fonts. The packaged test
            # window must establish its own font configuration.
            empty_config = root / "empty-fonts.conf"
            empty_config.write_text("<fontconfig/>")

            def open_view(data, project, environment):
                observer.open(data, project, dict(environment, FONTCONFIG_FILE=str(empty_config)))

            spec.update(on_open=open_view, on_finish=observer.close)
            result = gate["sample"](
                args, root, "refine", spec, replay_direct=False, timeout_seconds=70
            )
            print("Private image gate:", result, flush=True)
            assert (
                result["verified"]
                and server.edges == [4, 24]
                and len(set(server.images)) == 2
            )
            assert (
                result["controlledTools"]["captures"] == 2
                and result["controlledTools"]["checks"] == 2
            )
            assert any(phase == "inspecting_draft" for phase, _ in result["phases"])
            # Stop while the worker is starting. A late image cannot reach the provider.
            spec.pop("on_open")
            spec.pop("on_finish")
            painted = [
                json.loads(line)["caption"]
                for line in (root / "painted.jsonl").read_text().splitlines()
            ]
            fonts = json.loads((root / "caption-fonts.json").read_bytes())
            for widget, family, filename in (
                ("activity", "Inter Tight", "inter-tight/InterTight-Variable.ttf"),
                ("modelBadge", "Inter", "inter/Inter-Regular.ttf"),
            ):
                file = HERE.parents[1] / "assets/fonts" / filename
                assert fonts[widget] and all(
                    face["family"] == family and face["weight"] == 400
                    and face["sha256"] == hashlib.sha256(file.read_bytes()).hexdigest()
                    for face in fonts[widget]
                ), fonts
            (args.out / "caption-fonts.json").write_text(json.dumps(fonts, indent=2))
            assert painted, "The GTK tile never painted any activity"
            (args.out / "painted-captions.json").write_text(json.dumps(painted))
            stopped = gate["sample"](
                args,
                root,
                "stop",
                dict(spec, stopAt="inspecting_draft"),
                replay_direct=False,
                timeout_seconds=70,
            )
            assert stopped["verified"] and server.edges == [4, 24]
            disconnected = gate["sample"](
                args,
                root,
                "disconnect",
                dict(
                    spec,
                    disconnectAt="inspecting_draft",
                    assess=lambda old, new, state, unchanged: (
                        unchanged
                        and state.get("revision") == 1
                        and not state.get("activeRequest")
                    ),
                ),
                replay_direct=False,
                timeout_seconds=70,
            )
            assert disconnected["verified"] and disconnected["termination"][
                "codes"
            ] == ["inspection_disconnected"]
            assert server.edges == [4, 24]
            (args.out / "result.json").write_text(
                json.dumps(
                    {
                        "accepted": result,
                        "cancelled": stopped,
                        "disconnected": disconnected,
                        "edges": server.edges,
                        "pngSha256": server.images,
                    },
                    indent=2,
                )
            )
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
