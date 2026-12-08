"""Observe the real GTK activity tile without launching the generated editor."""

import json
import sys
import time
from pathlib import Path

package, data, project, destination = sys.argv[1:]
sys.path.insert(0, package + "/share/centaur-gtk4-test")
from shell import Centaur, GLib


class ActivityView(Centaur):
    def start_preview(self, force=False):
        # Generated code is exercised only inside the private renderer.
        return False

    def do_activate(self):
        super().do_activate()
        self.updates.next_check = float("inf")
        self.previous = None
        self.ready = False
        self.measure_fonts = Path(destination, "measure-fonts").is_file()

        def open_fixture():
            if not self.data.get("snapshotReady"):
                return True
            self.open_project(project)
            return False

        GLib.timeout_add(50, open_fixture)
        self.window.get_frame_clock().connect("after-paint", self.painted)

    def painted(self, clock):
        if self.page != "workspace" or self.project.get("id") != project:
            return
        if not self.busy_text.get_mapped():
            if not self.ready:
                Path(destination, "ready").touch()
                self.ready = True
            return
        visible, bounds = self.busy_text.compute_bounds(self.chat_scroll)
        if (
            not visible
            or bounds.get_y() + bounds.get_height() <= 0
            or bounds.get_y() >= self.chat_scroll.get_height()
        ):
            return
        if self.measure_fonts:
            sys.path.insert(0, str(Path(__file__).parent))
            from painted_fonts import painted_fonts
            faces = {"activity": painted_fonts(self.busy_text), "modelBadge": painted_fonts(self.model_caption)}
            if all(faces.values()):
                Path(destination, "caption-fonts.json").write_text(json.dumps(faces))
                self.measure_fonts = False
        text = self.busy_text.get_text()
        if text != self.previous:
            self.previous = text
            with Path(destination, "painted.jsonl").open("a") as f:
                print(
                    json.dumps({"monotonic": time.monotonic(), "caption": text}), file=f
                )


app = ActivityView(Path(data))
app.run([])
