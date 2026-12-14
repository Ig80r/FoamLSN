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


def checked_loop(points):
    loop = tuple(tuple(point) for point in points)
    if len(loop) < 3 or any(len(p) != 2 or not all(type(v) in (int, float) and math.isfinite(v) for v in p)
                            for p in loop):
        raise ValueError("Use pelo menos três vértices XY válidos.")
    tolerance = max(math.dist(loop[0], p) for p in loop) * 1e-10
    segments = tuple(edges(loop))
    if len(set(loop)) != len(loop) or abs(area(loop)) <= tolerance**2:
        raise ValueError("O contorno deve ter área e vértices distintos.")
    for i, (a, b) in enumerate(segments):
        for j in range(i + 2, len(segments) - (i == 0)):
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
    for left, right in combinations(range(len(loops)), 2):
        x0, y0, x1, y1 = bounds[left]
        u0, v0, u1, v1 = bounds[right]
        if x1 < u0 - tolerance or u1 < x0 - tolerance or y1 < v0 - tolerance or v1 < y0 - tolerance:
            continue
        for i, (a, b) in enumerate(loops[left]):
            for j, (c, d) in enumerate(loops[right]):
                for t, s in intersections(a, b, c, d, tolerance):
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
