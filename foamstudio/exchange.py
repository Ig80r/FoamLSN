"""Geometry exchange with Gmsh and Blender; STL always represents a surface."""

import math
import os
import re
import shutil
import struct
from collections import defaultdict, deque
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from .backend import Cancelled
from .cad3d import volume_script
from .geometry import Part, Solid
from .gmsh_mesh import execute_gmsh, run_gmsh, geometry_script
from .volume_view import VolumeMesh
from .periodic_geometry import crosses_periodic


def cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


def normal(face):
    a, b, c = face
    return cross(tuple(v-u for u, v in zip(a, b)), tuple(v-u for u, v in zip(a, c)))


def read_stl(data):
    """Read binary (including headers beginning with 'solid') or ASCII STL."""
    if len(data) >= 84 and 84 + 50 * struct.unpack_from("<I", data, 80)[0] == len(data):
        faces = [tuple(tuple(row[j:j+3]) for j in (3, 6, 9))
                 for row in struct.iter_unpack("<12fH", data[84:])]
    else:
        try:
            text = data.decode("ascii")
            vertices = [tuple(map(float, row.split())) for row in
                        re.findall(r"(?im)^\s*vertex\s+([^\r\n]+)", text)]
        except (UnicodeError, ValueError) as error:
            raise ValueError("STL inválido. Use STL ASCII ou binário.") from error
        if len(vertices) % 3 or len(vertices) != 3 * len(re.findall(r"(?im)^\s*facet\s+normal\b", text)):
            raise ValueError("STL incompleto: cada face deve conter três vértices.")
        faces = [tuple(vertices[i:i+3]) for i in range(0, len(vertices), 3)]
    if not faces or any(len(p) != 3 or not all(map(math.isfinite, p)) for face in faces for p in face):
        raise ValueError("O STL precisa conter triângulos com coordenadas finitas.")
    if any(not math.hypot(*normal(face)) for face in faces):
        raise ValueError("O STL contém triângulos degenerados. Limpe a geometria antes de importar.")
    return tuple(faces)


def closed_stl(faces):
    """Require one closed manifold shell and repair winding for volume meshing."""
    points = [p for face in faces for p in face]
    low = tuple(map(min, zip(*points)))
    high = tuple(map(max, zip(*points)))
    span = max(b-a for a, b in zip(low, high))
    if not span or any(a == b for a, b in zip(low, high)):
        raise ValueError("O STL deve delimitar um volume 3D fechado.")
    vertices, coords, edges, ids, unique = {}, [], defaultdict(list), [], set()
    for index, face in enumerate(faces):
        row = []
        for point in face:
            key = tuple(round((v-origin) / span * 1e9) for v, origin in zip(point, low))
            if key not in vertices:
                vertices[key] = len(coords)
                coords.append(point)
            row.append(vertices[key])
        if len(set(row)) != 3:
            raise ValueError("O STL contém vértices coincidentes numa mesma face.")
        if tuple(sorted(row)) in unique:
            raise ValueError("O STL contém faces duplicadas. Remova as duplicatas antes de importar.")
        unique.add(tuple(sorted(row)))
        ids.append(tuple(row))
        for a, b in zip(row, row[1:]+row[:1]):
            edges[tuple(sorted((a, b)))].append((index, a < b))
    if any(len(rows) != 2 for rows in edges.values()):
        raise ValueError("STL aberto ou não manifold: cada aresta deve pertencer a duas faces. "
                         "Feche os buracos no Blender antes de importar como volume fluido.")
    adjacent = defaultdict(list)
    for rows in edges.values():
        (a, da), (b, db) = rows
        adjacent[a].append((b, da == db))
        adjacent[b].append((a, da == db))
    flipped = {0: False}
    queue = deque([0])
    while queue:
        i = queue.popleft()
        for j, change in adjacent[i]:
            value = flipped[i] ^ change
            if j in flipped and flipped[j] != value:
                raise ValueError("A superfície STL não é orientável.")
            if j not in flipped:
                flipped[j] = value
                queue.append(j)
    if len(flipped) != len(ids):
        raise ValueError("Importe um único invólucro STL conectado por vez. "
                         "Para múltiplos volumes ou cavidades, use STEP ou GEO no Gmsh.")
    oriented = [tuple(coords[j] for j in (row[::-1] if flipped[i] else row)) for i, row in enumerate(ids)]
    volume = math.fsum(sum((a[k]-low[k])*v for k, v in enumerate(
        cross(tuple(b[k]-low[k] for k in range(3)), tuple(c[k]-low[k] for k in range(3)))))
        for a, b, c in oriented) / 6
    if abs(volume) <= span**3 * 1e-14:
        raise ValueError("O STL não delimita um volume utilizável.")
    return tuple(face[::-1] for face in oriented) if volume < 0 else tuple(oriented)


def write_triangles(path, faces, cancel=None):
    """Write outward-oriented facets and real normals, in metres for exports."""
    with Path(path).open("w", encoding="ascii", newline="\n") as stream:
        stream.write("solid FoamLSN\n")
        count = 0
        for count, face in enumerate(faces, 1):
            if cancel is not None and count % 1024 == 0 and cancel.is_set():
                raise Cancelled("Exportação cancelada.")
            n = normal(face)
            length = math.hypot(*n)
            if not length or not all(math.isfinite(v) for p in face for v in p):
                raise ValueError("A superfície contém um triângulo inválido.")
            stream.write("  facet normal " + " ".join(f"{v/length:.15g}" for v in n) + "\n    outer loop\n")
            for point in face:
                stream.write("      vertex " + " ".join(f"{v:.17g}" for v in point) + "\n")
            stream.write("    endloop\n  endfacet\n")
        if not count:
            raise ValueError("Nenhuma superfície disponível para exportar.")
        stream.write("endsolid FoamLSN\n")
    return count


def stl_volume_script(name, size):
    # Same classification/parametrization workflow as Gmsh tutorial t13.
    return (f'Merge "{name}";\n'
            'ClassifySurfaces{40 * Pi/180, 1, 1, Pi};\nCreateGeometry;\n'
            'Surface Loop(1) = Surface{:};\nVolume(1) = {1};\n'
            'Physical Volume("fluid") = {1};\n'
            'surfaces[] = Surface{:};\nFor i In {0:#surfaces[]-1}\n'
            '  Physical Surface(Sprintf("stl_%g", surfaces[i])) = {surfaces[i]};\nEndFor\n'
            f'Mesh.MeshSizeMax = {size:.17g};\nMesh.MeshSizeMin = {size/4:.17g};\n'
            'Mesh.SubdivisionAlgorithm = 0;\nMesh.RecombineAll = 0;\n'
            'Mesh.ElementOrder = 1;\nMesh.MshFileVersion = 2.2;\nMesh.Binary = 0;\n')


def project_geo(project, *, extrude=False):
    if project.external:
        raise ValueError("Para uma geometria importada, exporte a superfície da malha gerada em STL.")
    if project.geometry.planar:
        script = geometry_script(project)
        if extrude:
            surfaces=':' if crosses_periodic(project) else '1'
            script += (f'ext[] = Extrude {{0, 0, {project.geometry.depth:.17g}}} {{ Surface{{{surfaces}}}; }};\n'
                       'Mesh.SaveAll = 1;\n')
        return script
    if project.mesh.method == "gmsh3d":
        return volume_script(project)
    box = project.geometry
    domain = Solid("box", "Domain", box.length/2, box.height/2, box.depth/2,
                   box.length, box.height, box.depth)
    parts = project.parts if any(p.role == "fluid" for p in project.parts) else (
        Part(domain), *(Part(s, "obstacle") for s in project.meshing_solids))
    return volume_script(replace(project, parts=parts))


def export_geometry(project, destination, executable, emit, cancel):
    destination = Path(destination)
    kind = destination.suffix.lower()
    if kind not in (".geo", ".msh", ".stl"):
        raise ValueError("Escolha GEO, MSH ou STL.")
    if cancel.is_set():
        raise Cancelled("Exportação cancelada.")
    script = project_geo(project, extrude=kind == ".stl")
    with TemporaryDirectory(dir=destination.parent, prefix=".foamlsn-exchange-") as folder:
        scratch = Path(folder)
        if kind == ".geo":
            result = scratch / "geometry.geo"
            result.write_text(script, encoding="ascii")
        elif kind == ".msh":
            result = run_gmsh(script, 2 if project.geometry.planar else 3, scratch, emit, cancel, executable)
        else:
            binary = executable or os.environ.get("FOAMSTUDIO_GMSH") or shutil.which("gmsh")
            if not binary:
                raise ValueError("Selecione o executável Gmsh para exportar a geometria booleana em STL.")
            source, result = scratch / "geometry.geo", scratch / "surface.stl"
            source.write_text(script + "Mesh.SaveAll = 1;\n", encoding="ascii")
            program = str(Path(binary).resolve()) if Path(binary).is_file() else binary
            execute_gmsh([program, source.name, "-2", "-format", "stl", "-o", result.name, "-nopopup"],
                         scratch, result, emit, cancel)
            # Gmsh writes inconsistent winding on some extrusions; orient the exported shell when possible.
            faces = read_stl(result.read_bytes())
            try:
                faces = closed_stl(faces)
            except ValueError as error:
                # Native assemblies may contain legitimate disconnected inner shells (obstacle cavities).
                if "invólucro" not in str(error):
                    raise
            write_triangles(result, faces, cancel)
        if cancel.is_set():
            raise Cancelled("Exportação cancelada.")
        os.replace(result, destination)
    emit(f"Geometria exportada em {destination}\n")


def mesh_triangles(source, *, only=None):
    mesh = source if isinstance(source, VolumeMesh) else VolumeMesh(source)
    # Preserve each OpenFOAM boundary face's outward winding after ear-clipping.
    for name, span in mesh.patches.items():
        if only is not None and name not in only:
            continue
        for index in span:
            face = mesh.faces[index]
            polygon = [mesh.points[i] for i in face]
            reference = tuple(math.fsum((p[(k+1)%3]-q[(k+1)%3])*(p[(k+2)%3]+q[(k+2)%3])
                                       for p, q in zip(polygon, polygon[1:]+polygon[:1])) for k in range(3))
            for row in mesh._face_triangles(face):
                triangle = tuple(mesh.points[i] for i in row)
                yield triangle if sum(a*b for a, b in zip(normal(triangle), reference)) > 0 else triangle[::-1]


def export_mesh_stl(source, destination, cancel):
    destination = Path(destination)
    if cancel.is_set():
        raise Cancelled("Exportação cancelada.")
    with TemporaryDirectory(dir=destination.parent, prefix=".foamlsn-surface-") as folder:
        result = Path(folder) / "surface.stl"
        count = write_triangles(result, mesh_triangles(source), cancel)
        if cancel.is_set():
            raise Cancelled("Exportação cancelada.")
        os.replace(result, destination)
    return count
