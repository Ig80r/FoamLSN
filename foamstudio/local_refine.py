"""Select XY cells in a fixed-width band around planar obstacles."""

import math
from itertools import pairwise

from .surfaces import section


def point_box_distance(point, box):
    x, y = point
    a, b, c, d = box
    return math.hypot(max(a - x, x - c, 0), max(b - y, y - d, 0))


def segment_distance(a, b, box):
    start, end = 0.0, 1.0
    dx, dy = b[0] - a[0], b[1] - a[1]
    for origin, step, lo, hi in zip(a, (dx, dy), box[:2], box[2:]):
        if step:
            entry, exit = sorted(((lo - origin) / step, (hi - origin) / step))
            start, end = max(start, entry), min(end, exit)
        elif not lo <= origin <= hi:
            break
    else:
        if start <= end:
            return 0.0
    length = dx * dx + dy * dy
    x0, y0, x1, y1 = box
    distance = min(point_box_distance(a, box), point_box_distance(b, box))
    if length:
        for x, y in ((x0, y0), (x0, y1), (x1, y0), (x1, y1)):
            t = max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / length))
            distance = min(distance, math.hypot(x - a[0] - t * dx, y - a[1] - t * dy))
    return distance


def cells_near_walls(project, rectangles, cancel=None):
    band = project.mesh.refine_band
    walls = []
    for solid in project.meshing_solids:
        low, high = solid.bounds(project.geometry)
        polygon = section(solid, count=96) if solid.kind != "circle" else ()
        walls.append((solid, (*low[:2], *high[:2]), tuple(pairwise(polygon + polygon[:1]))))
    selected = []
    for index, (a, b, c, d) in enumerate(rectangles):
        if cancel and cancel.is_set():
            break
        box = (a, b, c, d)
        for solid, (x0, y0, x1, y1), edges in walls:
            if c < x0 - band or a > x1 + band or d < y0 - band or b > y1 + band:
                continue
            if solid.kind == "circle":
                near = point_box_distance((solid.x, solid.y), box)
                far = math.hypot(max(abs(a - solid.x), abs(c - solid.x)), max(abs(b - solid.y), abs(d - solid.y)))
                hit = near <= solid.a + band and far >= solid.a - band
            else:
                hit = any(segment_distance(p, q, box) <= band for p, q in edges)
            if hit:
                selected.append(index)
                break
    return selected
