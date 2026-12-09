"""Host-local display of checked pixels. No source or textures survive the request."""

import base64
import binascii
import re

from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk
from viewport import PreviewViewport


class DraftPicture(Gtk.Picture):
    """Use the accepted compositor's alpha silhouette, blur, tint and offset."""

    def do_snapshot(self, snapshot):
        layer = Gtk.Snapshot.new()
        Gtk.Picture.do_snapshot(self, layer)
        node = layer.to_node()
        if node is None:
            return
        snapshot.save()
        snapshot.translate(Graphene.Point().init(0, 2))
        snapshot.push_mask(Gsk.MaskMode.ALPHA)
        snapshot.push_blur(6)
        snapshot.append_node(node)
        snapshot.pop()
        snapshot.pop()
        bounds = node.get_bounds()
        tint = Gdk.RGBA()
        tint.parse("rgba(0,0,0,0.12)")
        snapshot.append_color(
            tint,
            Graphene.Rect().init(
                bounds.get_x() - 24,
                bounds.get_y() - 24,
                bounds.get_width() + 48,
                bounds.get_height() + 48,
            ),
        )
        snapshot.pop()
        snapshot.restore()
        snapshot.append_node(node)


class DraftCanvas:
    def __init__(self, overlay, geometry_changed=None):
        self.overlay = overlay
        self.geometry_changed = geometry_changed
        self.viewport = self.frame = self.committed_revision = None
        self.badge = Gtk.Label(
            label="Draft preview", halign=Gtk.Align.START, valign=Gtk.Align.START
        )
        self.badge.set_margin_top(12)
        self.badge.set_margin_start(12)
        self.badge.add_css_class("dim-label")
        self.badge.set_can_target(False)
        self.badge.set_visible(False)
        overlay.add_overlay(self.badge)

    @property
    def active(self):
        return self.frame is not None

    def current(self, activity, revision, proposal):
        if self.committed_revision is not None:
            return self.committed_revision == revision
        return (
            activity.get("requestId") == self.frame["request"]
            and activity.get("runId") == self.frame["run"]
            and self.frame["revision"] == revision
            and not proposal.get("conflict")
        )

    def committed(self, event):
        if (
            self.active
            and all(
                event.get(k) == self.frame[k]
                for k in ("run", "project", "sourceSha256")
            )
            and event.get("revision") == self.frame["revision"] + 1
        ):
            self.committed_revision = event["revision"]

    def ready_for(self, key):
        return (
            self.active
            and self.committed_revision is not None
            and key == (self.frame["project"], self.committed_revision)
        )

    def show_frame(self, event, activity, revision, accepted, zoom):
        if (
            event.get("revision") != revision
            or not activity.get("requestId")
            or not activity.get("runId")
            or event.get("request") != activity["requestId"]
            or event.get("run") != activity["runId"]
            or not isinstance(event.get("draft"), int)
            or not 1 <= event["draft"] <= 6
            or not re.fullmatch(r"[a-f0-9]{64}", event.get("sourceSha256", ""))
            or self.committed_revision is not None
            or (
                self.active
                and (
                    event["run"] != self.frame["run"]
                    or event["draft"] <= self.frame["draft"]
                )
            )
        ):
            return False
        width, height = event["width"], event["height"]
        encoded = event.get("png", "")
        if not (
            120 <= width <= 1280
            and 120 <= height <= 1024
            and 0 < len(encoded) <= 256 * 1024
        ):
            return False
        try:
            png = base64.b64decode(encoded, validate=True)
            texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(png))
        except (binascii.Error, GLib.Error, ValueError):
            return False
        if (texture.get_width(), texture.get_height()) != (width, height):
            return False
        self.frame = {
            k: event[k]
            for k in ("run", "request", "project", "revision", "draft", "sourceSha256")
        }
        if self.viewport is None:
            self.picture = DraftPicture(can_shrink=True)
            self.picture.set_overflow(Gtk.Overflow.VISIBLE)
            self.picture.set_can_target(False)
            self.viewport = PreviewViewport(self.picture, width, height, self.geometry_changed)
            self.viewport.model.gutter = 0
            self.viewport.model.mode = zoom
            if accepted:
                self.viewport.model.pan_x, self.viewport.model.pan_y = (
                    accepted.model.pan_x,
                    accepted.model.pan_y,
                )
            self.overlay.add_overlay(self.viewport)
            self.viewport.insert_before(self.overlay, self.badge)
        self.viewport.model.app_width, self.viewport.model.app_height = width, height
        self.picture.set_paintable(texture)
        self.viewport.queue_allocate()
        self.badge.set_visible(True)
        return True

    def clear(self, accepted):
        if self.viewport:
            if accepted:
                accepted.model.mode = self.viewport.model.mode
                accepted.model.pan_x, accepted.model.pan_y = (
                    self.viewport.model.pan_x,
                    self.viewport.model.pan_y,
                )
                accepted.queue_allocate()
            self.viewport.release()
            self.overlay.remove_overlay(self.viewport)
        self.viewport = self.frame = self.picture = self.committed_revision = None
        self.badge.set_visible(False)
        if self.geometry_changed:
            self.geometry_changed()
