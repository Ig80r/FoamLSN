"""Interactive depth-buffered surfaces and cell-data sections."""

import ctypes as ct
import math
from .stream_periodic import advance
from .result_style import Style, arrows, legend
import time
from .frontend import LIGHT_CANVAS, widgets as tk
from array import array
from collections import defaultdict, OrderedDict
from dataclasses import dataclass
from functools import cached_property
from itertools import pairwise
from itertools import product
from pathlib import Path

from .field_data import read_topology
from .navigation import Camera, wheel_steps
from .native import renderer
from .gpu_view import try_gpu
from .section_mesh import patches, signed_area, split_cell, turn


def _load():
    try:
        draw = renderer().draw_volume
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


def rasterize_surface(surface, projected, width, height, colors, background, *, wire=False, shaded=True):
    if _draw is None:
        return None
    values = array("d", (v for point in projected for v in point))
    xy = (ct.c_double * len(values)).from_buffer(values)
    pixels = ct.create_string_buffer(background * (width*height))
    labels = (ct.c_uint32 * (width*height))()
    faces, ids = surface.native
    if not _draw(xy, faces, len(surface.labels), colors, ids, pixels, labels,
                 width, height, int(wire)+2*int(shaded)):
        return None
    return f"P6\n{width} {height}\n255\n".encode("ascii") + pixels.raw[:-1], labels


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
        used = sorted({i for face in triangles for i in face})
        mapping = {old:new for new,old in enumerate(used)}
        return Surface(tuple(self.points[i] for i in used),
                       tuple(tuple(mapping[i] for i in face) for face in triangles),tuple(labels))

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

    @cached_property
    def fast_slicer(self):
        from .native_cuts import TetSlicer
        return TetSlicer.build(self)

    def slice(self, axis, fraction):
        if axis not in (0,1,2) or not math.isfinite(fraction) or not 0<=fraction<=1:
            raise ValueError("Plano de corte inválido.")
        if not hasattr(self,"_slice_cache"):self._slice_cache=OrderedDict()
        key=axis,float(fraction)
        if key not in self._slice_cache:
            result=self.fast_slicer.slice(axis,fraction) if self.fast_slicer else self._slice_generic(axis,fraction)
            self._slice_cache[key]=result
            if len(self._slice_cache)>4:self._slice_cache.popitem(last=False)
        self._slice_cache.move_to_end(key)
        return self._slice_cache[key]

    def _slice_generic(self, axis, fraction):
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

    def streamlines(self, vectors, fraction, planes=()):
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
                mid = tuple(p + v*step/2 for p, v in zip(start, initial))
                middle = direction(advance(start,mid,planes)[0] if planes else mid)
                if not middle:
                    break
                end = tuple(p + v*step for p, v in zip(start, middle))
                if planes:
                    end, crossings = advance(start,end,planes)
                    for exit_point,entry in crossings:
                        if math.dist(line[-1],exit_point)>step*1e-7:
                            line.append(exit_point)
                        if len(line)>1:
                            paths.append(line)
                        line = [entry]
                if not direction(end):
                    break
                line.append(end)
            if len(line) > 1:
                paths.append(line)
        return tuple(paths)


def draw_particle(canvas, x, y, radius, color="#ffb14a"):
    canvas.create_oval(x - radius, y - radius, x + radius, y + radius,
                       fill=color, outline="#29241a", tags="particle")
    canvas.create_oval(x - .5 * radius, y - .6 * radius, x, y - .1 * radius,
                       fill="#ffe5a1", outline="", tags="particle-highlight")


class VolumeView(tk.Canvas):
    def __init__(self, parent, picked=None, moved=None):
        super().__init__(parent, highlightthickness=0, height=270)
        self.style_options = Style()
        self.volume_cloud = False
        self._empty_surface = Surface((),(),())
        self.glyph_data = ()
        self.glyph_mapping = {}
        self.glyph_notice = ""
        self.dark = True
        self.surface = None
        self.bounds = None
        self.colors = b""
        self.wire = False
        self.shaded = True
        self.camera = Camera()
        self.angle, self.elevation = -.52, .60
        self.drag = self.press = None
        self.image = self.labels = None
        self.job = None
        self._last_frame=0.0
        self.interacting = False
        self.settle_job = None
        self.hover_job = None
        self.picked, self.moved = picked, moved
        self.caption = ""
        self.legend = None
        self.polylines = ()
        self.markers = ()
        self.marker_radius = 0.0
        self.markers_only = False
        self.context_lines = ()
        self.bind("<Configure>", self.schedule)
        self.bind("<Map>", self.schedule)
        self.bind("<Destroy>", self._cancel_pending)
        self.bind("<ButtonPress-1>", self._begin)
        self.bind("<B1-Motion>", self._orbit)
        self.bind("<ButtonRelease-1>", self._end)
        self.bind("<Motion>", self._hover)
        for button in (2, 3):
            self.bind(f"<ButtonPress-{button}>", self._begin)
            self.bind(f"<B{button}-Motion>", self._pan)
            self.bind(f"<ButtonRelease-{button}>", self._end)
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind(event, self._zoom)

    def _cancel_pending(self, event):
        if event.widget is self:
            for name in ("job", "settle_job", "hover_job"):
                job = getattr(self,name,None)
                if job is not None:
                    self.after_cancel(job)
                    setattr(self,name,None)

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
        if not self.winfo_ismapped():
            return
        if self.job is None:
            delay=max(0,round(16-(time.perf_counter()-self._last_frame)*1000))
            self.job = self.after(delay,self.redraw)

    def _begin(self, event):
        self.focus_set()
        self.press = self.drag = event.x, event.y

    def _orbit(self, event):
        if event.state & 1:
            return self._pan(event)
        if self.drag is None:
            self._begin(event)
            return
        self.interacting = True
        dx, dy = event.x - self.drag[0], event.y - self.drag[1]
        self.angle += dx * .012
        self.elevation = max(-math.pi / 2, min(math.pi / 2, self.elevation + dy * .012))
        self.drag = event.x, event.y
        self.schedule()

    def _pan(self, event):
        if self.drag is None:
            self._begin(event)
            return
        self.interacting = True
        self.camera.pan(event.x - self.drag[0], event.y - self.drag[1])
        self.drag = event.x, event.y
        self.schedule()

    def _zoom(self, event):
        self.interacting = True
        if self.settle_job is not None:
            self.after_cancel(self.settle_job)
        self.settle_job = self.after(140, self._settled)
        centre = self.winfo_width() / 2, self.winfo_height() / 2
        self.camera.zoom(event.x, event.y, centre, wheel_steps(event))
        self.schedule()

    def _settled(self):
        self.settle_job = None
        self.interacting = False
        self.schedule()

    def at(self, x, y):
        gpu=getattr(self,"gpu",None)
        if gpu and gpu.frame.winfo_ismapped():
            return gpu.pick(x,y)
        if self.labels:
            width, height, labels = self.labels
            if 0 <= x < width and 0 <= y < height:
                return labels[y * width + x] - 1
        hits = self.find_overlapping(x, y, x, y)
        return next((int(tag[5:]) for item in reversed(hits) for tag in self.gettags(item) if tag.startswith("cell:")), -1)

    def _end(self, event):
        self.interacting = False
        self.drag = None
        self.schedule()
        if self.picked and self.press and math.dist(self.press, (event.x, event.y)) < 5:
            index = self.at(event.x, event.y)
            if index >= 0:
                self.picked(index, event)

    def _hover(self, event):
        if not self.moved:
            return
        if getattr(self,"gpu",None):
            if event.state & 0x700 or self.interacting:
                return
            if self.hover_job is not None:
                self.after_cancel(self.hover_job)
            x,y=event.x,event.y
            def inspect():
                self.hover_job=None
                self.moved(self.at(x,y))
            self.hover_job=self.after(90,inspect)
        else:
            self.moved(self.at(event.x,event.y))

    def redraw(self):
        if self.job is not None:
            self.after_cancel(self.job)
        self.job = None
        if not self.winfo_ismapped():
            return
        self._last_frame=time.perf_counter()
        self.delete("all")
        self.labels = None
        bg, fg = ("#151B1A", "#DCE5DD") if self.dark else (LIGHT_CANVAS, "#293B30")
        style = self.style_options
        bg, fg, _ = style.theme(bg, fg, "")
        self.configure(background=bg)
        width, height = self.winfo_width(), self.winfo_height()
        active_gpu=None
        if getattr(self,"gpu",None) and (self.markers_only or self.polylines or not self.surface or not self.surface.triangles):
            self.gpu.hide()
        if self.bounds and (self.markers_only or self.polylines or (self.surface and self.surface.triangles)) and min(width, height) > 8:
            low, high = self.bounds
            cx, cy, cz = ((a + b) / 2 for a, b in zip(low, high))
            a, b = math.cos(self.angle), math.sin(self.angle)
            c, d = math.cos(self.elevation), math.sin(self.elevation)
            corners = [(x-cx, y-cy, z-cz) for x in (low[0], high[0])
                       for y in (low[1], high[1]) for z in (low[2], high[2])]
            ranges = [(a*x+b*y, (-b*x+a*y)*d+z*c) for x, y, z in corners]
            px, py = zip(*ranges)
            scale = self.camera.scale * min(max(1, width-110)/max(1e-12, max(px)-min(px)),
                                           max(1, height-100)/max(1e-12, max(py)-min(py)))
            ox, oy = self.camera.offset
            ox, oy = width / 2 + ox, height / 2 + oy
            def project(point):
                x, y, z = point
                x, y, z = (x-cx)*scale, (y-cy)*scale, (z-cz)*scale
                q = -b*x + a*y
                return ox + a*x + b*y, oy - q*d - z*c, z*d - q*c

            gpu=try_gpu(self) if not self.polylines and not self.markers_only else None
            if gpu:
                active_gpu=gpu
                gpu.render(self._empty_surface if self.volume_cloud else self.surface,self.colors,width,height,self.bounds,self.angle,self.elevation,
                           scale,(ox,oy),bytes.fromhex(bg[1:]),
                           wire=self.wire and not self.surface.outlines,shaded=self.shaded)
            projected = [project(p) for p in self.surface.points] if self.surface and not gpu and not (self.markers_only or self.volume_cloud) else []
            if self.markers_only or self.volume_cloud:
                for corner in product(*zip(low, high)):
                    for axis in range(3):
                        if corner[axis] == low[axis]:
                            end = tuple(high[i] if i == axis else corner[i] for i in range(3))
                            self.create_line(*project(corner)[:2], *project(end)[:2], fill="#75897c")
            elif self.polylines:
                for axis, color in enumerate(("#efa676", "#89c48e", "#7bb6d9")):
                    high_axis = tuple(high[k] if k == axis else low[k] for k in range(3))
                    self.create_line(*project(low)[:2], *project(high_axis)[:2], fill=color, arrow="last")
                    self.create_text(*project(high_axis)[:2], text="XYZ"[axis], anchor="s", fill=color)
                for path in self.polylines:
                    self.create_line(*(v for p in path for v in project(p)[:2]),
                                     fill=style.line, width=style.thickness, arrow="last")
            elif gpu:
                pass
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
                # Bound the Tk fallback: drawing one item per triangle is expensive.
                limit = 1600 if self.interacting else 8000
                step = max(1, math.ceil(len(self.surface.triangles) / limit))
                rows = zip(self.surface.triangles[::step], self.surface.labels[::step])
                for face, group in sorted(rows, key=lambda row: sum(projected[i][2] for i in row[0])):
                    color = self.colors[3 * group:3 * group + 3]
                    if self.shaded:
                        p, q, r = (projected[i] for i in face)
                        u, v = tuple(b-a for a, b in zip(p, q)), tuple(b-a for a, b in zip(p, r))
                        normal = tuple(u[(k+1)%3]*v[(k+2)%3]-u[(k+2)%3]*v[(k+1)%3] for k in range(3))
                        intensity = .48 + .52 * abs(normal[2]) / max(1e-30, math.hypot(*normal))
                        color = bytes(int(c*intensity) for c in color)
                    self.create_polygon(*(v for i in face for v in projected[i][:2]),
                                        fill="#" + color.hex(),
                                        outline=bg if self.wire and not self.surface.outlines else "",
                                        tags=f"cell:{group}")
            if self.surface and self.wire and not active_gpu and not (self.markers_only or self.volume_cloud):
                for start, end in self.surface.outlines:
                    self.create_line(*project(start)[:2], *project(end)[:2], fill="#364b44")
            if not active_gpu and self.context_lines and self.surface and self.surface.triangles:
                for start,end in self.context_lines:
                    self.create_line(*project(start)[:2],*project(end)[:2],fill="#678b72",width=1)
            if active_gpu:
                active_gpu.world_lines(((self.surface.outlines if self.wire and not self.volume_cloud else (),"#364b44",1),
                                        (self.context_lines,"#678b72",1)))
            if self.glyph_data:
                rows = ((*project(p)[:2], a*u+b*v, -((-b*u+a*v)*d+w*c), speed, value)
                        for p,(u,v,w),speed,value in self.glyph_data)
                arrows(self, rows, style, (0,0,width,height), (*self.legend[:3], self.glyph_peak), active_gpu, fg, self.glyph_mapping)
            radius = max(3.5, self.marker_radius * scale)
            for x, y, _ in sorted((project(point) for point in self.markers), key=lambda point: point[2]):
                if -radius <= x <= width + radius and -radius <= y <= height + radius:
                    draw_particle(self, x, y, radius, style.particle)
        if style.title:
            self.create_text(12, 12, text=self.caption, anchor="nw", fill=fg)
        if self.glyph_notice:
            self.create_text(12, 50, text=self.glyph_notice, anchor="nw", fill=fg)
        if self.legend and min(width, height) > 100:
            legend(self, style, *self.legend, fg, volume=True)
        if self.bounds and style.axes and min(width, height) > 100:
            a, b = math.cos(self.angle), math.sin(self.angle)
            c, d = math.cos(self.elevation), math.sin(self.elevation)
            origin = width-59, height-59
            for label, (x, y, z), color in (("X", (1,0,0), "#eda56b"), ("Y", (0,1,0), "#82bd91"), ("Z", (0,0,1), "#7bb6d9")):
                end = origin[0]+32*(a*x+b*y), origin[1]-32*((-b*x+a*y)*d+z*c)
                self.create_line(*origin, *end, fill=color, width=2, arrow="last")
                self.create_text(end[0], end[1]-7, text=label, fill=color)
        if not getattr(self, "exporting", False) and style.position != "Inferior":
            self.create_text(12, height - 9, text=("Prévia simplificada · " if not _draw and self.surface and len(self.surface.triangles) > 8000 else "") + "Arraste: girar  ·  Botão direito: mover  ·  Roda: zoom",
                         anchor="sw", fill=fg)
        if active_gpu:
            active_gpu.present()
