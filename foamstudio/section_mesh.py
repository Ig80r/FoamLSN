"""Extract a planar snappy boundary and extrude its cells by one layer."""

import math
import re
from collections import defaultdict
from functools import lru_cache
from itertools import pairwise

from .field_data import foam_list, read_topology
from .geometry import FACE_NAMES, PATCH_TYPES, foam_vector


def perimeter(vertices):
    return pairwise(vertices + vertices[:1])


def turn(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def signed_area(points):
    return math.fsum(turn(points[0], a, b) for a, b in pairwise(points[1:])) / 2


def face_planes_ok(points):
    """Check the vertical face planes using the OpenFOAM angular tolerance."""
    sides = [(a, b, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)) for a, b in perimeter(points)]
    for i, (a, b, mid) in enumerate(sides):
        length = math.dist(a, b)
        for j, (_, _, other) in enumerate(sides):
            if i != j and turn(a, b, other) <= 1e-6 * length * math.dist(mid, other):
                return False
    return True


def split_cell(labels, xy):
    points = tuple(xy[i] for i in labels)
    if face_planes_ok(points):
        return [labels]

    def valid_diagonal(poly, i, j):
        a, b = poly[i], poly[j]
        midpoint = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        x, y = midpoint
        inside = False
        for p, q in perimeter(poly):
            if (p[1] > y) != (q[1] > y) and x < p[0] + (q[0] - p[0]) * (y - p[1]) / (q[1] - p[1]):
                inside = not inside
            if p in (a, b) or q in (a, b):
                continue
            cross = tuple(turn(a, b, point) for point in (p, q))
            if cross[0] * cross[1] > 0 or turn(p, q, a) * turn(p, q, b) > 0:
                continue
            if all(max(min(a[k], b[k]), min(p[k], q[k])) <= min(max(a[k], b[k]), max(p[k], q[k]))
                   for k in range(2)):
                return False
        return inside

    @lru_cache(maxsize=None)
    def partitions(poly):
        area = signed_area(poly)
        if area <= 0:
            return None
        if face_planes_ok(poly):
            length = math.fsum(math.dist(a, b) for a, b in perimeter(poly))
            return (poly,), area / (length * length)
        best = None
        for i in range(len(poly) - 2):
            for j in range(i + 2, len(poly) - (i == 0)):
                if not valid_diagonal(poly, i, j):
                    continue
                left, right = partitions(poly[i:j + 1]), partitions(poly[j:] + poly[:i + 1])
                if left and right:
                    pieces = left[0] + right[0]
                    quality = min(left[1], right[1])
                    if best is None or (len(pieces), -quality) < (len(best[0]), -best[1]):
                        best = pieces, quality
        return best

    solution = partitions(points)
    if not solution:
        raise ValueError("Uma célula da seção snappy não pôde ser subdividida em polígonos convexos.")
    lookup = dict(zip(points, labels))
    return [tuple(lookup[p] for p in polygon) for polygon in solution[0]]


def connectivity(cells):
    adjacency = defaultdict(list)
    for index, polygon in enumerate(cells):
        for a, b in perimeter(polygon):
            adjacency[min(a, b), max(a, b)].append((index, a, b))
    return adjacency


def patches(path):
    _, body = foam_list(path)
    spans = {}
    for name, dictionary in re.findall(r"(\w+)\s*\{([^{}]*)\}", body):
        start = re.search(r"\bstartFace\s+(\d+)\s*;", dictionary)
        size = re.search(r"\bnFaces\s+(\d+)\s*;", dictionary)
        if start and size:
            a = int(start[1])
            spans[name] = range(a, a + int(size[1]))
    return spans


def section_boundary_types(project):
    types = dict(zip(FACE_NAMES, project.boundaries.active(True)))
    types.update((f"solid_{i}", "wall") for i in range(1, len(project.meshing_solids) + 1))
    return types


def extract(project, source):
    points, faces, _, _ = read_topology(source)
    bounds = patches(source / "boundary")
    plane = bounds.get("front")
    if not plane:
        raise ValueError("A lâmina do snappyHexMesh não contém a face frontal para a seção 2D.")
    if any(span.stop > len(faces) for span in bounds.values()):
        raise ValueError("As fronteiras do snappyHexMesh referenciam faces inexistentes.")
    labels = sorted({i for face in plane for i in faces[face]})
    tolerance = 1e-8 * max(project.geometry.length, project.geometry.height)
    if any(not 0 <= i < len(points) or len(points[i]) != 3 or not all(map(math.isfinite, points[i])) for i in labels):
        raise ValueError("A face frontal do snappyHexMesh contém vértices inválidos.")
    if any(abs(points[i][2]) > tolerance for i in labels):
        raise ValueError("A face frontal do snappyHexMesh perdeu a planicidade.")
    xy = [points[i][:2] for i in labels]
    remap = {index: label for label, index in enumerate(labels)}
    cells = []
    for face in plane:
        polygon = tuple(remap[i] for i in faces[face])
        if len(polygon) < 3 or len(set(polygon)) != len(polygon):
            raise ValueError("Face inválida na seção do snappyHexMesh.")
        area = signed_area(tuple(xy[i] for i in polygon))
        if not math.isfinite(area) or not area:
            raise ValueError("Face sem área na seção do snappyHexMesh.")
        if area < 0:
            polygon = polygon[::-1]
        cells.append(polygon)

    adjacency = connectivity(cells)
    boundary = {key for key, adjacent in adjacency.items() if len(adjacent) == 1}
    types = section_boundary_types(project)
    destinations = {}
    for name in types:
        for face in bounds.get(name, ()):
            for a, b in perimeter(tuple(faces[face])):
                if a not in remap or b not in remap:
                    continue
                edge = tuple(sorted((remap[a], remap[b])))
                if edge in boundary:
                    if destinations.setdefault(edge, name) != name:
                        raise ValueError("Uma aresta da seção pertence a duas fronteiras.")
    if destinations.keys() != boundary:
        raise ValueError("Há arestas sem condição de contorno na seção do snappyHexMesh.")
    return xy, cells, adjacency, destinations, types


def write_section(project, source, header):
    xy, cells, adjacency, destinations, types = extract(project, source)
    count = len(cells)
    repaired = 0
    pieces = []
    for polygon in cells:
        children = split_cell(polygon, xy)
        repaired += len(children) > 1
        pieces.extend(children)
    if repaired:
        cells = pieces
        adjacency = connectivity(cells)
    archive = source.parent.parent / "snappy3d-polyMesh"
    source.rename(archive)
    write_planar(project, source, header, xy, cells, destinations, types, adjacency)
    return len(cells), repaired, count


def write_planar(project, source, header, xy, cells, destinations, types, adjacency=None):
    if adjacency is None:
        adjacency = connectivity(cells)
    n = len(xy)
    records = []
    outside = {name: [] for name in types}
    for key, adjacent in adjacency.items():
        owner, a, b = adjacent[0]
        quad = a, b, b + n, a + n
        if len(adjacent) == 1:
            destination = destinations.get(key)
            if destination not in outside:
                raise ValueError("Uma aresta externa da malha 2D ficou sem condição de contorno.")
            outside[destination].append((owner, quad))
        elif len(adjacent) == 2 and adjacent[1][1:] == (b, a):
            records.append((owner, adjacent[1][0], quad))
        else:
            raise ValueError("A seção tem conectividade inválida entre as células.")
    records.sort()
    faces = [f for _, _, f in records]
    owners = [a for a, _, _ in records]
    neighbours = [b for _, b, _ in records]
    boundary = []
    partners = {key: other for a, b, _ in project.periodic_translations() for key, other in ((a, b), (b, a))}
    for name, role in types.items():
        side = outside[name]
        if not side:
            raise ValueError(f"A seção do snappyHexMesh não contém a fronteira {name}.")
        cyclic = ""
        if role == "cyclic":
            other = partners[name]
            if len(side) != len(outside[other]):
                raise ValueError("As fronteiras periódicas têm subdivisões diferentes.")
            first = side[0][1]
            axis = max(range(2), key=lambda k: abs(xy[first[0]][k] - xy[first[1]][k]))
            side.sort(key=lambda entry: sum(xy[k][axis] for k in entry[1][:2]))
            # Cyclic faces keep opposite outward normals, but OpenFOAM pairs
            # vertex zero on both faces before walking in opposite directions.
            for index, (owner, face) in enumerate(side):
                start = min(range(2), key=lambda k: xy[face[k]][axis])
                side[index] = owner, face[start:] + face[:start]
            cyclic = f" neighbourPatch {other};"
        boundary.append(f"{name} {{ type {PATCH_TYPES[role]};{cyclic} nFaces {len(side)}; startFace {len(faces)}; }}")
        owners.extend(a for a, _ in side)
        faces.extend(b for _, b in side)
    boundary.append(f"frontAndBack {{ type empty; nFaces {2 * len(cells)}; startFace {len(faces)}; }}")
    for i, polygon in enumerate(cells):
        faces.extend((polygon[::-1], tuple(p + n for p in polygon)))
        owners.extend((i, i))

    source.mkdir(parents=True)
    points = [foam_vector((x, y, z)) for z in (0, project.geometry.depth) for x, y in xy]
    face_rows = [f"{len(face)}(" + " ".join(map(str, face)) + ")" for face in faces]
    objects = (
        ("points", "vectorField", points), ("faces", "faceList", face_rows),
        ("owner", "labelList", owners), ("neighbour", "labelList", neighbours),
        ("boundary", "polyBoundaryMesh", boundary),
    )
    for name, field_class, values in objects:
        contents = "\n".join(map(str, values))
        (source / name).write_text(header(name, field_class) + f"{len(values)}\n(\n{contents}\n)\n",
                                  encoding="ascii", newline="\n")
