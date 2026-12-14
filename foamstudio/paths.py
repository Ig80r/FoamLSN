"""Geometry and editing operations for closed planar Bézier paths."""

import math
from dataclasses import dataclass


def between(a, b, t):
    return tuple(x + t * (y - x) for x, y in zip(a, b))


def split_curve(a, b, controls, t):
    if controls is None:
        return between(a, b, t), None, None
    c, d = controls
    m, n, p = between(a, c, t), between(c, d, t), between(d, b, t)
    q, r = between(m, n, t), between(n, p, t)
    return between(q, r, t), (m, q), (r, p)


def sample_segment(a, b, controls, steps=24):
    if controls is None:
        return (a, b)
    return (a, *(split_curve(a, b, controls, index / steps)[0] for index in range(1, steps)), b)


def flatten(points, handles, *, closed=True, steps=32):
    """Return sample vertices and the original edge index of each outgoing edge."""
    count = len(points) if closed else max(0, len(points) - 1)
    vertices, sources = [], []
    for index in range(count):
        path = sample_segment(points[index], points[(index + 1) % len(points)], handles[index], steps)
        vertices.extend(path[:-1])
        sources.extend([index] * (len(path) - 1))
    if not closed and points:
        vertices.append(points[-1])
    return tuple(vertices), tuple(sources)


@dataclass
class PathDraft:
    points: list
    handles: list
    sources: list
    closed: bool = False

    def __post_init__(self):
        self.history = []
        self.node = self.edge = None

    def remember(self):
        self.history.append((self.points.copy(), self.handles.copy(), self.sources.copy(), self.closed))
        if len(self.history) > 50:
            del self.history[0]

    def undo(self):
        if self.history:
            self.points, self.handles, self.sources, self.closed = self.history.pop()
            self.node = self.edge = None

    def append(self, point):
        self.points.append(point)
        self.handles.append(None)
        self.sources.append(None)
        self.node = len(self.points) - 1
        self.edge = None

    def insert(self, edge, parameter):
        point, left, right = split_curve(self.points[edge], self.points[(edge + 1) % len(self.points)],
                                          self.handles[edge], parameter)
        index = edge + 1
        self.points.insert(index, point)
        self.handles[edge] = left
        self.handles.insert(index, right)
        self.sources.insert(index, self.sources[edge])
        self.node, self.edge = index, None
        return index

    def remove_node(self):
        if self.node is None or len(self.points) <= (3 if self.closed else 0):
            return
        self.remember()
        index = self.node
        prior = index - 1
        if self.closed or index > 0:
            self.handles[prior] = None
            if self.sources[prior] != self.sources[index]:
                self.sources[prior] = None
        self.points.pop(index)
        self.handles.pop(index)
        self.sources.pop(index)
        self.node = self.edge = None

    def curve(self, edge):
        self.node, self.edge = None, edge
        if self.handles[edge] is None:
            a, b = self.points[edge], self.points[(edge + 1) % len(self.points)]
            dx, dy = b[0] - a[0], b[1] - a[1]
            self.handles[edge] = tuple((x + dy * .18, y - dx * .18)
                                       for x, y in (between(a, b, 1 / 3), between(a, b, 2 / 3)))

    def move_node(self, index, point):
        old = self.points[index]
        self.points[index] = point
        dx, dy = point[0] - old[0], point[1] - old[1]
        for edge, control in ((index, 0), (index - 1, 1)):
            if (edge >= 0 or self.closed) and self.handles[edge] is not None:
                pair = list(self.handles[edge])
                x, y = pair[control]
                pair[control] = x + dx, y + dy
                self.handles[edge] = tuple(pair)

    def translate(self, dx, dy):
        self.points = [(x + dx, y + dy) for x, y in self.points]
        self.handles = [tuple((x + dx, y + dy) for x, y in pair) if pair else None for pair in self.handles]

    def edge_at(self, point, tolerance):
        closest = None
        for edge in range(len(self.points) if self.closed else max(0, len(self.points) - 1)):
            path = sample_segment(self.points[edge], self.points[(edge + 1) % len(self.points)], self.handles[edge])
            for step, (a, b) in enumerate(zip(path, path[1:])):
                dx, dy = b[0] - a[0], b[1] - a[1]
                squared = dx * dx + dy * dy
                if not squared:
                    continue
                t = max(0., min(1., ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / squared))
                distance = math.dist(point, (a[0] + t * dx, a[1] + t * dy))
                if distance <= tolerance:
                    tolerance = distance
                    closest = edge, (step + t) / (len(path) - 1)
        return closest
