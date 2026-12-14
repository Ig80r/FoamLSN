"""One-level refinement and coarsening of a body-fitted planar base mesh."""

import math
from collections import defaultdict
from dataclasses import dataclass

from .field_data import read_topology
from .section_mesh import connectivity, patches, perimeter, signed_area, split_cell


def edge(a, b):
    return min(a, b), max(a, b)


def cell_geometry(polygon):
    area = signed_area(polygon)
    origin = polygon[0]
    local = tuple((x - origin[0], y - origin[1]) for x, y in polygon)
    terms = [(a, b, a[0] * b[1] - b[0] * a[1]) for a, b in perimeter(local)]
    center = tuple(origin[i] + math.fsum((a[i] + b[i]) * cross for a, b, cross in terms) / (6 * area)
                   for i in range(2))
    return area, center


@dataclass
class PlanarLevel:
    points: list
    cells: list
    boundary: dict
    parents: list
    selected: frozenset

    @property
    def count(self):
        return len(self.cells)

    def polygon(self, cell):
        return tuple(self.points[p] for p in cell)

    @classmethod
    def load(cls, mesh):
        points, faces, owners, _ = read_topology(mesh)
        spans = patches(mesh / "boundary")
        if "frontAndBack" not in spans or not points or not owners:
            raise ValueError("A adaptação requer uma camada 2D com a fronteira frontAndBack.")
        front = {label: point[:2] for label, point in enumerate(points) if point[2] == 0}
        labels = {label: i for i, label in enumerate(front)}
        count = max(owners) + 1
        cells = [None] * count
        for index in spans["frontAndBack"]:
            face = faces[index]
            if all(p in front for p in face):
                cells[owners[index]] = tuple(labels[p] for p in reversed(face))
        xy = list(front.values())
        if any(cell is None or len(cell) < 3 or signed_area(tuple(xy[p] for p in cell)) <= 0 for cell in cells):
            raise ValueError("A malha adaptativa requer uma face válida em XY por célula.")
        boundary = {}
        for name, span in spans.items():
            if name == "frontAndBack":
                continue
            for index in span:
                a, b = (labels[p] for p in faces[index] if p in front)
                boundary[edge(a, b)] = name
        return cls(xy, cells, boundary, list(range(count)), frozenset())

    def gradients(self, velocity, periodic):
        centers = [cell_geometry(self.polygon(cell))[1] for cell in self.cells]
        adjacency = connectivity(self.cells)
        scores = [0.0] * (max(self.parents) + 1)

        def measure(left, right, shift=(0, 0)):
            a, b = centers[left], centers[right]
            distance = math.hypot(b[0] - shift[0] - a[0], b[1] - shift[1] - a[1])
            if distance > 0:
                gradient = math.dist(velocity[left], velocity[right]) / distance
                for parent in (self.parents[left], self.parents[right]):
                    scores[parent] = max(scores[parent], gradient)

        for neighbours in adjacency.values():
            if len(neighbours) == 2:
                measure(neighbours[0][0], neighbours[1][0])
        for first, second, shift in periodic:
            left, right = periodic_edges(self.points, self.boundary, first, second)
            for a, b in zip(left, right, strict=True):
                measure(adjacency[a][0][0], adjacency[b][0][0], shift)
        return scores

    def refined(self, selected, periodic):
        cuts = {edge(a, b) for index in selected for a, b in perimeter(self.cells[index])}
        for first, second, _ in periodic:
            left, right = periodic_edges(self.points, self.boundary, first, second)
            for a, b in zip(left, right, strict=True):
                if a in cuts or b in cuts:
                    cuts.update((a, b))
        points = self.points.copy()
        mids = {}
        for a, b in sorted(cuts):
            mids[a, b] = len(points)
            points.append(tuple((x + y) / 2 for x, y in zip(points[a], points[b])))
        cells, parents = [], []
        for index, cell in enumerate(self.cells):
            middle = [mids.get(edge(a, b)) for a, b in perimeter(cell)]
            if index in selected and len(cell) == 3:
                children = [(p, middle[i], middle[i - 1]) for i, p in enumerate(cell)] + [tuple(middle)]
            elif index in selected:
                center = len(points)
                points.append(cell_geometry(self.polygon(cell))[1])
                children = [(p, middle[i], center, middle[i - 1]) for i, p in enumerate(cell)]
                children = [part for child in children for part in split_cell(child, points)]
            elif any(p is not None for p in middle):
                outline = tuple(p for pair in zip(cell, middle) for p in pair if p is not None)
                children = split_cell(outline, points)
            else:
                children = [cell]
            cells.extend(children)
            parents.extend([index] * len(children))
        boundary = {}
        for (a, b), name in self.boundary.items():
            midpoint = mids.get((a, b))
            if midpoint is None:
                boundary[a, b] = name
            else:
                boundary[edge(a, midpoint)] = boundary[edge(midpoint, b)] = name
        return PlanarLevel(points, cells, boundary, parents, selected)


def periodic_edges(points, boundary, first, second):
    # The two straight periodic patches differ by the project's translation.
    def midpoint(labels):
        a, b = (points[label] for label in labels)
        return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2

    left = [labels for labels, name in boundary.items() if name == first]
    right = [labels for labels, name in boundary.items() if name == second]
    x, y = zip(*(midpoint(labels) for labels in left))
    axis = 0 if max(x) - min(x) >= max(y) - min(y) else 1
    left.sort(key=lambda labels: midpoint(labels)[axis])
    right.sort(key=lambda labels: midpoint(labels)[axis])
    return left, right


def remap_fields(before, after, velocity, pressure):
    # Unchanged cells keep their values. Changed subdivisions share the
    # area-weighted mean of their original base cell; depth is constant.
    originals = {}
    totals = defaultdict(list)
    for index, parent in enumerate(before.parents):
        polygon = before.polygon(before.cells[index])
        values = (*velocity[index], pressure[index])
        originals[parent, polygon] = values
        totals[parent].append((signed_area(polygon), values))
    updated = [(parent, after.polygon(cell)) for parent, cell in zip(after.parents, after.cells)]
    changed = {parent for parent, polygon in updated if (parent, polygon) not in originals}
    averages = {}
    for parent in changed:
        entries = totals[parent]
        weight = math.fsum(area for area, _ in entries)
        averages[parent] = tuple(math.fsum(area * values[i] for area, values in entries) / weight
                                 for i in range(4))
    values = [averages[parent] if parent in changed else originals[parent, polygon]
              for parent, polygon in updated]
    return [value[:3] for value in values], [value[3] for value in values]
