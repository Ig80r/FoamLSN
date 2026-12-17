"""Map native OpenFOAM cell labels to the generated rectangular grid."""

import math
import re
from bisect import bisect_right
from dataclasses import dataclass
from itertools import chain
from pathlib import Path

from .quality import NUMBER
from .solution_results import internal_values


def foam_list(path: Path):
    text = path.read_text(encoding="ascii")
    first = re.search(r"^\s*(\d+)\s*\(", text, re.M)
    if not first:
        raise ValueError(f"Lista ASCII não encontrada em {path.name}.")
    return int(first[1]), text[first.end():text.rfind(")")]


def read_items(path, parse):
    size, body = foam_list(path)
    items = parse(body)
    if len(items) != size:
        raise ValueError(f"Contagem inválida em {path.name}.")
    return items


def read_topology(mesh):
    points = read_items(mesh / "points", lambda body: [
        tuple(float(value) for value in row.split()) for row in re.findall(r"\(([^()]*)\)", body)
    ])
    faces = read_items(mesh / "faces", lambda body: [
        tuple(int(value) for value in row.split()) for row in re.findall(r"\d+\s*\(([^()]*)\)", body)
    ])
    owners = read_items(mesh / "owner", lambda body: [int(value) for value in body.split()])
    neighbours = read_items(mesh / "neighbour", lambda body: [int(value) for value in body.split()])
    return points, faces, owners, neighbours


@dataclass(frozen=True)
class FittedMesh:
    low: tuple
    high: tuple
    polygons: tuple

    @property
    def count(self):
        return len(self.polygons)

    @classmethod
    def load(cls, path):
        points, faces, owners, neighbours = read_topology(path)
        if not points or len(faces) != len(owners) or len(neighbours) > len(faces):
            raise ValueError("Topologia incompleta na malha 2D.")
        if any(len(point) != 3 or not all(map(math.isfinite, point)) for point in points):
            raise ValueError("Malha 2D com coordenadas inválidas.")
        low = tuple(map(min, zip(*points)))
        high = tuple(map(max, zip(*points)))
        tolerance = (high[2] - low[2]) * 1e-8
        if (any(a >= b for a, b in zip(low, high))
            or any(min(abs(z - low[2]), abs(z - high[2])) > tolerance for _, _, z in points)):
            raise ValueError("A malha 2D deve ter uma camada em Z.")
        count = max(chain(owners, neighbours), default=-1) + 1
        polygons = [None] * count
        for vertices, cell in zip(faces[len(neighbours):], owners[len(neighbours):]):
            if not 0 <= cell < count or len(vertices) < 3 or any(not 0 <= label < len(points) for label in vertices):
                raise ValueError("Face inválida na malha 2D.")
            points_on_face = [points[label] for label in vertices]
            if all(abs(z - low[2]) <= tolerance for _, _, z in points_on_face):
                if polygons[cell] is not None:
                    raise ValueError("A célula tem mais de uma face frontal.")
                polygons[cell] = tuple((x, y) for x, y, _ in points_on_face)
        if not count or any(polygon is None for polygon in polygons):
            raise ValueError("Faces frontais ausentes na malha 2D.")
        return cls(low, high, tuple(polygons))


@dataclass(frozen=True)
class PlanarMesh:
    low: tuple
    high: tuple
    rectangles: tuple
    connections: tuple

    @property
    def count(self):
        return len(self.rectangles)

    @classmethod
    def load(cls, mesh):
        points, faces, owners, neighbours = read_topology(mesh)
        count = max(chain(owners, neighbours), default=-1) + 1
        if (not points or not count or len(owners) != len(faces) or len(neighbours) > len(faces)
            or any(len(p) != 3 or not all(math.isfinite(v) for v in p) for p in points)
            or any(cell < 0 for cell in chain(owners, neighbours))):
            raise ValueError("Topologia incompleta na malha adaptativa.")
        columns = tuple(zip(*points))
        low, high = tuple(map(min, columns)), tuple(map(max, columns))
        if any(a >= b for a, b in zip(low, high)) or any(z not in (low[2], high[2]) for z in columns[2]):
            raise ValueError("A malha adaptativa deve manter uma única camada em Z.")
        rectangles = [[math.inf, math.inf, -math.inf, -math.inf] for _ in range(count)]
        for index, vertices in enumerate(faces):
            if len(vertices) < 3 or any(not 0 <= vertex < len(points) for vertex in vertices):
                raise ValueError("Face inválida na malha adaptativa.")
            x, y = tuple(zip(*(points[vertex][:2] for vertex in vertices)))
            x0, y0, x1, y1 = min(x), min(y), max(x), max(y)
            cells = (owners[index], neighbours[index]) if index < len(neighbours) else (owners[index],)
            for cell in cells:
                a, b, c, d = rectangles[cell]
                rectangles[cell] = [min(a, x0), min(b, y0), max(c, x1), max(d, y1)]
        if any(a >= c or b >= d for a, b, c, d in rectangles):
            raise ValueError("Célula sem área na malha adaptativa.")
        return cls(low, high, tuple(map(tuple, rectangles)), tuple(zip(owners, neighbours)))


@dataclass(frozen=True)
class Grid:
    shape: tuple
    low: tuple
    high: tuple
    labels: tuple
    count: int
    edges: tuple = ()

    @classmethod
    def load(cls, case, project):
        mesh = case / "constant" / "polyMesh"
        shape = (project.mesh.nx, project.mesh.ny, 1 if project.geometry.planar else project.mesh.nz)
        capacity = math.prod(shape)
        points, faces, owners, neighbours = read_topology(mesh)
        count = max(chain(owners, neighbours), default=-1) + 1
        if (not points or any(len(point) != 3 for point in points)
            or len(owners) != len(faces) or len(neighbours) > len(faces)
            or not 0 < count <= capacity
            or (not project.solids and count != capacity)
            or any(not 0 <= label < count for label in chain(owners, neighbours))):
            raise ValueError("A topologia da malha não corresponde a uma caixa estruturada.")
        columns = tuple(zip(*points))
        low = tuple(min(axis) for axis in columns)
        high = tuple(max(axis) for axis in columns)
        if any(not math.isfinite(a) or not math.isfinite(b) or b <= a for a, b in zip(low, high)):
            raise ValueError("Extensão geométrica inválida na malha.")
        axes = []
        for values, a, b, size in zip(columns, low, high, shape):
            if project.mesh.method == "graded":
                tolerance = (b - a) * 1e-10
                edges = [a]
                for value in sorted(set(values)):
                    if value - edges[-1] > tolerance:
                        edges.append(value)
                if len(edges) != size + 1:
                    raise ValueError("As posições da malha graduada não correspondem à resolução.")
            else:
                edges = [a + (b - a) * i / size for i in range(size + 1)]
            axes.append(tuple(edges))
        sums = [[0.0, 0.0, 0.0] for _ in range(count)]
        totals = [0] * count
        for index, vertices in enumerate(faces):
            if len(vertices) != 4 or any(not 0 <= label < len(points) for label in vertices):
                raise ValueError("A malha contém faces incompatíveis com uma caixa estruturada.")
            centre = tuple(sum(axis) / 4 for axis in zip(*(points[label] for label in vertices)))
            cells = (owners[index], neighbours[index]) if index < len(neighbours) else (owners[index],)
            for cell in cells:
                totals[cell] += 1
                for axis, coordinate in enumerate(centre):
                    sums[cell][axis] += coordinate
        nx, ny, _ = shape
        labels = [-1] * capacity
        for cell, coordinates in enumerate(sums):
            if totals[cell] != 6:
                raise ValueError("A malha contém células que não são hexaedros estruturados.")
            position = tuple(bisect_right(edges, coord / 6) - 1 for edges, coord in zip(axes, coordinates))
            if any(not 0 <= i < size for i, size in zip(position, shape)):
                raise ValueError("Centro de uma célula fora da caixa da malha.")
            x, y, z = position
            index = x + nx * (y + ny * z)
            if labels[index] != -1:
                raise ValueError("Mais de uma célula ocupa a mesma posição da caixa.")
            labels[index] = cell
        return cls(shape, low, high, tuple(labels), count, tuple(axes))

    def slice(self, values, layer):
        width, height, depth = self.shape
        if len(values) != self.count or not 0 <= layer < depth:
            raise ValueError("Campo ou plano incompatível com a malha.")
        start = width * height * layer
        return [None if label < 0 else values[label]
                for label in self.labels[start:start + width * height]]


def field_times(case):
    return sorted(
        (path.name for path in case.iterdir() if path.is_dir() and re.fullmatch(NUMBER, path.name, re.I)
         and (path / "U").is_file() and (path / "p").is_file()),
        key=float,
    )


def sample_frame_indices(total, count):
    """Select up to count frames with even spacing and with the final frame included."""
    if count >= total:
        return range(total)
    if count == 1:
        return (total - 1,)
    gaps = count - 1
    return tuple((i * (total - 1) + gaps // 2) // gaps for i in range(count))


def processor_results(case):
    return sorted(path for path in case.iterdir() if path.is_dir()
                  and re.fullmatch(r"processor(?:\d+|s\d+(?:_\d+-\d+)?)", path.name))


def transient_frames(case, delta_t, start_step, end_step):
    start = start_step * delta_t
    tolerance = delta_t * 1e-4
    frames = [time for time in field_times(case) if float(time) - start > tolerance]
    expected = range(start_step + 1, end_step + 1)
    if len(frames) != len(expected) or any(
        not math.isclose(float(time), index * delta_t, rel_tol=0, abs_tol=tolerance)
        for time, index in zip(frames, expected)
    ):
        raise RuntimeError("O solver não gravou todos os passos transientes. Consulte o log do pimpleFoam.")
    return frames


def verify_transient_end(case, end_time, output_interval):
    frames = field_times(case)
    tolerance = max(output_interval * 1e-4, math.ulp(end_time) * 8)
    if not frames or float(frames[-1]) <= 0 or not math.isclose(
            float(frames[-1]), end_time, rel_tol=0, abs_tol=tolerance):
        actual = frames[-1] if frames else "nenhum"
        raise RuntimeError(f"Último tempo gravado: {actual} s. Esperado: {end_time:g} s. Consulte pimpleFoam.log.")


def field_data(case, time, grid, quantity,*,reader=None):
    if reader is None:
        from .case_fields import CaseFields
        reader=CaseFields(case)
    count = grid.count
    if quantity not in ('|U|','Ux','Uy','Uz'):
        return reader.read(time,quantity,'scalar',count)
    vectors = reader.read(time,'U','vector',count,vectors=True)
    if quantity == "|U|":
        return [math.hypot(*value) for value in vectors]
    axis = {"Ux": 0, "Uy": 1, "Uz": 2}[quantity]
    return [value[axis] for value in vectors]
