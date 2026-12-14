"""Optional native bitmap renderer for the portable Windows application."""

import ctypes as ct
from array import array
from pathlib import Path

from .native import renderer


def _load(path):
    try:
        draw = renderer().draw_planar
    except (OSError, AttributeError):
        return None
    uint = ct.c_uint32
    draw.argtypes = (
        ct.POINTER(ct.c_double), ct.POINTER(ct.c_double), ct.POINTER(uint), uint, uint,
        ct.c_char_p, ct.c_char_p, ct.POINTER(ct.c_char), ct.POINTER(uint),
        ct.c_int, ct.c_int, ct.c_double, ct.c_double, ct.c_double, ct.c_double,
    )
    draw.restype = ct.c_int
    return draw


_draw = _load(Path(__file__).with_name("_raster.dll"))


class PlanarRaster:
    @classmethod
    def build(cls, shapes):
        if _draw is not None:
            return cls(shapes)
        return None

    def __init__(self, shapes):
        xy, boxes, ends = array("d"), array("d"), array("I", [0])
        self.max_vertices = 0
        for shape in shapes:
            x, y = zip(*shape)
            boxes.extend((min(x), min(y), max(x), max(y)))
            xy.extend(value for point in shape for value in point)
            ends.append(ends[-1] + len(shape))
            self.max_vertices = max(self.max_vertices, len(shape))
        self.xy = (ct.c_double * len(xy)).from_buffer(xy)
        self.boxes = (ct.c_double * len(boxes)).from_buffer(boxes)
        self.ends = (ct.c_uint32 * len(ends)).from_buffer(ends)

    def render(self, width, height, sx, sy, origin, background, colors=None, stroke=None, pick=False):
        pixels = ct.create_string_buffer(background * (width * height))
        labels = (ct.c_uint32 * (width * height))() if pick else None
        if not _draw(self.xy, self.boxes, self.ends, len(self.ends) - 1, self.max_vertices, colors, stroke,
                     pixels, labels, width, height, sx, sy, *origin):
            raise MemoryError("Não foi possível desenhar a malha.")
        header = f"P6\n{width} {height}\n255\n".encode("ascii")
        return header + pixels.raw[:-1], labels
