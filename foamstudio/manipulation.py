"""Dimension handles shared by planar and volume geometry editors."""
import math
from dataclasses import replace


def axis_extent(shape, axis):
    if shape.kind in ("circle", "sphere", "cylinder", "cone") and axis < 2:
        return shape.a
    if shape.kind == "sphere":
        return shape.a
    value = (shape.a, shape.b, shape.c)[axis]
    return value if shape.kind in ("ellipse", "ellipsoid") and axis < (3 if shape.kind == "ellipsoid" else 2) else value/2


def axis_direction(shape, axis):
    angle = math.radians(shape.angle)
    return ((math.cos(angle), math.sin(angle), 0), (-math.sin(angle), math.cos(angle), 0), (0, 0, 1))[axis]


def resize_axis(shape, axis, delta):
    """Move a positive-side handle; the centre and other dimensions remain fixed."""
    minimum = max(shape.a, shape.b, shape.c) * 1e-5
    extent = max(minimum, axis_extent(shape, axis) + delta)
    if shape.kind == "circle":
        return replace(shape, kind="ellipse", a=extent if axis == 0 else shape.a,
                       b=extent if axis == 1 else shape.a)
    if shape.kind == "sphere":
        values = [shape.a]*3
        values[axis] = extent
        return replace(shape, kind="ellipsoid", a=values[0], b=values[1], c=values[2])
    if shape.kind in ("cylinder", "cone") and axis < 2:
        return replace(shape, a=extent)
    radial = shape.kind == "ellipsoid" or shape.kind == "ellipse" and axis < 2
    return replace(shape, **{"abc"[axis]: extent if radial else extent*2})
