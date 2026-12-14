"""Closed 2D primitives offered in the assembly palette."""

import math
from dataclasses import replace

from .geometry import Solid


PALETTE = {
    "rectangle": ("▭", "Retângulo"), "square": ("□", "Quadrado"),
    "circle": ("○", "Círculo"), "ellipse": ("⬭", "Elipse"),
    "triangle": ("△", "Triângulo"), "pentagon": ("⬠", "Pentágono"),
    "hexagon": ("⬡", "Hexágono"), "octagon": ("⯃", "Octógono"),
    "trapezoid": ("⏢", "Trapézio"), "parallelogram": ("▱", "Paralelogramo"),
    "sector": ("◔", "Setor circular"), "semicircle": ("◠", "Semicírculo"),
    "rounded": ("▢", "Retângulo arredondado"), "capsule": ("⬯", "Cápsula"),
    "star": ("☆", "Estrela"),
}


def _arc(x, y, radius, start, sweep, steps):
    return [(x + radius * math.cos(t), y + radius * math.sin(t))
            for t in (start + sweep * i / steps for i in range(steps + 1))]


def primitive(kind, name, x, y, box):
    radius = min(box.length, box.height) / 6
    if kind in ("rectangle", "square", "triangle", "circle", "ellipse"):
        a, b = (box.length / 3, box.height / 2) if kind in ("rectangle", "triangle") else (radius, radius * .7)
        if kind == "square":
            kind, a, b = "rectangle", 2 * radius, 2 * radius
        return Solid(kind, name, x, y, box.depth / 2, a, b, box.depth)

    if count := {"pentagon": 5, "hexagon": 6, "octagon": 8, "star": 10}.get(kind):
        angles = [math.pi / 2 + i * math.tau / count for i in range(count)]
        lengths = [.45 if kind == "star" and i % 2 else 1 for i in range(count)]
        points = [(r * math.cos(t), r * math.sin(t)) for r, t in zip(lengths, angles)]
    elif kind == "trapezoid":
        points = ((-1, -.65), (1, -.65), (.6, .65), (-.6, .65))
    elif kind == "parallelogram":
        points = ((-1, -.65), (.45, -.65), (1, .65), (-.45, .65))
    elif kind in ("sector", "semicircle"):
        angle = math.pi / 4 if kind == "sector" else 0
        points = _arc(0, 0, 1, angle, math.pi - 2 * angle, 20)
        if kind == "sector":
            points.append((0, 0))
    elif kind == "capsule":
        points = _arc(.6, 0, .45, -math.pi / 2, math.pi, 12) + _arc(-.6, 0, .45, math.pi / 2, math.pi, 12)
    else:
        points = [p for (a, b), start in zip(((.8, .45), (-.8, .45), (-.8, -.45), (.8, -.45)), range(4))
                  for p in _arc(a, b, .25, start * math.pi / 2, math.pi / 2, 6)]
    shape = Solid.polygon(name, [(radius * a, radius * b) for a, b in points], box.depth)
    return replace(shape, x=x, y=y)
