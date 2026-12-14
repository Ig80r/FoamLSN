"""OpenCASCADE volume assembly and tetrahedral OpenFOAM conversion."""

import math
from collections import defaultdict
from dataclasses import replace
from itertools import combinations

from .geometry import PATCH_TYPES, VOLUME_KINDS, foam_vector
from .gmsh_mesh import run_gmsh
from .project import write_json
from .surfaces import section
from .periodic import coupling_entry, order_faces


def active_parts(parts):
    return tuple(part for part in parts if part.shape.kind in VOLUME_KINDS and part.role != "guide")


def build_volumes(project, parts):
    fluids = [p.shape for p in active_parts(parts) if p.role == "fluid"]
    if project.geometry.planar or not fluids:
        raise ValueError("Adicione pelo menos um volume de fluido à montagem 3D.")
    bounds = [shape.bounds(project.geometry) for shape in fluids]
    low = tuple(min(pair[0][k] for pair in bounds) for k in range(3))
    high = tuple(max(pair[1][k] for pair in bounds) for k in range(3))
    frame = replace(project.geometry, length=high[0]-low[0], height=high[1]-low[1], depth=high[2]-low[2])
    previous = active_parts(project.parts) if project.mesh.method == "gmsh3d" else ()
    roles = project.volume_roles if previous == active_parts(parts) else ()
    return replace(project, geometry=frame, parts=parts, solids=(), profile=None, volume_roles=roles,
                   patch_pairs=project.patch_pairs if previous == active_parts(parts) else (),
                   mesh=replace(project.mesh, method="gmsh3d"), flow=replace(project.flow, adaptive=False))


def _values(*values):
    return ", ".join(format(value, ".17g") for value in values)


def _shape_script(shape, tag):
    x, y, z, a, b, c = shape.x, shape.y, shape.z, shape.a, shape.b, shape.c
    if shape.kind == "prism":
        points = section(shape)
        rows = [f"pt{i} = newp; Point(pt{i}) = {{{_values(u, v, z - c / 2)}}};"
                for i, (u, v) in enumerate(points)]
        rows += [f"ln{i} = newl; Line(ln{i}) = {{pt{i}, pt{(i + 1) % 3}}};" for i in range(3)]
        rows += ["ring = newll; Curve Loop(ring) = {ln0, ln1, ln2};",
                 "base = news; Plane Surface(base) = {ring};",
                 f"ext[] = Extrude {{0, 0, {c:.17g}}} {{ Surface{{base}}; }};", f"{tag} = ext[1];"]
        return rows
    name, data = {
        "box": ("Box", (x-a/2, y-b/2, z-c/2, a, b, c)),
        "sphere": ("Sphere", (x, y, z, a)),
        "ellipsoid": ("Sphere", (x, y, z, 1)),
        "cylinder": ("Cylinder", (x, y, z-c/2, 0, 0, c, a)),
        "cone": ("Cone", (x, y, z-c/2, 0, 0, c, a, 0)),
    }[shape.kind]
    rows = [f"{tag} = newv; {name}({tag}) = {{{_values(*data)}}};"]
    if shape.kind == "ellipsoid":
        rows.append(f"Dilate {{{{{_values(x, y, z)}}}, {{{_values(a, b, c)}}}}} {{ Volume{{{tag}}}; }}")
    if shape.angle:
        rows.append(f"Rotate {{{{0, 0, 1}}, {{{_values(x, y, z)}}}, {math.radians(shape.angle):.17g}}} {{ Volume{{{tag}}}; }}")
    return rows


def volume_script(project):
    parts = active_parts(project.parts)
    fluid, obstacles = [], []
    rows = ['SetFactory("OpenCASCADE");']
    for i, part in enumerate(parts):
        tag = f"v{i + 1}"
        rows.extend(_shape_script(part.shape, tag))
        (fluid if part.role == "fluid" else obstacles).append(tag)
    if not fluid:
        raise ValueError("Construa o domínio a partir de pelo menos um volume de fluido.")
    if len(fluid) > 1:
        rows.append(f"joined[] = BooleanUnion {{ Volume{{{fluid[0]}}}; Delete; }}"
                    f"{{ Volume{{{', '.join(fluid[1:])}}}; Delete; }};")
    else:
        rows.append(f"joined[] = {{{fluid[0]}}};")
    if obstacles:
        rows.append(f"fluid[] = BooleanDifference {{ Volume{{joined[]}}; Delete; }}"
                    f"{{ Volume{{{', '.join(obstacles)}}}; Delete; }};")
    else:
        rows.append("fluid[] = joined[];")
    frame = project.geometry
    bulk = project.mesh.gmsh_size or max(frame.length, frame.height, frame.depth) / 24
    wall = project.mesh.gmsh_wall_size or bulk / 4
    if wall > bulk:
        raise ValueError("O tamanho mínimo de malha deve ser menor ou igual ao tamanho máximo.")
    rows += [
        "If (#fluid[] != 1)", '  Error("A montagem deve produzir exatamente um volume de fluido conectado.");', "EndIf",
        'Physical Volume("fluid") = {fluid[]};', "outer[] = Boundary{ Volume{fluid[]}; };",
        "For i In {0:#outer[]-1}",
        "  face = Abs(outer[i]);",
        '  Physical Surface(Sprintf("cad_%g", face)) = {face};', "EndFor",
        "Mesh.SubdivisionAlgorithm = 0;", "Mesh.RecombineAll = 0;",
        "Mesh.ElementOrder = 1;", "Mesh.MshFileVersion = 2.2;", "Mesh.Binary = 0;", "Mesh.Algorithm3D = 1;",
        "Mesh.Optimize = 1;", "Mesh.OptimizeNetgen = 1;", "Mesh.OptimizeThreshold = 0.5;",
        f"Mesh.MeshSizeMax = {bulk:.17g};", f"Mesh.MeshSizeMin = {wall:.17g};",
        "Mesh.MeshSizeFromCurvature = 24;",
    ]
    for a,b,shift in project.patch_pairs:
        rows.append(f"Periodic Surface {{{int(b.removeprefix('cad_'))}}} = {{{int(a.removeprefix('cad_'))}}} Translate {{{_values(*shift)}}};")
    if project.mesh.gmsh_wall_size:
        rows += ["walls[] = {};", "For i In {0:#outer[]-1}", "  walls[] += {Abs(outer[i])};", "EndFor",
                 "Field[1] = Distance;", "Field[1].SurfacesList = {walls[]};", "Field[1].Sampling = 70;",
                 "Field[2] = Threshold;", "Field[2].InField = 1;", f"Field[2].SizeMin = {wall:.17g};",
                 f"Field[2].SizeMax = {bulk:.17g};", f"Field[2].DistMin = {wall:.17g};",
                 f"Field[2].DistMax = {max(2 * wall, bulk):.17g};", "Background Field = 2;"]
    return "\n".join(rows) + "\n"


def _read_tetrahedra(path):
    lines = path.read_text(encoding="ascii").splitlines()

    def block(name):
        start = lines.index("$" + name)
        return lines[start + 2:lines.index("$End" + name, start + 2)]

    patches = {int(tag): name.strip('"') for dim, tag, name in (line.split() for line in block("PhysicalNames")) if dim == "2"}
    points, labels = [], {}
    for line in block("Nodes"):
        label, *coordinates = line.split()
        labels[int(label)] = len(points)
        points.append(tuple(map(float, coordinates)))
    faces, cells = {}, []
    for line in block("Elements"):
        _, kind, tags, *data = map(int, line.split())
        if kind not in (2, 4):
            continue
        nodes = tuple(labels[label] for label in data[tags:])
        if kind == 2:
            faces[tuple(sorted(nodes))] = patches[data[0]]
        else:
            cells.append(nodes)
    if not cells or not faces:
        raise ValueError("O CAD 3D não produziu tetraedros e faces de fronteira.")
    return points, faces, cells


def tetra_faces(a, b, c, d, points):
    p, q, r, s = (points[i] for i in (a, b, c, d))
    u, v, w = (tuple(t - x for x, t in zip(p, point)) for point in (q, r, s))
    det = sum(u[i] * (v[(i + 1) % 3] * w[(i + 2) % 3] - v[(i + 2) % 3] * w[(i + 1) % 3])
              for i in range(3))
    if not math.isfinite(det) or not det:
        raise ValueError("A malha contém um tetraedro degenerado.")
    if det < 0:
        b, c = c, b
    return (a, c, b), (a, b, d), (b, c, d), (c, a, d)


def _cross(a, b):
    return tuple(a[(i + 1) % 3] * b[(i + 2) % 3] - a[(i + 2) % 3] * b[(i + 1) % 3] for i in range(3))


def _area_vector(points, face):
    a, b, c = (points[j] for j in face)
    return _cross(*(tuple(x - y for x, y in zip(p, a)) for p in (b, c)))


def stabilise_tetrahedra(points, boundary, cells):
    """Split only cells whose internal face normals fail the determinant check."""
    stabilized, splits = [], 0
    for cell in cells:
        faces = tetra_faces(*cell, points)
        normals = [_area_vector(points, face) for face in faces]
        internal = [v for face, v in zip(faces, normals) if tuple(sorted(face)) not in boundary]
        if len(internal) >= 3:
            average = sum(math.hypot(*v) for v in internal) / len(internal)
            scaled = [tuple(x / average for x in v) for v in internal]
            # Cauchy–Binet determinant of the sum of normalized area tensor products.
            determinant = sum(sum(x * y for x, y in zip(a, _cross(b, c))) ** 2
                              for a, b, c in combinations(scaled, 3)) / 8
            if determinant >= .001:
                stabilized.append(cell)
                continue
        weights = {next(i for i in cell if i not in face): math.hypot(*vector)
                   for face, vector in zip(faces, normals)}
        index = len(points)
        total = sum(weights.values())
        points.append(tuple(sum(points[i][k] * weight for i, weight in weights.items()) / total for k in range(3)))
        stabilized.extend((*face, index) for face in faces)
        splits += 1
    return stabilized, splits


def write_tetra_mesh(path, project, output, header, *, emit=None):
    points, boundary_tags, cells = _read_tetrahedra(path)
    cells, splits = stabilise_tetrahedra(points, boundary_tags, cells)
    if splits and emit is not None:
        emit(f"Conversão 3D: {splits} tetraedros com determinante baixo subdivididos; fronteiras preservadas.\n")
    open_faces, interior = {}, []
    for owner, tetra in enumerate(cells):
        for face in tetra_faces(*tetra, points):
            key = tuple(sorted(face))
            if key in open_faces:
                other, outward = open_faces.pop(key)
                interior.append((other, owner, outward))
            else:
                open_faces[key] = owner, face
    if open_faces.keys() != boundary_tags.keys():
        raise ValueError("O contorno CAD não corresponde às faces externas dos tetraedros.")
    parents = list(range(len(cells)))

    def root(cell):
        while parents[cell] != cell:
            parents[cell] = parents[parents[cell]]
            cell = parents[cell]
        return cell

    components = len(cells)
    for owner, neighbour, _ in interior:
        a, b = root(owner), root(neighbour)
        if a != b:
            parents[b] = a
            components -= 1
    if components != 1:
        raise ValueError("A malha CAD tem regiões de fluido desconectadas.")
    groups = defaultdict(list)
    for key, row in open_faces.items():
        groups[boundary_tags[key]].append(row)
    low, high = min(p[0] for p in points), max(p[0] for p in points)
    tolerance = (high-low) * 1e-8
    override = dict(project.volume_roles)
    specs = []
    for name in sorted(groups):
        xs = [points[p][0] for _, face in groups[name] for p in face]
        if max(xs) <= low + tolerance:
            role, normal = "inlet", (1, 0, 0)
        elif min(xs) >= high - tolerance:
            role, normal = "outlet", (-1, 0, 0)
        else:
            role, normal = "wall", None
        specs.append((name, override.get(int(name.removeprefix("cad_")), role), normal))
    order_faces(groups, points, project.patch_pairs)
    interior.sort()
    owners = [a for a, _, _ in interior]
    neighbours = [b for _, b, _ in interior]
    faces = [f for _, _, f in interior]
    boundary = []
    for name, role, _ in specs:
        rows = groups[name]
        boundary.append(f"{name} {{ type {PATCH_TYPES[role]};{coupling_entry(name, project.patch_pairs)} nFaces {len(rows)}; startFace {len(faces)}; }}")
        owners.extend(owner for owner, _ in rows)
        faces.extend(face for _, face in rows)
    output.mkdir(parents=True)
    files = (("points", "vectorField", map(foam_vector, points)),
             ("faces", "faceList", ("3(" + " ".join(map(str, face)) + ")" for face in faces)),
             ("owner", "labelList", owners), ("neighbour", "labelList", neighbours),
             ("boundary", "polyBoundaryMesh", boundary))
    for name, category, values in files:
        rows = list(map(str, values))
        (output / name).write_text(header(name, category) + f"{len(rows)}\n(\n" + "\n".join(rows) + "\n)\n",
                                   encoding="ascii", newline="\n")
    return specs


def generate_volume(project, case, output, header, emit, cancel, executable=None):
    emit("Gerando volumes e malha tetraédrica no Gmsh.\n")
    mesh = run_gmsh(volume_script(project), 3, case, emit, cancel, executable)
    specs = write_tetra_mesh(mesh, project, output, header, emit=emit)
    write_json(case / "volume_patches.json", specs)
