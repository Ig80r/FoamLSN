"""Editable polygons and two-dimensional set operations."""

import math
from itertools import combinations, pairwise


def edges(loop):
    return pairwise((*loop, loop[0]))


def cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def delta(a, b):
    return a[0] - b[0], a[1] - b[1]


def area(loop):
    base = loop[0]
    return math.fsum(cross(delta(a, base), delta(b, base)) for a, b in edges(loop)) / 2


def inside(point, loop):
    x, y = point
    return sum((a[1] > y) != (b[1] > y) and x < a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1])
               for a, b in edges(loop)) % 2 == 1


def intersections(a, b, c, d, tolerance):
    u, v, w = delta(b, a), delta(d, c), delta(c, a)
    lu, lv = math.hypot(*u), math.hypot(*v)
    determinant = cross(u, v)
    if abs(determinant) > tolerance * max(lu, lv):
        t, s = cross(w, v) / determinant, cross(w, u) / determinant
        if -tolerance / lu <= t <= 1 + tolerance / lu and -tolerance / lv <= s <= 1 + tolerance / lv:
            return [(max(0, min(1, t)), max(0, min(1, s)))]
        return []
    if abs(cross(u, w)) > tolerance * lu:
        return []
    axis = max(range(2), key=lambda i: abs(u[i]))
    other = max(range(2), key=lambda i: abs(v[i]))
    return [(max(0, min(1, t)), max(0, min(1, s))) for p in (a, b, c, d)
            if -tolerance / lu <= (t := (p[axis] - a[axis]) / u[axis]) <= 1 + tolerance / lu
            and -tolerance / lv <= (s := (p[other] - c[other]) / v[other]) <= 1 + tolerance / lv]


class BoxGrid:
    """Spatial hash over 2D axis-aligned bounding boxes (x0, y0, x1, y1)."""

    def __init__(self, bounds, padding=0.0):
        self.bounds = bounds
        self.padding = padding
        self.grid = {}
        self.oversized = []
        if not bounds:
            self.cell_size = 1.0
            return
        sizes = sorted(max(x1 - x0, y1 - y0) for x0, y0, x1, y1 in bounds)
        self.cell_size = max(1e-12, sizes[len(sizes) // 2], padding * 4)
        inv = 1.0 / self.cell_size
        pad = padding
        for idx, (x0, y0, x1, y1) in enumerate(bounds):
            ix0 = math.floor((x0 - pad) * inv)
            ix1 = math.floor((x1 + pad) * inv)
            iy0 = math.floor((y0 - pad) * inv)
            iy1 = math.floor((y1 + pad) * inv)
            if (ix1 - ix0 + 1) * (iy1 - iy0 + 1) > 64:
                self.oversized.append(idx)
            else:
                for ix in range(ix0, ix1 + 1):
                    for iy in range(iy0, iy1 + 1):
                        self.grid.setdefault((ix, iy), []).append(idx)

    def query_point(self, x, y):
        inv = 1.0 / self.cell_size
        cell = self.grid.get((math.floor(x * inv), math.floor(y * inv)), ())
        if self.oversized and cell:
            return (*self.oversized, *cell)
        return self.oversized or cell

    def query_box(self, x0, y0, x1, y1, padding=0.0):
        inv = 1.0 / self.cell_size
        ix0 = math.floor((x0 - padding) * inv)
        ix1 = math.floor((x1 + padding) * inv)
        iy0 = math.floor((y0 - padding) * inv)
        iy1 = math.floor((y1 + padding) * inv)
        if ix0 == ix1 and iy0 == iy1:
            cell = self.grid.get((ix0, iy0), ())
            if self.oversized and cell:
                return (*self.oversized, *cell)
            return self.oversized or cell
        if (ix1 - ix0 + 1) * (iy1 - iy0 + 1) > 64:
            return range(len(self.bounds))
        seen = set(self.oversized)
        result = list(self.oversized)
        for ix in range(ix0, ix1 + 1):
            for iy in range(iy0, iy1 + 1):
                for idx in self.grid.get((ix, iy), ()):
                    if idx not in seen:
                        seen.add(idx)
                        result.append(idx)
        return result


def _segment_bounds(segments):
    return [(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])) for a, b in segments]


def checked_loop(points):
    loop = tuple(tuple(point) for point in points)
    if len(loop) < 3 or any(len(p) != 2 or not all(type(v) in (int, float) and math.isfinite(v) for v in p)
                            for p in loop):
        raise ValueError("Use pelo menos três vértices XY válidos.")
    tolerance = max(math.dist(loop[0], p) for p in loop) * 1e-10
    segments = tuple(edges(loop))
    if len(set(loop)) != len(loop) or abs(area(loop)) <= tolerance**2:
        raise ValueError("O contorno deve ter área e vértices distintos.")
    seg_bounds = _segment_bounds(segments)
    n = len(segments)
    if n <= 32:
        for i, (a, b) in enumerate(segments):
            x0, y0, x1, y1 = seg_bounds[i]
            for j in range(i + 2, n - (i == 0)):
                u0, v0, u1, v1 = seg_bounds[j]
                if x1 >= u0 - tolerance and u1 >= x0 - tolerance and y1 >= v0 - tolerance and v1 >= y0 - tolerance:
                    if intersections(a, b, *segments[j], tolerance):
                        raise ValueError("O contorno não pode cruzar a si mesmo.")
    else:
        grid = BoxGrid(seg_bounds, padding=tolerance)
        for i, (a, b) in enumerate(segments):
            x0, y0, x1, y1 = seg_bounds[i]
            for j in grid.query_box(x0, y0, x1, y1):
                if j >= i + 2 and (i > 0 or j < n - 1):
                    u0, v0, u1, v1 = seg_bounds[j]
                    if x1 >= u0 - tolerance and u1 >= x0 - tolerance and y1 >= v0 - tolerance and v1 >= y0 - tolerance:
                        if intersections(a, b, *segments[j], tolerance):
                            raise ValueError("O contorno não pode cruzar a si mesmo.")
    return loop if area(loop) > 0 else loop[::-1]


def boolean(left, right, operation, *, mapped=False):
    if operation not in ("union", "difference", "intersection"):
        raise ValueError("Operação booleana desconhecida.")
    def filled(point):
        a, b = inside(point, left), inside(point, right)
        if operation == "union":
            return a or b
        return a and (b if operation == "intersection" else not b)

    return overlay((left, right), filled, mapped=mapped)


def overlay(contours, filled, *, mapped=True):
    loops = [tuple(edges(contour)) for contour in contours]
    bounds = [(min(x), min(y), max(x), max(y)) for x, y in (zip(*contour) for contour in contours)]
    cuts = [[[0.0, 1.0] for _ in segments] for segments in loops]
    tolerance = max(math.dist(contours[0][0], p) for contour in contours for p in contour) * 1e-9
    seg_bounds = {}
    seg_grids = {}

    def get_seg_bounds(side):
        sb = seg_bounds.get(side)
        if sb is None:
            sb = _segment_bounds(loops[side])
            seg_bounds[side] = sb
        return sb

    def get_seg_grid(side):
        sg = seg_grids.get(side)
        if sg is None:
            sg = BoxGrid(get_seg_bounds(side), padding=tolerance)
            seg_grids[side] = sg
        return sg

    if len(loops) <= 16:
        candidate_pairs = combinations(range(len(loops)), 2)
    else:
        contour_grid = BoxGrid(bounds, padding=tolerance)
        candidate_pairs = (
            (left, right)
            for left in range(len(loops))
            for right in contour_grid.query_box(*bounds[left])
            if right > left
        )

    for left, right in candidate_pairs:
        x0, y0, x1, y1 = bounds[left]
        u0, v0, u1, v1 = bounds[right]
        if x1 < u0 - tolerance or u1 < x0 - tolerance or y1 < v0 - tolerance or v1 < y0 - tolerance:
            continue
        sb_left = get_seg_bounds(left)
        sb_right = get_seg_bounds(right)
        segs_left = loops[left]
        segs_right = loops[right]
        if len(segs_left) <= len(segs_right):
            grid_right = get_seg_grid(right) if len(segs_right) > 32 else None
            for i, (a, b) in enumerate(segs_left):
                ax0, ay0, ax1, ay1 = sb_left[i]
                indices = grid_right.query_box(ax0, ay0, ax1, ay1) if grid_right is not None else range(len(segs_right))
                for j in indices:
                    cx0, cy0, cx1, cy1 = sb_right[j]
                    if ax1 < cx0 - tolerance or cx1 < ax0 - tolerance or ay1 < cy0 - tolerance or cy1 < ay0 - tolerance:
                        continue
                    for t, s in intersections(a, b, *segs_right[j], tolerance):
                        cuts[left][i].append(t)
                        cuts[right][j].append(s)
        else:
            grid_left = get_seg_grid(left) if len(segs_left) > 32 else None
            for j, (c, d) in enumerate(segs_right):
                cx0, cy0, cx1, cy1 = sb_right[j]
                indices = grid_left.query_box(cx0, cy0, cx1, cy1) if grid_left is not None else range(len(segs_left))
                for i in indices:
                    ax0, ay0, ax1, ay1 = sb_left[i]
                    if ax1 < cx0 - tolerance or cx1 < ax0 - tolerance or ay1 < cy0 - tolerance or cy1 < ay0 - tolerance:
                        continue
                    for t, s in intersections(*segs_left[i], c, d, tolerance):
                        cuts[left][i].append(t)
                        cuts[right][j].append(s)

    def node(p):
        return tuple(round(value / tolerance) for value in delta(p, contours[0][0]))

    boundary = {}
    for side, (segments, breaks) in enumerate(zip(loops, cuts)):
        for edge, ((a, b), values) in enumerate(zip(segments, breaks)):
            dx, dy = delta(b, a)
            length = math.hypot(dx, dy)
            nx, ny = -dy * tolerance * 4 / length, dx * tolerance * 4 / length
            for lo, hi in pairwise(sorted(set(values))):
                if (hi - lo) * length <= tolerance:
                    continue
                mid = (lo + hi) / 2
                x, y = a[0] + mid * dx, a[1] + mid * dy
                l, r = filled((x + nx, y + ny)), filled((x - nx, y - ny))
                if l == r:
                    continue
                p, q = [(a[0] + t * dx, a[1] + t * dy) for t in (lo, hi)]
                if not l:
                    p, q = q, p
                start, end = node(p), node(q)
                if start in boundary and boundary[start][0] != end:
                    raise ValueError("A operação produziu regiões que se tocam apenas em um ponto.")
                boundary.setdefault(start, (end, p, (side, edge)))
    result = []
    while boundary:
        start = cursor = next(iter(boundary))
        loop, sources = [], []
        while cursor in boundary:
            cursor, p, source = boundary.pop(cursor)
            loop.append(p)
            sources.append(source)
        if cursor != start or len(loop) < 3 or (not mapped and area(loop) <= 0):
            raise ValueError("A operação produziu um contorno aberto ou um furo dentro do sólido.")
        checked = checked_loop(loop)
        result.append((tuple(loop), tuple(sources)) if mapped else checked)
    return result
