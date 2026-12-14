"""Interactive depth-buffered surfaces and cell-data sections."""

import ctypes as ct
import math
import tkinter as tk
from array import array
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property
from itertools import pairwise
from itertools import product
from pathlib import Path

from .field_data import read_topology
from .navigation import Camera, wheel_steps
from .section_mesh import patches, signed_area, split_cell, turn


def _load():
    try:
        draw = ct.CDLL(str(Path(__file__).with_name("_raster.dll"))).draw_volume
    except (AttributeError, OSError):
        return None
    uint = ct.c_uint32
    draw.argtypes = (ct.POINTER(ct.c_double), ct.POINTER(uint), uint, ct.c_char_p, ct.POINTER(uint),
                     ct.POINTER(ct.c_char), ct.POINTER(uint), ct.c_int, ct.c_int, ct.c_int)
    draw.restype = ct.c_int
    return draw


_draw = _load()


@dataclass
class Surface:
    points: tuple
    triangles: tuple
    labels: tuple
    outlines: tuple = ()

    @cached_property
    def native(self):
        triangles = array("I", (i for face in self.triangles for i in face))
        labels = array("I", self.labels)
        return ((ct.c_uint32 * len(triangles)).from_buffer(triangles),
                (ct.c_uint32 * len(labels)).from_buffer(labels))


class VolumeMesh:
    def __init__(self, source):
        self.points, self.faces, self.owners, self.neighbours = read_topology(source)
        if not self.points or not self.owners or len(self.owners) != len(self.faces):
            raise ValueError("Malha volumétrica incompleta.")
        if (min(self.owners + self.neighbours) < 0 or
                any(len(face) < 3 or min(face) < 0 or max(face) >= len(self.points) for face in self.faces)):
            raise ValueError("Topologia volumétrica inválida.")
        self.count = max(self.owners + self.neighbours) + 1
        self.low = tuple(map(min, zip(*self.points)))
        self.high = tuple(map(max, zip(*self.points)))
        self.patches = patches(source / "boundary")
        if any(span.stop > len(self.faces) or span.start < len(self.neighbours) for span in self.patches.values()):
            raise ValueError("Fronteiras fora da topologia volumétrica.")

    def surface(self, patch_colors=False, only=None):
        triangles, labels = [], []
        for patch, (name, span) in enumerate(self.patches.items()):
            if only is not None and name not in only:
                continue
            for index in span:
                labels_id = patch if patch_colors else self.owners[index]
                for face in self._face_triangles(self.faces[index]):
                    triangles.append(face)
                    labels.append(labels_id)
        return Surface(tuple(self.points), tuple(triangles), tuple(labels))

    def _face_triangles(self, face):
        if len(face) == 3:
            return (face,)
        coords = [self.points[i] for i in face]
        areas = [abs(signed_area(tuple((p[(axis+1)%3], p[(axis+2)%3]) for p in coords))) for axis in range(3)]
        axis = max(range(3), key=areas.__getitem__)
        xy = {i: (p[(axis+1)%3], p[(axis+2)%3]) for i, p in zip(face, coords)}
        order = face if signed_area(tuple(xy[i] for i in face)) > 0 else face[::-1]
        if any(turn(xy[order[i-1]], xy[order[i]], xy[order[(i+1)%len(order)]]) < 0 for i in range(len(order))):
            try:
                polygons = split_cell(order, xy)
            except ValueError:
                polygons = (order,)
        else:
            polygons = (order,)
        return tuple((poly[0], a, b) for poly in polygons for a, b in pairwise(poly[1:]))

    def slice(self, axis, fraction):
        low, high = self.low[axis], self.high[axis]
        plane = low + fraction * (high - low)
        # Offset a coincident cell face to keep a single value on the section.
        plane += (high - low) * 1e-9 * (-1 if fraction >= .5 else 1)
        u, v = (k for k in range(3) if k != axis)
        points, triangles, labels, outlines = [], [], [], []
        sections = defaultdict(list)
        crossings = {}

        def hit(i, j):
            key = min(i, j), max(i, j)
            if key not in crossings:
                a, b = (self.points[k] for k in key)
                ratio = (plane - a[axis]) / (b[axis] - a[axis])
                crossings[key] = tuple(a[k] + ratio * (b[k] - a[k]) for k in (u, v))
            return crossings[key]

        def point(x, y):
            coords = [plane] * 3
            coords[u], coords[v] = x, y
            return tuple(coords)

        elevations = [p[axis] <= plane for p in self.points]
        for i, face in enumerate(self.faces):
            side = elevations[face[0]]
            if all(elevations[p] == side for p in face[1:]):
                continue
            for a, b, c in self._face_triangles(face):
                ends = tuple(hit(p, q) for p, q in ((a, b), (b, c), (c, a)) if elevations[p] != elevations[q])
                if len(ends) != 2 or ends[0] == ends[1]:
                    continue
                outlines.append(tuple(point(*xy) for xy in ends))
                sections[self.owners[i]].append(ends)
                if i < len(self.neighbours):
                    sections[self.neighbours[i]].append(ends)
        for cell, segments in sections.items():
            levels = sorted({y for line in segments for _, y in line})
            # Pair crossings in each band to keep concave regions and holes open.
            for a, b in pairwise(levels):
                mid = (a + b) / 2
                hits = []
                for (x, y), (s, t) in segments:
                    if not min(y, t) < mid < max(y, t):
                        continue
                    slope = (s - x) / (t - y)
                    hits.append((x + slope * (mid - y), x + slope * (a - y), x + slope * (b - y)))
                hits.sort()
                for (_, l0, l1), (_, r0, r1) in zip(hits[::2], hits[1::2]):
                    base = len(points)
                    points.extend((point(l0, a), point(r0, a), point(r1, b), point(l1, b)))
                    if l0 < r0:
                        triangles.append((base, base + 1, base + 2))
                        labels.append(cell)
                    if l1 < r1:
                        triangles.append((base, base + 2, base + 3))
                        labels.append(cell)
        return Surface(tuple(points), tuple(triangles), tuple(labels), tuple(outlines))

    @cached_property
    def locate(self):
        bounds = self.low, self.high
        width = tuple(b - a for a, b in zip(*bounds))
        bins = defaultdict(list)
        steps = max(2, min(45, round(self.count ** (1/3))))
        cells = [[] for _ in range(self.count)]
        cell_planes = [[] for _ in range(self.count)]

        def index(point):
            return tuple(max(0, min(steps - 1, int(steps * (p-a)/d)))
                         for p, a, d in zip(point, self.low, width))

        for i, face in enumerate(self.faces):
            a, b, c = map(self.points.__getitem__, face[:3])
            v, w = (tuple(q-p for p, q in zip(a, point)) for point in (b, c))
            normal = tuple(v[(j+1)%3]*w[(j+2)%3]-v[(j+2)%3]*w[(j+1)%3] for j in range(3))
            norm = math.hypot(*normal)
            normal = tuple(q / norm for q in normal) if norm else normal
            d = sum(x*y for x, y in zip(a, normal))
            owners = ((self.owners[i], 1),)
            if i < len(self.neighbours):
                owners += ((self.neighbours[i], -1),)
            for cell, sign in owners:
                cells[cell].extend(face)
                cell_planes[cell].append(tuple(sign * x for x in (*normal, d)))
        for i, labels in enumerate(cells):
            if labels:
                vertices = tuple(zip(*(self.points[p] for p in set(labels))))
                lower, upper = index(map(min, vertices)), index(map(max, vertices))
                for key in product(*(range(a, b + 1) for a, b in zip(lower, upper))):
                    bins[key].append(i)
        tolerance = 1e-10 * max(width)

        def lookup(point):
            if not all(a <= p <= b for p, a, b in zip(point, *bounds)):
                return None
            x, y, z = point
            return next((cell for cell in bins.get(index(point), ()) if all(
                a*x + b*y + c*z <= d + tolerance for a, b, c, d in cell_planes[cell])), None)

        return lookup

    def streamlines(self, vectors, fraction):
        lx, ly, lz = (q-p for p, q in zip(self.low, self.high))
        step = min(lx, ly, lz) / 45
        count = min(480, math.ceil(math.hypot(lx, ly, lz) / step))
        reference = max(map(lambda v: math.hypot(*v), vectors), default=0)
        if reference <= 0:
            return ()

        def direction(point):
            index = self.locate(point)
            if index is not None:
                value = vectors[index]
                speed = math.hypot(*value)
                if speed > reference * 1e-8:
                    return tuple(v / speed for v in value)
            return None

        paths = []
        for i, j in product(range(6), repeat=2):
            seed = (self.low[0] + fraction * lx, self.low[1] + (i+.5)*ly/6, self.low[2] + (j+.5)*lz/6)
            line = [seed]
            for _ in range(count):
                start = line[-1]
                initial = direction(start)
                if not initial:
                    break
                middle = direction(tuple(p + v*step/2 for p, v in zip(start, initial)))
                if not middle:
                    break
                end = tuple(p + v*step for p, v in zip(start, middle))
                if not direction(end):
                    break
                line.append(end)
            if len(line) > 1:
                paths.append(line)
        return tuple(paths)


class VolumeView(tk.Canvas):
    def __init__(self, parent, picked=None, moved=None):
        super().__init__(parent, highlightthickness=0, height=270)
        self.dark = True
        self.surface = None
        self.bounds = None
        self.colors = b""
        self.wire = False
        self.shaded = False
        self.camera = Camera()
        self.angle, self.elevation = -.52, .60
        self.drag = self.press = None
        self.image = self.labels = None
        self.job = None
        self.picked, self.moved = picked, moved
        self.caption = ""
        self.legend = None
        self.polylines = ()
        self.bind("<Configure>", self.schedule)
        self.bind("<ButtonPress-1>", self._begin)
        self.bind("<B1-Motion>", self._orbit)
        self.bind("<ButtonRelease-1>", self._end)
        self.bind("<Motion>", self._hover)
        for button in (2, 3):
            self.bind(f"<ButtonPress-{button}>", self._begin)
            self.bind(f"<B{button}-Motion>", self._pan)
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind(event, self._zoom)

    def fit(self):
        self.camera.reset()
        self.schedule()

    def zoom_center(self, steps):
        centre = self.winfo_width() / 2, self.winfo_height() / 2
        self.camera.zoom(*centre, centre, steps)
        self.schedule()

    def orient(self, view):
        self.angle, self.elevation = {"Iso": (-.52, .60), "XY": (0, math.pi / 2),
                                      "XZ": (0, 0), "YZ": (math.pi / 2, 0)}[view]
        self.fit()

    def schedule(self, _event=None):
        if self.job is None:
            self.job = self.after(16, self.redraw)

    def _begin(self, event):
        self.press = self.drag = event.x, event.y

    def _orbit(self, event):
        dx, dy = event.x - self.drag[0], event.y - self.drag[1]
        self.angle += dx * .012
        self.elevation = max(-math.pi / 2, min(math.pi / 2, self.elevation + dy * .012))
        self.drag = event.x, event.y
        self.schedule()

    def _pan(self, event):
        self.camera.pan(event.x - self.drag[0], event.y - self.drag[1])
        self.drag = event.x, event.y
        self.schedule()

    def _zoom(self, event):
        centre = self.winfo_width() / 2, self.winfo_height() / 2
        self.camera.zoom(event.x, event.y, centre, wheel_steps(event))
        self.schedule()

    def at(self, x, y):
        if self.labels:
            width, height, labels = self.labels
            if 0 <= x < width and 0 <= y < height:
                return labels[y * width + x] - 1
        hits = self.find_overlapping(x, y, x, y)
        return next((int(tag[5:]) for item in reversed(hits) for tag in self.gettags(item) if tag.startswith("cell:")), -1)

    def _end(self, event):
        if self.picked and self.press and math.dist(self.press, (event.x, event.y)) < 5:
            index = self.at(event.x, event.y)
            if index >= 0:
                self.picked(index, event)

    def _hover(self, event):
        if self.moved:
            self.moved(self.at(event.x, event.y))

    def redraw(self):
        self.job = None
        self.delete("all")
        self.labels = None
        bg, fg = ("#151B1A", "#DCE5DD") if self.dark else ("#F5F5EF", "#293B30")
        self.configure(background=bg)
        width, height = self.winfo_width(), self.winfo_height()
        if (self.polylines or (self.surface and self.surface.triangles)) and min(width, height) > 8:
            low, high = self.bounds
            cx, cy, cz = ((a + b) / 2 for a, b in zip(low, high))
            a, b = math.cos(self.angle), math.sin(self.angle)
            c, d = math.cos(self.elevation), math.sin(self.elevation)
            scale = self.camera.scale * .83 * min(width, height) / math.dist(low, high)
            ox, oy = self.camera.offset
            ox, oy = width / 2 + ox, height / 2 + oy
            def project(point):
                x, y, z = point
                x, y, z = (x-cx)*scale, (y-cy)*scale, (z-cz)*scale
                q = -b*x + a*y
                return ox + a*x + b*y, oy - q*d - z*c, z*d - q*c

            projected = [project(p) for p in self.surface.points] if self.surface else []
            if self.polylines:
                for axis, color in enumerate(("#efa676", "#89c48e", "#7bb6d9")):
                    high_axis = tuple(high[k] if k == axis else low[k] for k in range(3))
                    self.create_line(*project(low)[:2], *project(high_axis)[:2], fill=color, arrow="last")
                    self.create_text(*project(high_axis)[:2], text="XYZ"[axis], anchor="s", fill=color)
                for path in self.polylines:
                    self.create_line(*(v for p in path for v in project(p)[:2]),
                                     fill="#82bd91" if self.dark else "#347643", width=2, arrow="last")
            elif _draw:
                values = array("d", (v for point in projected for v in point))
                xy = (ct.c_double * len(values)).from_buffer(values)
                pixels = ct.create_string_buffer(bytes.fromhex(bg[1:]) * (width * height))
                labels = (ct.c_uint32 * (width * height))()
                faces, ids = self.surface.native
                if _draw(xy, faces, len(self.surface.labels), self.colors, ids, pixels, labels,
                         width, height, int(self.wire and not self.surface.outlines) + 2 * int(self.shaded)):
                    ppm = f"P6\n{width} {height}\n255\n".encode("ascii") + pixels.raw[:-1]
                    self.image = tk.PhotoImage(data=ppm, format="PPM", master=self)
                    self.create_image(0, 0, image=self.image, anchor="nw")
                    self.labels = width, height, labels
            else:
                rows = zip(self.surface.triangles, self.surface.labels)
                for face, group in sorted(rows, key=lambda row: sum(projected[i][2] for i in row[0])):
                    self.create_polygon(*(v for i in face for v in projected[i][:2]),
                                        fill="#" + self.colors[3 * group:3 * group + 3].hex(),
                                        outline=bg if self.wire and not self.surface.outlines else "",
                                        tags=f"cell:{group}")
            if self.surface and self.wire:
                for start, end in self.surface.outlines:
                    self.create_line(*project(start)[:2], *project(end)[:2], fill="#364b44")
        self.create_text(12, 12, text=self.caption, anchor="nw", fill=fg)
        if self.legend and min(width, height) > 100:
            palette, low, high, unit = self.legend
            for i in range(32):
                y = 46 + i * (height - 99) / 32
                color = palette[128 if low == high else 255 - i * 8]
                self.create_rectangle(width - 55, y, width - 43, y + (height - 99) / 32 + 1,
                                      fill="#" + color.hex(), outline="")
            self.create_text(width - 60, 28, text=unit, anchor="nw", fill=fg)
            self.create_text(width - 58, 46, text=f"{high:.4g}", anchor="ne", fill=fg)
            self.create_text(width - 58, height - 53, text=f"{low:.4g}", anchor="se", fill=fg)
        self.create_text(12, height - 9, text="Arraste: girar  ·  Botão direito: mover  ·  Roda: zoom",
                         anchor="sw", fill=fg)
