"""Boundary-fitted multiblock meshes around an isolated circle or ellipse."""

import math

from .geometry import FACE_NAMES, PATCH_TYPES, foam_vector


def sectors(project):
    box = project.geometry
    if not box.planar or len(project.solids) != 1 or project.solids[0].kind not in ("circle", "ellipse"):
        raise ValueError("O O-grid 2D requer um círculo ou uma elipse no interior do canal.")
    solid = project.solids[0]
    b = solid.a if solid.kind == "circle" else solid.b
    corners = ((0, 0), (box.length, 0), (box.length, box.height), (0, box.height))
    angles = [math.atan2((y - solid.y) / b, (x - solid.x) / solid.a) for x, y in corners]
    following = angles[1:] + [angles[0]]

    def section(t):
        return solid.x + solid.a * math.cos(t), solid.y + b * math.sin(t)

    sides = []
    for i, (a, end) in enumerate(zip(angles, following)):
        delta = (end - a) % math.tau
        sides.append((corners[i], corners[(i + 1) % 4], a, delta))
    return section, sides


def mesh_contents(project):
    section, sides = sectors(project)
    box, mesh = project.geometry, project.mesh
    radial = mesh.radial_cells
    ratio = 1 / mesh.radial_grading
    planar = [side[0] for side in sides] + [section(side[2]) for side in sides]
    vertices = [foam_vector((x, y, z)) for z in (0, box.depth) for x, y in planar]
    blocks, edges, outer, inner, empty = [], [], [], [], []
    for i, (_, _, angle, delta) in enumerate(sides):
        j = (i + 1) % 4
        a, b, c, d = i, j, j + 4, i + 4
        e, f, g, h = a + 8, b + 8, c + 8, d + 8
        n = mesh.nx if i % 2 == 0 else mesh.ny
        labels = " ".join(map(str, (a, b, c, d, e, f, g, h)))
        blocks.append(f"hex ({labels}) ({n} {radial} 1) simpleGrading (1 {ratio:.15g} 1)")
        outer.append(f"({a} {b} {f} {e})")
        inner.append(f"({d} {h} {g} {c})")
        empty.extend((f"({a} {d} {c} {b})", f"({e} {f} {g} {h})"))
        for start, end, z in ((d, c, 0), (h, g, box.depth)):
            if project.solids[0].kind == "circle":
                position = foam_vector((*section(angle + delta / 2), z))
                edges.append(f"arc {start} {end} {position}")
            else:
                positions = " ".join(foam_vector((*section(angle + delta * k / 32), z)) for k in range(1, 32))
                edges.append(f"spline {start} {end} ({positions})")

    patches = []
    for i, (face, role, side) in enumerate(zip(FACE_NAMES, project.boundaries.faces, (3, 1, 0, 2))):
        neighbour = f" neighbourPatch {FACE_NAMES[i ^ 1]};" if role == "cyclic" else ""
        patches.append(f"{face} {{ type {PATCH_TYPES[role]};{neighbour} faces ({outer[side]}); }}")
    patches.append("obstacles { type wall; faces (" + " ".join(inner) + "); }")
    patches.append("frontAndBack { type empty; faces (" + " ".join(empty) + "); }")
    return "scale 1;\n" + "\n".join(
        name + "\n(\n    " + "\n    ".join(items) + "\n);"
        for name, items in (("vertices", vertices), ("blocks", blocks), ("edges", edges), ("boundary", patches))
    ) + "\nmergePatchPairs ();\n"


def preview_lines(project):
    section, sides = sectors(project)
    for i, (a, b, angle, delta) in enumerate(sides):
        def position(u, inward):
            inner = section(angle + u * delta)
            return tuple((x + u * (y - x)) * (1 - inward) + p * inward for x, y, p in zip(a, b, inner))

        n = min(project.mesh.nx if i % 2 == 0 else project.mesh.ny, 80)
        radial = min(project.mesh.radial_cells, 80)
        growth = -math.log(project.mesh.radial_grading) / max(1, radial - 1)
        for step in range(radial + 1):
            r = math.expm1(growth * step) / math.expm1(growth * radial) if growth else step / radial
            yield tuple(position(k / 40, r) for k in range(41))
        for k in range(n + 1):
            yield position(k / n, 0), position(k / n, 1)
