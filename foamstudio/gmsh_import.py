"""Import standalone Gmsh/CAD inputs into OpenFOAM polyMesh."""

import base64
import math
import os
import re
import shutil
import unicodedata
from collections import defaultdict
from pathlib import Path

from .backend import Cancelled
from .geometry import PATCH_TYPES, foam_vector
from .gmsh_mesh import execute_gmsh
from .project import Box, Project, Resolution, write_json
from .periodic import coupling_entry, order_faces
from .section_mesh import connectivity, signed_area, split_cell, write_planar


GEOMETRIES = {".stl", ".geo", ".geo_unrolled", ".step", ".stp", ".brep", ".iges", ".igs"}
CELL_FACES = {
    4: ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)),
    5: ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)),
    6: ((0, 2, 1), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)),
    7: ((0, 3, 2, 1), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)),
}
NODE_COUNTS = {1: 2, 2: 3, 3: 4, 4: 4, 5: 8, 6: 6, 7: 5, 15: 1}
ROLE_NAMES = {
    "inlet": "inlet", "entrada": "inlet", "outlet": "outlet", "saida": "outlet", "slip": "slip",
    "symmetry": "slip", "symmetryplane": "slip",
}


def is_msh22(data):
    return bool(re.match(rb"\$MeshFormat\r?\n2\.2\s+0\s+8\b", data))


def create_msh(asset, case, emit, cancel, executable=None, *, size=0, pairs=()):
    if cancel.is_set():
        raise Cancelled("Importação cancelada.")
    kind = Path(asset["name"]).suffix.lower()
    data = base64.b64decode(asset["data"], validate=True)
    result = case / "geometry.msh"
    if kind == ".msh" and is_msh22(data):
        result.write_bytes(data)
        return result
    if kind not in GEOMETRIES | {".msh"}:
        raise ValueError("Selecione um arquivo GEO, STEP, BREP, IGES, STL ou MSH.")
    gmsh = executable or os.environ.get("FOAMSTUDIO_GMSH") or shutil.which("gmsh")
    if not gmsh:
        raise ValueError("Selecione o executável Gmsh para malhar CAD ou converter MSH 4/binário.")
    source = case / ("imported" + kind)
    source.write_bytes(data + b"\n" if kind in (".geo", ".geo_unrolled") else data)
    if kind == ".stl":
        from .exchange import closed_stl, read_stl, stl_volume_script, write_triangles
        if asset["dimension"] != 3:
            raise ValueError("STL representa uma superfície 3D. Selecione a dimensão 3D.")
        faces = closed_stl(read_stl(data))
        write_triangles(source, faces)
        coords = [p for face in faces for p in face]
        span = max(max(axis)-min(axis) for axis in zip(*coords))
        target_size = size / asset["scale"] if size else span / 18
        source = case / "stl-volume.geo"
        source.write_text(stl_volume_script("imported.stl", target_size), encoding="ascii")
    if pairs and kind != ".msh":
        entities = asset.get("patch_entities", {})
        command = "Include" if source.suffix == ".geo" else "Merge"
        rows = [f'{command} "{source.name}";']
        for a,b,shift in pairs:
            if not entities.get(a) or len(entities[a]) != len(entities.get(b, ())):
                raise ValueError("Reimporte o CAD para identificar as entidades dos grupos periódicos.")
            dimension = "Surface" if asset["dimension"] == 3 else "Curve"
            rows.append(f"Periodic {dimension} {{{', '.join(map(str, entities[b]))}}} = "
                        f"{{{', '.join(map(str, entities[a]))}}} Translate "
                        "{" + ", ".join(f"{v/asset['scale']:.17g}" for v in shift) + "};")
        source = case / "periodic-import.geo"
        source.write_text("\n".join(rows)+"\n", encoding="ascii")
    if kind == ".msh":
        operation = ["-save"]
    else:
        dimension = asset["dimension"]
        operation = [f"-{dimension}", "-order", "1"]
        if size:
            operation += ["-clmax", f"{size / asset['scale']:.14g}"]
    program = str(Path(gmsh).resolve()) if Path(gmsh).is_file() else gmsh
    command = [program, source.name, *operation, "-format", "msh2", "-o", result.name, "-nopopup"]
    execute_gmsh(command, case, result, emit, cancel)
    return result


def read_msh(path, scale):
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("A escala de importação em metros deve ser positiva.")
    with path.open("r", encoding="utf-8", errors="replace") as file:
        if file.readline().strip() != "$MeshFormat" or file.readline().split()[:2] != ["2.2", "0"]:
            raise ValueError("A conversão requer MSH 2.2 ASCII.")
        nodes, records, groups = {}, [], {}
        for line in file:
            section = line.strip()
            if section == "$Nodes":
                for _ in range(int(next(file))):
                    key, *coordinates = next(file).split()
                    point = tuple(float(x) * scale for x in coordinates)
                    if len(point) != 3 or not all(map(math.isfinite, point)):
                        raise ValueError("Coordenada inválida no arquivo MSH.")
                    nodes[int(key)] = point
            elif section == "$Elements":
                for _ in range(int(next(file))):
                    _, kind, ntags, *row = map(int, next(file).split())
                    if kind not in NODE_COUNTS:
                        raise ValueError(f"Elemento Gmsh tipo {kind} não suportado. Exporte a malha com ordem 1.")
                    keys = tuple(row[ntags:])
                    if len(keys) != NODE_COUNTS[kind] or len(set(keys)) != len(keys):
                        raise ValueError("Conectividade inválida no arquivo MSH.")
                    records.append((kind, row[0] if ntags else 0, row[1] if ntags > 1 else 0, keys))
            elif section == "$PhysicalNames":
                for _ in range(int(next(file))):
                    dimension, tag, name = next(file).strip().split(maxsplit=2)
                    groups[int(dimension), int(tag)] = name.strip('"')
    return nodes, records, groups


def boundary_names(msh, dimension):
    _, records, groups = msh
    names = {}
    for kind, physical, entity, _ in records:
        if kind not in ((2,3) if dimension == 3 else (1,)):
            continue
        group = (physical > 0, physical if physical > 0 else entity)
        if group not in names:
            original = (groups.get((dimension - 1, physical), f"physical_{physical}") if physical > 0
                        else f"{'surface' if volume else 'curve'}_{entity}")
            plain = unicodedata.normalize("NFKD", original).encode("ascii", "ignore").decode("ascii")
            name = re.sub(r"[^a-zA-Z0-9_]+", "_", plain).strip("_") or "boundary"
            if name[0].isdigit():
                name = "patch_" + name
            if name in names.values() or name in ("frontAndBack", "defaultFaces"):
                name = f"{name}_{group[1]}"
                while name in names.values():
                    name += "_"
            names[group] = name
    return names


def mesh_parts(msh, dimension):
    nodes, records, groups = msh
    volume = any(kind in CELL_FACES for kind, *_ in records)
    if volume != (dimension == 3):
        raise ValueError(f"O arquivo contém uma malha {'3D' if volume else '2D'}. Selecione a dimensão correspondente.")
    targets = CELL_FACES if volume else (2, 3)
    shapes = [(kind, keys) for kind, _, _, keys in records if kind in targets]
    if not shapes:
        raise ValueError("Nenhuma célula do domínio encontrada. Defina também um grupo físico de fluido se usar grupos.")
    if len({tuple(sorted(keys)) for _, keys in shapes}) != len(shapes):
        raise ValueError("Foram encontradas células duplicadas. Confira os grupos físicos de fluido sobrepostos.")
    labels = sorted({tag for _, keys in shapes for tag in keys})
    index = {tag: i for i, tag in enumerate(labels)}
    try:
        pts = [nodes[tag] for tag in labels]
    except KeyError as error:
        raise ValueError("O arquivo MSH contém uma referência a nó inexistente.") from error
    cells = [(kind, tuple(index[tag] for tag in keys)) for kind, keys in shapes]
    boundary = {}
    names = boundary_names(msh, dimension)
    for kind, physical, entity, keys in records:
        if kind not in ((2, 3) if volume else (1,)) or not all(tag in index for tag in keys):
            continue
        group = (physical > 0, physical if physical > 0 else entity)
        key = tuple(sorted(index[tag] for tag in keys))
        if key in boundary and boundary[key] != names[group]:
            raise ValueError("Uma entidade de contorno pertence a grupos físicos sobrepostos.")
        boundary[key] = names[group]
    return pts, cells, boundary


def bounds(points, dimension):
    lo, hi = zip(*[(min(axis), max(axis)) for axis in zip(*points)])
    size = tuple(b - a for a, b in zip(lo, hi))
    if dimension == 2 and size[2] > max(size[:2]) * 1e-8:
        raise ValueError("Para importar como 2D, a geometria precisa estar num plano paralelo a XY.")
    return Box(*size[:2], size[2] if dimension == 3 else min(size[:2]) * .05, planar=dimension == 2)


def load_project(source, name, dimension, scale, scratch, emit, cancel, executable):
    asset = {"name": source.name, "data": base64.b64encode(source.read_bytes()).decode("ascii"),
             "dimension": dimension, "scale": scale}
    path = create_msh(asset, scratch, emit, cancel, executable)
    msh = read_msh(path, scale)
    points, _, _ = mesh_parts(msh, dimension)
    names = boundary_names(msh, dimension)
    entities = defaultdict(set)
    for kind,physical,entity,_ in msh[1]:
        if kind in ((2,3) if dimension == 3 else (1,)):
            key = (physical > 0, physical if physical > 0 else entity)
            entities[names[key]].add(entity)
    asset["patch_entities"] = {name: sorted(values) for name,values in entities.items()}
    if source.suffix.lower() == ".msh" and not is_msh22(base64.b64decode(asset["data"])):
        asset["data"] = base64.b64encode(path.read_bytes()).decode("ascii")
    box = bounds(points, dimension)
    return Project(name, box, Resolution(method="external"), external=asset)


def patch_specs(names, project):
    overrides = project.external.get("roles", {})
    return [(name, overrides.get(name, ROLE_NAMES.get(name.casefold(), "wall")), None) for name in sorted(names)]


def write_2d(project, output, header, points, cells, boundary):
    xy = [p[:2] for p in points]
    faces = []
    for _, cell in cells:
        area = signed_area(tuple(xy[i] for i in cell))
        if not area:
            raise ValueError("A malha importada contém uma célula com área zero.")
        faces.extend(split_cell(cell if area > 0 else cell[::-1], xy))
    adjacent = connectivity(faces)
    names = {key: boundary.get(key, "defaultFaces") for key, owners in adjacent.items() if len(owners) == 1}
    specs = patch_specs(set(names.values()), project)
    if project.patch_pairs:
        grouped = defaultdict(list)
        for key,name in names.items():
            grouped[name].append((0,tuple(key)))
        order_faces(grouped,points,project.patch_pairs)
    write_planar(project, output, header, xy, faces, names, {name: role for name, role, _ in specs}, adjacent)
    return specs


def outward_face(face, points, cell_center):
    a, *rest = (points[i] for i in face)
    normal = [0., 0., 0.]
    for b, c in zip(rest, rest[1:]):
        u, v = (tuple(q[i] - a[i] for i in range(3)) for q in (b, c))
        for i, j, k in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
            normal[i] += u[j] * v[k] - u[k] * v[j]
    product = sum(normal[i] * (a[i] - cell_center[i]) for i in range(3))
    if not product:
        raise ValueError("A malha 3D contém uma face degenerada ou um volume nulo.")
    return face if product > 0 else face[::-1]


def write_3d(project, output, header, points, cells, boundary):
    sides = {}
    seen = set()
    interior = []
    for owner, (kind, cell) in enumerate(cells):
        center = tuple(sum(points[p][i] for p in cell) / len(cell) for i in range(3))
        for local in CELL_FACES[kind]:
            face = tuple(cell[i] for i in local)
            key = tuple(sorted(face))
            if key in seen:
                raise ValueError("Uma face da malha 3D pertence a mais de duas células.")
            if key in sides:
                prior, first = sides.pop(key)
                interior.append((prior, owner, first))
                seen.add(key)
            else:
                sides[key] = owner, outward_face(face, points, center)
    groups = defaultdict(list)
    for key, entry in sides.items():
        groups[boundary.get(key, "defaultFaces")].append(entry)
    specs = patch_specs(groups, project)
    order_faces(groups, points, project.patch_pairs)
    interior.sort()
    owners = [a for a, _, _ in interior]
    neighbours = [b for _, b, _ in interior]
    faces = [face for _, _, face in interior]
    patches = []
    for name, role, _ in specs:
        rows = groups[name]
        patches.append(f"{name} {{ type {PATCH_TYPES[role]};{coupling_entry(name, project.patch_pairs)} nFaces {len(rows)}; startFace {len(faces)}; }}")
        owners.extend(owner for owner, _ in rows)
        faces.extend(face for _, face in rows)
    output.mkdir(parents=True)
    data = [
        ("points", "vectorField", list(map(foam_vector, points))),
        ("faces", "faceList", [f"{len(face)}(" + " ".join(map(str, face)) + ")" for face in faces]),
        ("owner", "labelList", owners), ("neighbour", "labelList", neighbours),
        ("boundary", "polyBoundaryMesh", patches),
    ]
    for name, kind, rows in data:
        content = "\n".join(map(str, rows))
        (output / name).write_text(header(name, kind) + f"{len(rows)}\n(\n{content}\n)\n",
                                   encoding="ascii", newline="\n")
    return specs


def generate_import(project, case, output, header, emit, cancel, executable):
    asset = project.external
    emit(f"Importando {asset['name']} em {asset['dimension']}D.\n")
    path = create_msh(asset, case, emit, cancel, executable, size=project.mesh.gmsh_size, pairs=project.patch_pairs)
    parts = mesh_parts(read_msh(path, asset["scale"]), asset["dimension"])
    bounds(parts[0], asset["dimension"])
    if asset["dimension"]==2 and project.mesh.remesh_import:
        from .remesh_planar import remesh_import
        emit("Regerando a malha 2D pelos contornos importados; mantendo os grupos de fronteira.\n")
        parts=remesh_import(project,parts,case,emit,cancel,executable)
    writer = write_2d if asset["dimension"] == 2 else write_3d
    specs = writer(project, output, header, *parts)
    write_json(case / "volume_patches.json", specs)
