"""Identify the obstacle boundary patches present in the generated mesh."""

import math

from .geometry import VOLUME_KINDS
from .surfaces import section


def obstacle_boundaries(mesh, project, names=None):
    if project.mesh.method == "gmsh3d":
        shapes = [p.shape for p in project.parts if p.role == "obstacle" and p.shape.kind in VOLUME_KINDS]
        tolerance = math.dist(mesh.low, mesh.high) * 1e-7
        probes = {}
        for patch, span in mesh.patches.items():
            step = max(1, len(span) // 16)
            probes[patch] = tuple(mesh.points[p] for i in span[::step] for p in mesh.faces[i])
        return [(shape.name, tuple(name for name, nodes in probes.items()
                                   if nodes and all(on_surface(shape, p, tolerance) for p in nodes)))
                for shape in shapes]
    if "obstacles" in mesh.patches:
        return [("Obstáculos agrupados", ("obstacles",))]
    if names is None:
        names = (solid.name for solid in project.solids)
    return [(solid, (name,) if name in mesh.patches else ())
            for index, solid in enumerate(names, 1)
            for name in (f"solid_{index}",)]


def on_surface(shape, point, tol):
    x, y, z = (a - b for a, b in zip(point, (shape.x, shape.y, shape.z)))
    a, b, c = shape.a, shape.b, shape.c
    if shape.kind == "sphere":
        return abs(math.hypot(x, y, z) - a) <= tol
    if shape.kind == "ellipsoid":
        return abs(math.hypot(x / a, y / b, z / c) - 1) <= tol / min(a, b, c)
    if abs(z) > c / 2 + tol:
        return False
    if shape.kind in ("cylinder", "cone"):
        r = math.hypot(x, y)
        top = a if shape.kind == "cylinder" else 0
        local = a + (top - a) * (z / c + .5)
        return (abs(r - local) <= tol or (abs(z + c / 2) <= tol and r <= a + tol)
                or (abs(z - c / 2) <= tol and r <= top + tol))
    polygon = section(shape)
    side = False
    for p, q in zip(polygon, polygon[1:] + polygon[:1]):
        dx, dy = q[0] - p[0], q[1] - p[1]
        signed = (dx * (point[1] - p[1]) - dy * (point[0] - p[0])) / math.hypot(dx, dy)
        if signed < -tol:
            return False
        if abs(signed) <= tol:
            side = True
    return side or abs(abs(z) - c / 2) <= tol


def outer_patches(mesh):
    """Patches wholly on one bounding-box plane; useful for an X-ray view."""
    tolerance = max(1e-12,math.dist(mesh.low,mesh.high)*1e-7)
    result=set()
    for name,span in mesh.patches.items():
        nodes={p for i in span for p in mesh.faces[i]}
        if nodes and any(all(abs(mesh.points[p][axis]-value)<=tolerance for p in nodes)
                         for axis in range(3) for value in (mesh.low[axis],mesh.high[axis])):
            result.add(name)
    return result
