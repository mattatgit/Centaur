"""Capture a disposable Xvfb window into PNG without installing a screen recorder."""
import ctypes as c
from pathlib import Path
import struct
import zlib


def save(path, window=None):
    class XImage(c.Structure):
        _fields_ = [(k, c.c_int) for k in ("width", "height", "offset", "format")] + [
            ("data", c.c_void_p), ("byte_order", c.c_int), ("bitmap_unit", c.c_int),
            ("bitmap_bit_order", c.c_int), ("bitmap_pad", c.c_int), ("depth", c.c_int),
            ("bytes_per_line", c.c_int), ("bits_per_pixel", c.c_int)]
    library = next(p for p in Path("/nix/store").glob("*-lib[Xx]11-*/lib/libX11.so.6") if p.is_file())
    x = c.CDLL(str(library))
    for name, kind, args in [
        ("XOpenDisplay", c.c_void_p, [c.c_char_p]),
        ("XDefaultRootWindow", c.c_ulong, [c.c_void_p]),
        ("XGetGeometry", c.c_int, [c.c_void_p,c.c_ulong,c.POINTER(c.c_ulong),c.POINTER(c.c_int),c.POINTER(c.c_int)] + [c.POINTER(c.c_uint)]*4),
        ("XGetImage", c.POINTER(XImage), [c.c_void_p,c.c_ulong,c.c_int,c.c_int,c.c_uint,c.c_uint,c.c_ulong,c.c_int]),
        ("XDestroyImage", c.c_int, [c.POINTER(XImage)]),
        ("XCloseDisplay", c.c_int, [c.c_void_p])]:
        fn = getattr(x, name)
        fn.argtypes, fn.restype = args, kind
    display = x.XOpenDisplay(None)
    if not display:
        raise RuntimeError("Test display is unavailable")
    try:
        wid = int(window) if window else x.XDefaultRootWindow(display)
        root = c.c_ulong()
        left, top = c.c_int(), c.c_int()
        w, h, border, depth = [c.c_uint() for _ in range(4)]
        x.XGetGeometry(display, wid, c.byref(root), c.byref(left), c.byref(top), c.byref(w), c.byref(h), c.byref(border), c.byref(depth))
        image = x.XGetImage(display, wid, 0, 0, w, h, c.c_ulong(-1), 2)
        try:
            frame = image.contents
            assert frame.bits_per_pixel == 32 and frame.byte_order == 0
            raw = c.string_at(frame.data, frame.bytes_per_line * h.value)
            scanlines = bytearray()
            for i in range(h.value):
                start = i * frame.bytes_per_line
                row = raw[start:start + w.value * 4]
                pixels = bytearray(w.value * 3)
                pixels[::3], pixels[1::3], pixels[2::3] = row[2::4], row[1::4], row[::4]
                scanlines.extend(b"\0" + pixels)
        finally:
            x.XDestroyImage(image)
    finally:
        x.XCloseDisplay(display)

    def chunk(name, data):
        return struct.pack(">I",len(data)) + name + data + struct.pack(">I",zlib.crc32(name+data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR",struct.pack(">2I5B",w.value,h.value,8,2,0,0,0))
                     + chunk(b"IDAT",zlib.compress(scanlines)) + chunk(b"IEND",b""))
