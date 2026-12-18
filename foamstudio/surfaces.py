"""Closed triangulated surfaces for the geometry builder."""

import math
from functools import lru_cache
from itertools import pairwise


@lru_cache(maxsize=2048)
def section(solid, count=48):
    if solid.kind == "polygon":
        return tuple(solid.rotate_xy((solid.x + x * solid.a, solid.y + y * solid.b)) for x, y in solid.vertices)
    if solid.kind in ("triangle", "prism"):
        points = ((-solid.a / 2, -solid.b / 2), (solid.a / 2, -solid.b / 2), (0, solid.b / 2))
    elif solid.kind in ("rectangle", "box"):
        a, b = solid.a / 2, solid.b / 2
        points = ((-a, -b), (a, -b), (a, b), (-a, b))
    else:
        b = solid.b if solid.kind in ("ellipse", "ellipsoid") else solid.a
        points = ((solid.a * math.cos(theta), b * math.sin(theta))
                  for theta in (i * math.tau / count for i in range(count)))
    return tuple(solid.rotate_xy((solid.x + x, solid.y + y)) for x, y in points)


def triangles(solid, box, *, samples=48, padding=0.01, stacks=24):
    count = samples
    low, high = solid.bounds(box)
    x, y, z = solid.x, solid.y, solid.z
    lower, upper = low[2], high[2]
    if solid.kind in ("sphere", "ellipsoid"):
        a = solid.a
        b, c = (a, a) if solid.kind == "sphere" else (solid.b, solid.c)
        rings = []
        for step in range(1, stacks):
            phi = math.pi * (step / stacks - 0.5)
            cos_phi = math.cos(phi)
            rings.append(tuple(
                (*solid.rotate_xy((x + a * cos_phi * math.cos(theta), y + b * cos_phi * math.sin(theta))), z + c * math.sin(phi))
                for theta in (i * math.tau / count for i in range(count))
            ))
    else:
        if box.planar:
            margin = box.depth * padding
            lower, upper = -margin, box.depth + margin
        outline = section(solid, count)
        rings = [tuple((px, py, lower) for px, py in outline)]
        if solid.kind != "cone":
            rings.append(tuple((px, py, upper) for px, py in outline))
    width = len(rings[0])
    for i in range(width):
        j = (i + 1) % width
        yield (x, y, lower), rings[0][j], rings[0][i]
        yield (x, y, upper), rings[-1][i], rings[-1][j]
        for bottom, top in pairwise(rings):
            yield bottom[i], bottom[j], top[j]
            yield bottom[i], top[j], top[i]


def write_stl(path, solid, box, **surface_options):
    with path.open("w", encoding="ascii", newline="\n") as file:
        file.write(f"solid {path.stem}\n")
        for a, b, c in triangles(solid, box, **surface_options):
            u = tuple(y - x for x, y in zip(a, b))
            v = tuple(y - x for x, y in zip(a, c))
            normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            norm = math.hypot(*normal)
            if not norm:
                raise ValueError(f"Triângulo degenerado ao discretizar {solid.name}.")
            coords = " ".join(f"{value / norm:.12g}" for value in normal)
            file.write(f"  facet normal {coords}\n    outer loop\n")
            for point in (a, b, c):
                file.write("      vertex " + " ".join(f"{value:.15g}" for value in point) + "\n")
            file.write("    endloop\n  endfacet\n")
        file.write(f"endsolid {path.stem}\n")
