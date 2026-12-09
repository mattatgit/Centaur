"""Observe the real experimental canvas within the disposable test display."""

import base64
import json
import resource
import os
import subprocess
import sys
import time
from pathlib import Path

package, data, project, directory = sys.argv[1:]
out = Path(directory)
sys.path.insert(0, package + "/share/centaur-gtk4-test")
from shell import Centaur, GLib, Gtk, Graphene


class CanvasView(Centaur):
    def receive(self, event):
        if event.get("type") == "localDraftFrame":
            self.last_event = event
        super().receive(event)
        if (
            event.get("type") == "localDraftFrame"
            and (self.test_case == "simple" or self.test_case.startswith("surface-"))
            and self.draft_canvas.active
        ):
            (out / "private-window.png").write_bytes(
                base64.b64decode(event["png"], validate=True)
            )
        if (
            event.get("code") == "local_service_disconnected"
            and self.test_case == "reconnect"
        ):
            assert not self.draft_canvas.active
            (out / "disconnected").touch()

    def do_activate(self):
        super().do_activate()
        self.updates.next_check = float("inf")
        self.shown = set()
        self.opening = False
        self.test_case = out.name
        self.restarted = (out / "disconnected").exists()
        self.window.get_frame_clock().connect("after-paint", self.painted)

        def open_project():
            if not self.data.get("snapshotReady"):
                return True
            self.open_project(project)
            return False

        GLib.timeout_add(50, open_project)

    def painted(self, clock):
        if self.page != "workspace" or self.project.get("id") != project:
            return
        if not self.draft_canvas.active:
            if not self.opening and self.canvas_subscription == project:
                if self.test_case == "existing":
                    if (
                        not self.viewport
                        or not self.backend
                        or not self.child_report.exists()
                    ):
                        return
                    self.zoom.set_selected(3)
                    self.viewport.drag_update(None, 42, 0)
                else:
                    self.zoom.set_selected(1)
                self.opening = True
                if self.restarted:
                    assert (
                        self.project.get("creationPending")
                        and not self.draft_canvas.active
                    )
                    (out / "fresh").touch()
                (out / "ready").touch()
            self.record_settlement()
            return
        canvas = self.draft_canvas
        number = canvas.frame["draft"]
        if (
            number in self.shown
            or not canvas.picture.get_mapped()
            or not canvas.picture.get_width()
        ):
            return
        # Capture the GTK canvas only, after painting, from its own widget tree.
        painted_at = time.monotonic()
        if not self.save_canvas(f"canvas-{number}"):
            return
        if self.test_case.startswith("surface-"):
            self.save_canvas("draft-layer", canvas.viewport)
        if self.test_case in ("simple", "existing"):
            dots = self.canvas_dots
            if not self.save_canvas("dots", dots):
                (out / "dot-diagnostics.json").write_text(json.dumps({
                    "size": [dots.get_width(), dots.get_height()],
                    "mapped": dots.get_mapped(),
                    "visible": dots.get_visible(),
                    "tile": dots.tile_geometry,
                    "transform": self.canvas_transform(),
                }))
            import cairo

            width, height = self.ink.get_width(), self.ink.get_height()
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
            old = self.data.get("grid", {})
            try:
                self.data["grid"] = dict(old, enabled=True)
                self.draw_ink(self.ink, cairo.Context(surface), width, height)
            finally:
                self.data["grid"] = old
            surface.write_to_png(str(out / "guides.png"))
        self.shown.add(number)
        geometry = canvas.viewport.describe()
        assert self.canvas_snapshot() is None and not self.build_tools.get_sensitive()
        assert (
            geometry["mode"] == ("125%" if self.test_case == "existing" else "75%")
            and self.project["revision"] == canvas.frame["revision"]
        )
        if self.test_case == "existing":
            assert geometry["app_width"] == 1160 and geometry["pan_x"] == 42
        else:
            assert geometry["app_width"] == 520
        if self.project.get("creationPending"):
            assert self.backend is None and not Path(self.data["sourcePath"]).exists()
        with (out / "paints.jsonl").open("a") as log:
            print(
                json.dumps(
                    {
                        "draft": number,
                        "monotonic": painted_at,
                        "geometry": geometry,
                        "sourceSha256": canvas.frame["sourceSha256"],
                        "gtkMaxRssKiB": resource.getrusage(
                            resource.RUSAGE_SELF
                        ).ru_maxrss,
                    }
                ),
                file=log,
            )
        if self.test_case == "switch":
            GLib.idle_add(self.switch_away)
        elif self.test_case == "reconnect":
            self.service.process.terminate()
        elif self.test_case == "stop-after":
            GLib.idle_add(self.stop_request)

    def record_settlement(self):
        if (
            not (self.shown or self.restarted)
            or not self.data.get("connected")
            or self.data.get("busy")
            or self.project.get("agentActivity")
            or (out / "settled").exists()
        ):
            return
        if self.test_case in ("stop-after", "final-failure"):
            marker = "stopped" if self.test_case == "stop-after" else "native check"
            if not self.project.get("creationPending") or not any(
                marker in message["text"].lower()
                for message in self.project.get("messages", [])
            ):
                return
        elif (
            self.project.get("revision") != 2
            or self.preview_key != (project, 2)
            or not self.backend
            or not self.child_report.exists()
        ):
            return
        if self.test_case == "existing":
            assert self.viewport.describe()["pan_x"] == 42
        if self.test_case == "simple" and (out / "accepted.png").exists():
            if self.reopen_preview.get_visible() and not getattr(
                self, "reopening", False
            ):
                self.reopening = True
                self.reopen_preview.emit("clicked")
                return
            if (
                not getattr(self, "reopening", False)
                or self.backend.process is None
                or self.backend.process.poll() is not None
            ):
                return
            if (
                self.child_report.exists()
                and self.backend.process.pid != self.closed_pid
            ):
                (out / "reopened").touch()
                self.publish_settlement(self.first_interactive)
            return
        painted_at = time.monotonic()
        if self.project.get("revision") == 2 and not self.save_canvas("accepted"):
            return
        if self.test_case.startswith("surface-"):
            self.save_canvas("accepted-layer", self.viewport)
        if self.test_case == "simple":
            self.first_interactive = painted_at
            self.closed_pid = self.backend.process.pid
            geometry = self.viewport.describe()
            point = Graphene.Point().init(
                geometry["app_x"] + (geometry["app_width"] - 18) * geometry["scale"],
                geometry["app_y"] + 18 * geometry["scale"],
            )
            ok, target = self.viewport.compute_point(self.window, point)
            assert ok and self.window.get_mapped()
            import gi

            gi.require_version("GdkX11", "4.0")
            from gi.repository import GdkX11

            xid = GdkX11.X11Surface.get_xid(self.window.get_surface())
            subprocess.run(
                [
                    os.environ["CENTAUR_TEST_XDOTOOL"],
                    "mousemove",
                    "--window",
                    str(xid),
                    str(round(target.x)),
                    str(round(target.y)),
                    "click",
                    "1",
                ],
                check=True,
                timeout=2,
            )
        else:
            self.publish_settlement(painted_at)

    def publish_settlement(self, timestamp):
        # The observer may be stopped as soon as the gate sees this filename.
        # Publish the time only after its contents have been written and closed.
        pending = out / "settled.tmp"
        pending.write_text(str(timestamp))
        pending.replace(out / "settled")

    def save_canvas(self, name, widget=None):
        snapshot = Gtk.Snapshot.new()
        width, height = self.overlay.get_width(), self.overlay.get_height()
        Gtk.WidgetPaintable.new(widget or self.overlay).snapshot(
            snapshot, width, height
        )
        node = snapshot.to_node()
        if node is None:
            return False
        image = self.window.get_renderer().render_texture(
            node, Graphene.Rect().init(0, 0, width, height)
        )
        if not image.save_to_png(str(out / f"{name}.png")):
            raise RuntimeError("Canvas evidence was not saved")
        return True

    def switch_away(self):
        frame = self.draft_canvas.frame
        delayed = dict(self.last_event)
        for change in (
            {"revision": frame["revision"] + 1},
            {"run": "old-run"},
            {"draft": frame["draft"]},
        ):
            self.receive(dict(delayed, **change))
            assert self.draft_canvas.frame is frame
        self.navigate("projects")
        assert not self.draft_canvas.active
        self.navigate("workspace")
        self.receive(delayed)
        assert not self.draft_canvas.active
        (out / "switched").touch()
        return False


CanvasView(Path(data)).run([])
