"""Trace instantaneous streamlines of the projected cell velocity in XY."""

import math
from bisect import bisect_right
from collections import defaultdict

from .field_data import FittedMesh, Grid
from .planar import cross, delta, edges, inside


def cell_locator(grid):
    x0, y0, _ = grid.low
    x1, y1, _ = grid.high
    if isinstance(grid, Grid):
        x_edges, y_edges, _ = grid.edges
        nx = grid.shape[0]

        def locate(x, y):
            if x0 <= x < x1 and y0 <= y < y1:
                return (bisect_right(y_edges, y) - 1) * nx + bisect_right(x_edges, x) - 1

        return locate

    polygons = grid.polygons if isinstance(grid, FittedMesh) else None
    if polygons:
        rectangles = []
        for polygon in polygons:
            x, y = zip(*polygon)
            rectangles.append((min(x), min(y), max(x), max(y)))
    else:
        rectangles = grid.rectangles
    bins = defaultdict(list)
    resolution = min(96, max(1, math.isqrt(len(rectangles))))
    sx, sy = resolution / (x1 - x0), resolution / (y1 - y0)
    for i, (a, b, c, d) in enumerate(rectangles):
        for ix in range(int((a - x0) * sx), min(resolution - 1, int((c - x0) * sx)) + 1):
            for iy in range(int((b - y0) * sy), min(resolution - 1, int((d - y0) * sy)) + 1):
                bins[ix, iy].append(i)

    def locate(x, y):
        if x0 <= x < x1 and y0 <= y < y1:
            key = min(resolution - 1, int((x - x0) * sx)), min(resolution - 1, int((y - y0) * sy))
            for i in bins.get(key, ()):
                a, b, c, d = rectangles[i]
                if a <= x <= c and b <= y <= d and (not polygons or inside((x, y), polygons[i])):
                    return i

    return locate


def velocity_sampler(grid, locate, vectors):
    if isinstance(grid, Grid):
        x_edges, y_edges, _ = grid.edges
        nx, ny, _ = grid.shape
        x_centers = tuple((a + b) / 2 for a, b in zip(x_edges, x_edges[1:]))
        y_centers = tuple((a + b) / 2 for a, b in zip(y_edges, y_edges[1:]))

        def weights(centers, coordinate):
            i = bisect_right(centers, coordinate)
            if i == 0 or i == len(centers):
                return ((max(0, i - 1), 1.),)
            t = (coordinate - centers[i - 1]) / (centers[i] - centers[i - 1])
            return ((i - 1, 1 - t), (i, t))

        def bilinear(x, y, index):
            total = u = v = 0.
            for i, wx in weights(x_centers, x):
                for j, wy in weights(y_centers, y):
                    value = vectors[j * nx + i]
                    if value is not None:
                        weight = wx * wy
                        total += weight
                        u += weight * value[0]
                        v += weight * value[1]
            return (u / total, v / total) if total else vectors[index][:2]

        interpolate = bilinear
    elif isinstance(grid, FittedMesh):
        totals = defaultdict(lambda: [0., 0., 0])
        centers = []
        for polygon, (u, v, _) in zip(grid.polygons, vectors):
            centers.append(tuple(sum(c) / len(c) for c in zip(*polygon)))
            for vertex in polygon:
                summed = totals[vertex]
                summed[0] += u
                summed[1] += v
                summed[2] += 1
        nodal = {point: (u / count, v / count) for point, (u, v, count) in totals.items()}
        fans = [
            [(a, b, delta(a, c), delta(b, c), cross(delta(a, c), delta(b, c))) for a, b in edges(polygon)]
            for polygon, c in zip(grid.polygons, centers)
        ]

        def barycentric(x, y, index):
            offset = delta((x, y), centers[index])
            u, v, _ = vectors[index]
            for a, b, first, second, determinant in fans[index]:
                if not determinant:
                    continue
                alpha = cross(offset, second) / determinant
                beta = cross(first, offset) / determinant
                middle = 1 - alpha - beta
                if min(alpha, beta, middle) >= -1e-10:
                    return (u * middle + nodal[a][0] * alpha + nodal[b][0] * beta,
                            v * middle + nodal[a][1] * alpha + nodal[b][1] * beta)
            return u, v

        interpolate = barycentric
    else:
        def interpolate(x, y, index):
            return vectors[index][:2]

    def sample(x, y):
        index = locate(x, y)
        if index is not None and vectors[index] is not None:
            return interpolate(x, y, index)
        return None

    return sample


def trace(bounds, locate, vectors, *, seeds=None, direction="both", max_length=None, sample=None):
    x0, y0, x1, y1 = bounds
    dx, dy = x1 - x0, y1 - y0
    spacing = min(dx, dy) / 110
    length = max_length if max_length is not None else max(dx, dy) + 10 * spacing
    limit = min(1400, max(1, math.ceil(length / spacing)))
    reference = max((math.hypot(*value[:2]) for value in vectors if value is not None), default=0)
    if not reference:
        return []

    def heading_at(x, y):
        if sample is None:
            index = locate(x, y)
            value = vectors[index] if index is not None else None
        else:
            value = sample(x, y)
        if value is None:
            return None
        u, v = value[:2]
        speed = math.hypot(u, v)
        return (u / speed, v / speed) if speed > reference * 1e-8 else None

    def follow(start, step):
        path = [start]
        x, y = start
        sign = math.copysign(1., step)
        for i in range(limit):
            step = sign * min(spacing, length - i * spacing)
            first = heading_at(x, y)
            if first is None:
                break
            second = heading_at(x + first[0] * step / 2, y + first[1] * step / 2)
            if second is None:
                break
            third = heading_at(x + second[0] * step / 2, y + second[1] * step / 2)
            fourth = heading_at(x + third[0] * step, y + third[1] * step) if third else None
            if fourth is None:
                break
            a, b = (origin + step * (p + 2 * q + 2 * r + s) / 6
                    for origin, p, q, r, s in zip((x, y), first, second, third, fourth))
            if heading_at(a, b) is None:
                break
            if len(path) > 2 and math.dist((a, b), path[-2]) < spacing / 2:
                break
            if math.dist((a, b), start) < spacing / 2 and len(path) > 8:
                path.append(start)
                break
            path.append((a, b))
            x, y = a, b
        return path

    if seeds is None:
        seeds = grid_seeds(bounds, 35)
    paths = []
    for start in seeds:
        forward = follow(start, spacing) if direction != "backward" else [start]
        closed = len(forward) > 1 and forward[-1] == start
        line = follow(start, -spacing)[:0:-1] + forward if direction != "forward" and not closed else forward
        if len(line) > 1:
            paths.append(_remove_collinear(line, spacing))
    return paths


def grid_seeds(bounds, count):
    x0, y0, x1, y1 = bounds
    dx, dy = x1 - x0, y1 - y0
    shorter = max(1, round(math.sqrt(count / 1.4)))
    longer = math.ceil(count / shorter)
    nx, ny = (longer, shorter) if dx >= dy else (shorter, longer)
    return [(x0 + (ix + .5) * dx / nx, y0 + (iy + .25 + .5 * (ix + .5) / nx) * dy / ny)
            for iy in range(ny) for ix in range(nx)][:count]


def _remove_collinear(line, spacing):
    points = line[:1]
    for midpoint, end in zip(line[1:], line[2:]):
        x, y = points[-1]
        ax, ay = midpoint[0] - x, midpoint[1] - y
        bx, by = end[0] - midpoint[0], end[1] - midpoint[1]
        if abs(ax * by - ay * bx) > spacing * spacing * 1e-8 or ax * bx + ay * by <= 0:
            points.append(midpoint)
    points.append(line[-1])
    return points


def visible_runs(points, bounds):
    """Clip a projected polyline to the plot rectangle."""
    x0, y0, x1, y1 = bounds
    run = []
    for (x, y), (a, b) in zip(points, points[1:]):
        dx, dy = a - x, b - y
        low, high = 0.0, 1.0
        for p, q in ((-dx, x - x0), (dx, x1 - x), (-dy, y - y0), (dy, y1 - y)):
            if not p:
                if q < 0:
                    low, high = 1.0, 0.0
                    break
            elif p < 0:
                low = max(low, q / p)
            else:
                high = min(high, q / p)
        if low <= high:
            start = (x, y) if low == 0 else (x + low * dx, y + low * dy)
            end = (a, b) if high == 1 else (x + high * dx, y + high * dy)
            if run and run[-1] != start:
                yield run
                run = []
            if not run:
                run.append(start)
            run.append(end)
        elif run:
            yield run
            run = []
    if run:
        yield run
