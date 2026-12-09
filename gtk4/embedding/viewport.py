"""GTK viewport; native embedding/lifecycle remains in the backend."""
import math

import cairo
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gsk', '4.0')
gi.require_version('Graphene', '1.0')
from gi.repository import Graphene, Gsk, Gtk
from viewport_model import ViewportModel, grid_lattice


class CanvasDots(Gtk.DrawingArea):
    def __init__(self, transform, spacing):
        super().__init__(hexpand=True, vexpand=True, can_target=False)
        self.transform = transform
        self.spacing = spacing
        self.tile = None
        self.tile_geometry = None
        self.set_draw_func(self.draw_dots)

    def draw_dots(self, area, cr, width, height):
        g = self.transform() or dict(app_x=width/2, app_y=height/2, scale=1)
        x, y, pitch = grid_lattice(g, self.spacing())
        # Rasterise one antialiased circle. The pattern transform keeps the
        # logical pitch exact, including fractional Fit zoom and pan offsets.
        side = max(2, round(pitch * self.get_scale_factor()))
        radius = min(.85 * g['scale'] / pitch, .25) * side
        if self.tile_geometry != (side, radius):
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, side, side)
            brush = cairo.Context(surface)
            brush.set_source_rgb(217/255, 217/255, 217/255)
            brush.arc(side/2, side/2, radius, 0, 2*math.pi)
            brush.fill()
            self.tile = cairo.SurfacePattern(surface)
            self.tile.set_extend(cairo.EXTEND_REPEAT)
            self.tile.set_filter(cairo.FILTER_BILINEAR)
            self.tile_geometry = side, radius
        cr.save()
        cr.translate(x-pitch/2, y-pitch/2)
        cr.scale(pitch/side, pitch/side)
        cr.set_source(self.tile)
        cr.paint()
        cr.restore()


class PreviewViewport(Gtk.Widget):
    __gtype_name__ = 'CentaurPreviewViewport'

    def __init__(self, child, width, height, geometry_changed=None):
        super().__init__(hexpand=True, vexpand=True)
        self.paint_witness = None
        self.geometry_changed = geometry_changed
        self.child = child
        self.model = ViewportModel(width, height)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        child.set_parent(self)
        drag = Gtk.GestureDrag(button=2, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        drag.connect('drag-begin', self.drag_begin)
        drag.connect('drag-update', self.drag_update)
        self.add_controller(drag)
        self.drag_origin = (0, 0)
        self.drag_count = self.drag_updates = 0

    def do_contains(self, x, y):
        # Transparent canvas space is still a target for panning gestures.
        return 0 <= x < self.get_width() and 0 <= y < self.get_height()

    def do_measure(self, orientation, for_size):
        return (100, 560 if orientation == Gtk.Orientation.HORIZONTAL else 640, -1, -1)

    def do_size_allocate(self, width, height, baseline):
        if self.child is None:
            return
        geometry = self.model.geometry(width, height)
        self.child.measure(Gtk.Orientation.HORIZONTAL, -1)
        self.child.measure(Gtk.Orientation.VERTICAL, geometry['stage_width'])
        point = Graphene.Point().init(geometry['stage_x'], geometry['stage_y'])
        transform = Gsk.Transform.new().translate(point).scale(geometry['scale'], geometry['scale'])
        # GTK uses this same transform for snapshotting and input picking. The
        # compositor's allocation/output stays constant when only zoom changes.
        self.child.allocate(geometry['stage_width'], geometry['stage_height'], -1, transform)
        if self.geometry_changed:
            self.geometry_changed()

    def do_snapshot(self, snapshot):
        if self.child is not None:
            self.snapshot_child(self.child, snapshot)
            witness = self.paint_witness
            clock = self.get_frame_clock()
            if witness and clock and self.get_mapped():
                self.paint_witness = None
                def after_paint(frame_clock):
                    frame_clock.disconnect(handler)
                    if self.child and self.get_mapped():
                        witness()
                handler = clock.connect('after-paint', after_paint)

    def on_next_paint(self, witness):
        self.paint_witness = witness
        self.queue_draw()

    def set_zoom(self, mode):
        self.model.select(mode, self.get_width(), self.get_height())
        self.queue_allocate()

    def centre(self):
        self.model.pan_x = self.model.pan_y = 0
        self.queue_allocate()

    def drag_begin(self, gesture, x, y):
        self.drag_count += 1
        geometry = self.describe()
        if (self.model.app_width*geometry['scale'] <= self.get_width()-32+1e-6 and
                self.model.app_height*geometry['scale'] <= self.get_height()-32+1e-6):
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        self.drag_origin = (geometry['pan_x'], geometry['pan_y'])
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)

    def drag_update(self, gesture, dx, dy):
        self.drag_updates += 1
        self.model.pan_x = self.drag_origin[0] + dx
        self.model.pan_y = self.drag_origin[1] + dy
        self.queue_allocate()

    def describe(self):
        data = self.model.geometry(self.get_width(), self.get_height())
        data.update(drag_count=self.drag_count, drag_updates=self.drag_updates)
        return data

    def release(self):
        if self.child is not None:
            self.child.unparent()
            self.child = None
