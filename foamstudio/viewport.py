"""Interactive preview derived from the dimensions and requested resolution."""

import math
import time
from .frontend import LIGHT_CANVAS, widgets as tk, WidgetError
from dataclasses import replace
from functools import lru_cache
from itertools import pairwise
from types import SimpleNamespace

from .loading import drawing_objects, read_data
from .field_data import FittedMesh
from .geometry import Solid
from .local_refine import cells_near_walls
from .manipulation import axis_direction, axis_extent, resize_axis
from .navigation import Camera, drag_translation, wheel_steps
from .ogrid import preview_lines
from .paths import flatten, split_curve
from .project import Box
from .raster import PlanarRaster
from .surfaces import section, triangles
from .volume_view import Surface, rasterize_surface
from .gpu_view import Instances, try_gpu
from .periodic_geometry import box_axes, clip_polygon, clip_segment, image_rows, planar_pieces, solid_images


@lru_cache(maxsize=1024)
def _local_triangles(kind, a, b, c, angle, vertices, planar_depth, samples):
    origin = Solid(kind, "preview", 0.0, 0.0, 0.0, a, b, c, vertices, (), angle)
    box = Box(1.0, 1.0, planar_depth if planar_depth is not None else 1.0, planar_depth is not None)
    return tuple(triangles(origin, box, samples=samples, stacks=samples // 2))


@lru_cache(maxsize=2048)
def preview_triangles(solid, geometry, clip_bounds=None, samples=32):
    planar_depth = geometry.depth if geometry.planar else None
    local = _local_triangles(solid.kind, solid.a, solid.b, solid.c, solid.angle, solid.vertices, planar_depth, samples)
    dx, dy, dz = solid.x, solid.y, 0.0 if geometry.planar else solid.z
    if dx or dy or dz:
        translated = tuple(
            tuple((px + dx, py + dy, pz + dz) for px, py, pz in triangle)
            for triangle in local
        )
    else:
        translated = local
    if clip_bounds is None:
        return translated
    clip_lo, clip_hi = clip_bounds
    low, high = solid.bounds(geometry)
    if all(lo >= clo and hi <= chi for lo, hi, clo, chi in zip(low, high, clip_lo, clip_hi)):
        return translated
    result = []
    for triangle in translated:
        path = clip_polygon(triangle, clip_lo, clip_hi)
        result.extend((path[0], path[i], path[i + 1]) for i in range(1, len(path) - 1)
                      if math.dist(path[0], path[i]) > 1e-14 and math.dist(path[i], path[i + 1]) > 1e-14)
    return tuple(result)


@lru_cache(maxsize=4)
def preview_instances(indexed, geometry, hidden, clip_bounds):
    rows = []
    for index, (solid, _) in indexed:
        if index in hidden:
            continue
        if clip_bounds:
            low, high = solid.bounds(geometry)
            if any(a < x or b > y for a,b,x,y in zip(low, high, *clip_bounds)):
                rows.append((preview_triangles(solid, geometry, clip_bounds), (0,0,0), index))
                continue
        local = _local_triangles(solid.kind, solid.a, solid.b, solid.c, solid.angle, solid.vertices, None, 32)
        rows.append((local, (solid.x, solid.y, solid.z), index))
    return Instances(tuple(rows))


@lru_cache(maxsize=4)
def preview_surface(shapes, geometry, hidden, clip_bounds=None, samples=32):
    points, faces, labels, indices = [], [], [], {}
    for index, shape in enumerate(shapes):
        if index in hidden:
            continue
        for triangle in preview_triangles(shape, geometry, clip_bounds, samples):
            face = []
            for point in triangle:
                idx = indices.get(point)
                if idx is None:
                    idx = len(points)
                    indices[point] = idx
                    points.append(point)
                face.append(idx)
            faces.append(tuple(face))
            labels.append(index)
    return Surface(tuple(points), tuple(faces), tuple(labels))


@lru_cache(maxsize=16)
def _cached_refine_cells(geometry, mesh, meshing_solids, _profile):
    nx, ny = mesh.nx, mesh.ny
    dx, dy = geometry.length / nx, geometry.height / ny
    cells = [(i * dx, j * dy, (i + 1) * dx, (j + 1) * dy) for j in range(ny) for i in range(nx)]
    key_project = SimpleNamespace(geometry=geometry, mesh=mesh, meshing_solids=meshing_solids)
    return tuple(cells[label] for label in cells_near_walls(key_project, cells))


EMPTY_SURFACE=Surface((),(),())


def _mesh_preview(path):
    mesh = FittedMesh.load(path)
    lines = tuple(sorted({
        tuple(sorted(edge)) for polygon in mesh.polygons for edge in pairwise(polygon + polygon[:1])
    }))
    return mesh.count, lines, PlanarRaster.build(lines)


class Viewport(tk.Canvas):
    def __init__(self, parent, show_grid=True, on_select=None, on_transform=None, on_release=None):
        super().__init__(parent, highlightthickness=0, height=300)
        self.project = None
        self.scene_shapes = None
        self.scene_bounds = None
        self.scene_wire = set()
        self.context_edges = ()
        self.mesh_path = None
        self.fitted_lines = ()
        self.fitted_count = 0
        self.raster = None
        self.image = None
        self.show_grid = show_grid
        self.dark = True
        self.angle = 0.60
        self.elevation = 0.38
        self.drag = (0, 0)
        self.camera = Camera()
        self.selected_solid = None
        self.on_select, self.on_transform, self.on_release = on_select, on_transform, on_release
        self.manipulation_enabled = False
        self.objects = {}
        self.object_hits = []
        self.scene_periodic = frozenset()
        self.handle = None
        self.rotation_handle = None
        self.axis_handles = {}
        self.render_job = None
        self._last_frame=0.0
        self.transform = None
        self.move_plane = "view"
        self.display_mode = "shaded"
        self.show_axes = True
        self.draft = None
        self.draft_tool = "pen"
        self.draft_drag = None
        self.planar_origin = None
        self.project_point = None
        self.pan_pending = False
        self.zoom_job = None
        self.bind("<Configure>", self.schedule)
        self.bind("<Map>", self.schedule)
        self.bind("<Destroy>", self._cancel_pending)
        self.bind("<ButtonPress-1>", self._begin)
        self.bind("<B1-Motion>", self._orbit)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Delete>", lambda _: self._draft_command("remove_node"))
        self.bind("<Control-z>", self._undo_draft_key)
        for button in (2, 3):
            self.bind(f"<ButtonPress-{button}>", self._remember)
            self.bind(f"<B{button}-Motion>", self._pan)
            self.bind(f"<ButtonRelease-{button}>", self._release)
        for action in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind(action, self._zoom)

    def _cancel_pending(self, event):
        if event.widget is self:
            root = self._root()
            for name in ("render_job", "zoom_job"):
                job = getattr(self, name, None)
                if job is not None:
                    try:
                        root.after_cancel(job)
                    except WidgetError:
                        pass
                    setattr(self, name, None)

    def schedule(self, _event=None):
        if self.winfo_ismapped() and self.render_job is None:
            delay=max(0,round(16-(time.perf_counter()-self._last_frame)*1000))
            self.render_job=self._root().after(delay,self.redraw)

    def fit(self, _event=None):
        self.camera.reset()
        self.redraw()

    def set_mesh_result(self, path):
        if path != self.mesh_path:
            self.mesh_path = path
            self.fitted_lines = ()
            self.fitted_count = 0
            self.raster = None
            if path:
                self.fitted_count, self.fitted_lines, self.raster = read_data(
                    self, "Preparando malha 2D", _mesh_preview, path)
        self.redraw()

    def _zoom(self, event):
        centre = self.winfo_width() / 2, self.winfo_height() / 2
        self.camera.zoom(event.x, event.y, centre, wheel_steps(event))
        if self.zoom_job is None:
            self.zoom_job = self._root().after(16, self.redraw)

    def zoom_center(self, steps):
        centre = self.winfo_width() / 2, self.winfo_height() / 2
        self.camera.zoom(*centre, centre, steps)
        self.redraw()

    def orient(self, view):
        self.angle, self.elevation = {"Iso": (.60, .38), "XY": (0, math.pi / 2),
                                      "XZ": (0, 0), "YZ": (math.pi / 2, 0)}[view]
        self.fit()

    def _pan(self, event):
        dx, dy = event.x - self.drag[0], event.y - self.drag[1]
        self.camera.pan(dx, dy)
        self._remember(event)
        if (self.show_grid or (self.project and self.project.geometry.planar)) and not getattr(self,"gpu",None):
            self.move("scene", dx, dy)
            self.pan_pending = True
        else:
            self.schedule()

    def _remember(self, event):
        self.drag = event.x, event.y

    def _begin(self, event):
        self.focus_set()
        self._remember(event)
        self.transform = None
        if self.draft is not None and self.planar_origin is not None:
            self.focus_set()
            self._begin_draft(self._draft_point(event))
            self.redraw()
            return
        if not (self.manipulation_enabled and self.project):
            return
        index = self.selected_solid
        resize = self.handle is not None and math.dist(self.drag, self.handle) <= 11
        rotate = self.rotation_handle is not None and math.dist(self.drag, self.rotation_handle) <= 12
        axis = next((a for a, (point, _) in self.axis_handles.items() if math.dist(self.drag, point) <= 11), None)
        hit = None
        if not (resize or rotate or axis is not None):
            picked = -1
            if not self.project.geometry.planar:
                gpu = getattr(self, "gpu", None)
                if gpu and gpu.visible and gpu.pick_list:
                    picked = gpu.pick(self.drag[0], self.drag[1])
                elif getattr(self, "_raster_labels", None) is not None:
                    px, py = int(self.drag[0]), int(self.drag[1])
                    rw, rh = self.winfo_width(), self.winfo_height()
                    if 0 <= px < rw and 0 <= py < rh:
                        picked = int(self._raster_labels[py * rw + px]) - 1
            if picked >= 0:
                index = picked
            else:
                hits = [row for row in reversed(self.object_hits) if inside(self.drag, row[1])]
                def hit_order(i):
                    shape = self.shape_at(i)
                    depth = (shape.z*math.sin(self.elevation) -
                             (shape.y*math.cos(self.angle)-shape.x*math.sin(self.angle))*math.cos(self.elevation))
                    return i in self.scene_wire, -depth
                hit = min(hits, key=lambda row:hit_order(row[0]), default=None)
                index = hit[0] if hit else None
        self.on_select(index)
        if index is not None:
            solid = self.shape_at(index)
            centre=hit[2] if not (resize or rotate or axis is not None) and hit else self.objects[index][1]
            self.transform = (index, solid, centre, resize, bool(getattr(event, "state", 0) & 1), rotate, axis)

    def shape_at(self,index):
        if self.scene_shapes is not None:
            return self.scene_shapes[index][0]
        if index<len(self.project.solids):
            return self.project.solids[index]
        return self.project.refinement_regions[index-len(self.project.solids)].shape

    def _release(self, _event):
        self.draft_drag = None
        if self.pan_pending:
            self.redraw()
        if self.transform is not None:
            self.transform = None
            self.on_release()

    def _orbit(self, event):
        if self.draft is not None:
            if self.planar_origin is not None and self.draft_drag is not None:
                kind, target = self.draft_drag
                x, y = self._draft_point(event)
                if kind == "node":
                    self.draft.move_node(target, (x, y))
                elif kind == "move":
                    self.draft.translate(x - target[0], y - target[1])
                    self.draft_drag = "move", (x, y)
                else:
                    edge = self.draft.edge
                    handles = list(self.draft.handles[edge])
                    handles[target] = (x, y)
                    self.draft.handles[edge] = tuple(handles)
                self.redraw()
            return
        if self.transform is not None:
            index, solid, centre, resize, shift, rotate, axis = self.transform
            x, y = event.x, event.y
            if axis is not None:
                _, vector = self.axis_handles[axis]
                length = math.hypot(*vector)
                delta = ((x-self.drag[0])*vector[0] + (y-self.drag[1])*vector[1]) / max(1e-12, length*length)
                candidate = resize_axis(solid, axis, delta)
            elif rotate:
                current = math.atan2(centre[1] - y, x - centre[0])
                initial = math.atan2(centre[1] - self.drag[1], self.drag[0] - centre[0])
                angle = solid.angle + math.degrees(current - initial)
                if shift:
                    angle = round(angle / 15) * 15
                candidate = replace(solid, angle=angle)
            elif resize:
                factor = max(0.05, math.dist((x, y), centre) / max(1, math.dist(self.drag, centre)))
                candidate = replace(solid, a=solid.a * factor, b=solid.b * factor,
                                    c=solid.c if self.project.geometry.planar else solid.c * factor)
            elif shift and not self.project.geometry.planar:
                scale = self.projection[0] * max(.15, abs(math.cos(self.elevation)))
                candidate = replace(solid, z=solid.z + (self.drag[1] - y) / scale)
            else:
                planar = self.project.geometry.planar
                angle, elevation = (0, math.pi / 2) if planar else (self.angle, self.elevation)
                dx, dy, dz = drag_translation(x - self.drag[0], self.drag[1] - y,
                                               self.projection[0], angle, elevation,
                                               "XY" if planar else self.move_plane)
                candidate = replace(solid, x=solid.x + dx, y=solid.y + dy, z=solid.z + dz)
            self.on_transform(index, candidate)
            return
        if self.project and not self.project.geometry.planar:
            self.angle += (event.x - self.drag[0]) * 0.012
            self.elevation = max(-1.4, min(1.4, self.elevation + (event.y - self.drag[1]) * 0.012))
            self.drag = event.x, event.y
            self.schedule()
        elif self.project:
            self._pan(event)

    def _undo_draft_key(self,_event=None):
        if self.draft is not None:
            self._draft_command("undo")
            return "break"
        return None

    def _draft_point(self, event):
        x, y = self.planar_origin
        scale = self.projection[0]
        return (event.x - x) / scale, (y - event.y) / scale

    def _draft_command(self, method):
        if self.draft is not None:
            getattr(self.draft, method)()
            self.redraw()
            return "break"

    def _begin_draft(self, point):
        draft = self.draft
        tolerance = 8 / self.projection[0]
        self.draft_drag = None
        if self.draft_tool == "move":
            draft.remember()
            self.draft_drag = "move", point
            return
        if self.draft_tool == "curve" and draft.edge is not None:
            pair = draft.handles[draft.edge]
            if pair:
                control = next((i for i, p in enumerate(pair) if math.dist(p, point) <= tolerance), None)
                if control is not None:
                    draft.remember()
                    self.draft_drag = "handle", control
                    return
        node = next((i for i, value in enumerate(draft.points) if math.dist(value, point) <= tolerance), None)
        if node is not None:
            draft.remember()
            draft.node, draft.edge = node, None
            if self.draft_tool == "pen" and node == 0 and len(draft.points) >= 3:
                draft.closed = True
            else:
                self.draft_drag = "node", node
            return
        if self.draft_tool == "pen" and not draft.closed:
            draft.remember()
            draft.append(point)
            self.draft_drag = "node", draft.node
            return
        segment = draft.edge_at(point, tolerance)
        if segment is None:
            draft.node = draft.edge = None
            return
        edge, parameter = segment
        if self.draft_tool == "curve":
            if draft.handles[edge] is None:
                draft.remember()
            draft.curve(edge)
        elif self.draft_tool == "node" and 1e-5 < parameter < 1 - 1e-5:
            draft.remember()
            self.draft_drag = "node", draft.insert(edge, parameter)

    def redraw(self, event=None):
        if self.render_job is not None:
            try:
                self._root().after_cancel(self.render_job)
            except WidgetError:
                pass
            self.render_job = None
        if not self.winfo_ismapped():
            return
        self._last_frame=time.perf_counter()
        if self.zoom_job is not None:
            try:
                self._root().after_cancel(self.zoom_job)
            except WidgetError:
                pass
            self.zoom_job = None
        self.pan_pending = False
        self.project_point = None
        self._raster_labels = None
        self._active_gpu = None
        background, border, grid, foreground = (
            ("#151B1A", "#82BD91", "#33463c", "#DCE5DD") if self.dark else
            (LIGHT_CANVAS, "#3D8050", "#bfd2c1", "#293B30")
        )
        self.configure(background=background)
        self.delete("all")
        self.objects.clear()
        self.object_hits.clear()
        active_gpu=None
        if getattr(self,"gpu",None) and not self.project:
            self.gpu.hide()
        self.handle = self.rotation_handle = None
        self.axis_handles = {}
        width, height = self.winfo_width(), self.winfo_height()
        method = self.project.mesh.method if self.show_grid and self.project else None
        local = method in ("local", "snappy2d")
        fitted = method == "ogrid"
        gmsh = method == "gmsh"
        generated = (fitted or local or gmsh) and self.fitted_lines
        caption = {"local": "REFINO LOCAL 2D", "snappy2d": "SNAPPY · SEÇÃO 2D", "gmsh": "GMSH 2D"}.get(method, "O-GRID 2D")
        heading = (f"{caption} · MALHA GERADA" if generated else f"{caption} · PRÉVIA"
                   if fitted or local or gmsh else "PRÉVIA DO DOMÍNIO")
        if self.scene_shapes is not None:
            heading = "MONTAGEM 2D" if self.project and self.project.geometry.planar else "MONTAGEM 3D"
        self.create_text(18, 18, text=heading, anchor="nw", fill=foreground,
                         font=("Segoe UI", 10, "bold"), tags="hud")
        if self.project is None:
            self.create_text(width / 2, height / 2, text="Crie ou abra um projeto.", fill=foreground)
            return
        project = self.project
        geometry = project.geometry
        lx, ly, lz = geometry.length, geometry.height, geometry.depth
        angle, elevation = (0, math.pi / 2) if geometry.planar else (self.angle, self.elevation)
        azimuth_cos, azimuth_sin = math.cos(angle), math.sin(angle)
        elevation_cos, elevation_sin = math.cos(elevation), math.sin(elevation)
        maximum = max(lx, ly) if geometry.planar else max(lx, ly, lz)
        lx, ly, lz = lx / maximum, ly / maximum, (0 if geometry.planar else lz / maximum)

        def rotate(point):
            x, y, z = point
            return (
                x * azimuth_cos + y * azimuth_sin,
                (y * azimuth_cos - x * azimuth_sin) * elevation_sin + z * elevation_cos,
            )

        corners = [rotate((x, y, z)) for x in (0, lx) for y in (0, ly) for z in (0, lz)]
        if self.scene_bounds:
            if geometry.planar:
                x0, y0, x1, y1 = self.scene_bounds
                z0 = z1 = 0
            else:
                (x0, y0, z0), (x1, y1, z1) = self.scene_bounds
            corners = [rotate((x / maximum, y / maximum, z / maximum))
                       for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
        xs, ys = zip(*corners)
        xrange, yrange = max(xs) - min(xs), max(ys) - min(ys)
        cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
        scale = self.camera.scale * min(max(1, width - 100) / max(xrange, 0.05),
                                        max(1, height - 108) / max(yrange, 0.05))
        self.projection = scale / maximum, azimuth_cos, azimuth_sin, elevation_sin
        offset_x, offset_y = self.camera.offset

        def screen(point):
            x, y = rotate(point)
            return width / 2 + offset_x + (x - cx) * scale, height / 2 + offset_y - (y - cy) * scale

        self.planar_origin = screen((0, 0, 0)) if geometry.planar else None
        unit = self.projection[0]
        ox, oy = screen((0, 0, 0))
        if geometry.planar:
            self.project_point = lambda p: (ox + p[0] * unit, oy - p[1] * unit)
            camera = (ox, oy, unit)
            if getattr(self, "_planar_camera", None) != camera:
                self._planar_camera = camera
                self._planar_paths = {}
            current_paths = {}
            # Cache world contours independently of pan/zoom (including periodic cuts).
            world_contours = getattr(self, "_world_contours", {})
            next_contours = {}
        else:
            def project_point(point):
                x, y = rotate(point)
                return ox + x * unit, oy - y * unit
            self.project_point = project_point

        self.world_paths={}
        active_gpu=try_gpu(self)
        self._active_gpu=active_gpu
        # Use the upper bound of a zoom bucket to avoid rebuilding GPU lines
        # on every wheel event. The bucket changes only when detail must increase.
        detail_unit = 2.0 ** math.ceil(math.log2(unit)) if geometry.planar else None
        self.detail_unit = detail_unit
        world_cache_key=(
            project.geometry, detail_unit,
            project.mesh if self.show_grid else None,
            project.solids,
            project.boundaries,
            project.profile,
            project.patch_pairs,
            project.refinement_regions,
            self.scene_shapes,
            tuple(sorted(self.scene_wire)) if self.scene_wire else (),
            self.scene_periodic,
            self.context_edges,
            self.show_grid,
            self.display_mode,
            self.selected_solid, getattr(self, "selected", None),
            self.dark,
            self.fitted_lines,
        ) if active_gpu else None
        cached_world = active_gpu is not None and getattr(self, "_world_layers_key", None) == world_cache_key
        self._cached_world = cached_world
        if geometry.planar and active_gpu:
            bounds=(((x0,y0,0),(x1,y1,0)) if self.scene_bounds else
                    ((0,0,0),(geometry.length,geometry.height,0)))
            active_gpu.render(EMPTY_SURFACE,b"",width,height,bounds,0,math.pi/2,self.projection[0],
                              (width/2+offset_x,height/2+offset_y),bytes.fromhex(background[1:]),shaded=False)

        def line(start, end, color, weight=1):
            if not cached_world:
                self.world_paths.setdefault((color,weight),[]).append(tuple(tuple(v*maximum for v in p) for p in (start,end)))
            if not active_gpu:
                self.create_line(*screen(start), *screen(end), fill=color, width=weight,tags="world")

        if local and geometry.planar and not generated and project.mesh.nx * project.mesh.ny <= 10000:
            for a, b, c, d in _cached_refine_cells(geometry, project.mesh, project.meshing_solids, project.profile):
                self.create_rectangle(*screen((a / maximum, b / maximum, 0)), *screen((c / maximum, d / maximum, 0)),
                                      fill="#2e5d68" if self.dark else "#b7e3e5", width=0)
        directions = (
            (project.mesh.nx, project.mesh.gx, lx, lambda ix: (ix, 0, lz), lambda ix: (ix, ly, lz)),
            (project.mesh.ny, project.mesh.gy, ly, lambda iy: (0, iy, lz), lambda iy: (lx, iy, lz)),
        )
        for count, ratio, length, start, end in directions if self.show_grid and not (fitted or generated or gmsh) else ():
            step = max(1, (count + 79) // 80)
            growth = math.log(ratio) / (count - 1) if project.mesh.method == "graded" and count > 1 else 0
            for index in range(step, count, step):
                if growth > 0:
                    fraction = (math.exp(-growth * (count - index)) * math.expm1(-growth * index)
                                / math.expm1(-growth * count))
                elif growth < 0:
                    fraction = math.expm1(growth * index) / math.expm1(growth * count)
                else:
                    fraction = index / count
                pos = length * fraction
                line(start(pos), end(pos), grid)
        mesh_layer=None
        if (fitted or generated) and not cached_world:
            try:
                lines = self.fitted_lines if generated else preview_lines(project)
                shade = "#678b72" if self.dark else "#719d79"
                if active_gpu:
                    if getattr(self,"_gpu_mesh_source",None) is not lines:
                        self._gpu_mesh_source=lines
                        self._gpu_mesh_paths=tuple(tuple((x,y,0) for x,y in path) for path in lines)
                    mesh_layer=(self._gpu_mesh_paths,shade,1)
                elif generated and self.raster:
                    ppm, _ = self.raster.render(width, height, scale / maximum, scale / maximum,
                                                screen((0, 0, 0)), bytes.fromhex(background[1:]),
                                                stroke=bytes.fromhex(shade[1:]))
                    self.image = tk.PhotoImage(data=ppm, format="PPM", master=self)
                    self.create_image(0, 0, image=self.image, anchor="nw")
                else:
                    for path in lines:
                        self.create_line(*(value for x, y in path for value in screen((x / maximum, y / maximum, 0))),
                                         fill=shade)
            except ValueError as error:
                self.create_text(18, 44, text=str(error), anchor="nw", fill=foreground, width=max(40, width - 36))
        for z in sorted({0, lz}) if not project.profile and self.scene_shapes is None and not self.context_edges else ():
            for y in (0, ly):
                line((0, y, z), (lx, y, z), border, 2)
            for x in (0, lx):
                line((x, 0, z), (x, ly, z), border, 2)
        if project.profile and self.scene_shapes is None:
            path, _ = project.profile.samples
            for a, b in pairwise((*path, path[0])):
                line((a[0] / maximum, a[1] / maximum, 0), (b[0] / maximum, b[1] / maximum, 0), border, 2)
            if not self.show_grid and self.draft is None:
                for i, (a, b) in enumerate(pairwise((*project.profile.points, project.profile.points[0])), 1):
                    pair = project.profile.handles[i - 1] if project.profile.handles else None
                    u, v = split_curve(a, b, pair, .5)[0]
                    x, y = screen((u / maximum, v / maximum, 0))
                    self.create_text(x + 4, y - 6, text=str(i), fill=foreground, anchor="sw")
        if not geometry.planar:
            for x in (0, lx):
                for y in (0, ly):
                    line((x, y, 0), (x, y, lz), border, 2)
        shapes = self.scene_shapes if self.scene_shapes is not None else tuple(
            (solid, "#efa678" if self.dark else "#ad4f23") for solid in project.solids
        )
        if geometry.planar and self.scene_shapes is None:
            shapes+=tuple((region.shape,'#f26b73' if region.enabled else '#876466') for region in project.refinement_regions)
        for a,b in self.context_edges:
            self.create_line(*self.project_point(a),*self.project_point(b),fill=border,width=2)
        periodic=(self.scene_shapes is None and (any(box_axes(project)) or bool(project.profile and project.profile.pairs))) or bool(self.scene_periodic)
        if self.scene_shapes is not None:
            indexed=tuple((i,(image,color)) for i,(solid,color) in enumerate(shapes)
                          for image in (solid_images(project,solid) if i in self.scene_periodic else (solid,)))
        else:
            indexed = (tuple((i,(image,shapes[i][1])) for i,image in image_rows(project))+
                       tuple(enumerate(shapes[len(project.solids):],len(project.solids)))) if periodic else tuple(enumerate(shapes))
        clip_bounds=((0,0,0),(geometry.length,geometry.height,geometry.depth)) if periodic and not geometry.planar else None
        if not geometry.planar:
            def depth(point):
                x, y, z = point
                return z * elevation_sin - (y * azimuth_cos - x * azimuth_sin) * elevation_cos

            # Bound CPU preview tessellation only. Mesh export uses surfaces.triangles independently.
            samples = 32
            if not active_gpu and len(indexed) > 32:
                samples = 16 if len(indexed) <= 100 else 12
            if active_gpu:
                surface = (EMPTY_SURFACE if self.display_mode == "wire" else
                           read_data(self, "Preparando geometria 3D", preview_instances,
                                     indexed, geometry, frozenset(self.scene_wire), clip_bounds))
            else:
                base_surface = read_data(
                    self, "Preparando geometria 3D", preview_surface,
                    tuple(s for _, (s, _) in indexed),
                    geometry,
                    frozenset(j for j, (i, _) in enumerate(indexed) if self.display_mode == 'wire' or i in self.scene_wire),
                    clip_bounds, samples,
                )
                label_map = tuple(i for i, _ in indexed)
                remapped_key = (id(base_surface), label_map)
                if (getattr(self, "_surface_cache_key", None) == remapped_key
                        and getattr(self, "_surface_base_ref", None) is base_surface):
                    surface = self._surface_cache_val
                else:
                    if all(j == label_map[j] for j in range(len(label_map))):
                        surface = base_surface
                    else:
                        surface = Surface(base_surface.points, base_surface.triangles,
                                          tuple(label_map[i] for i in base_surface.labels))
                    self._surface_cache_key = remapped_key
                    self._surface_base_ref = base_surface
                    self._surface_cache_val = surface
            colors = b"".join(bytes.fromhex(("#eda56b" if i == self.selected_solid else color)[1:])
                              for i, (_, color) in enumerate(shapes))
            if active_gpu:
                bounds=self.scene_bounds or ((0,0,0),(geometry.length,geometry.height,geometry.depth))
                active_gpu.render(surface,colors,width,height,bounds,self.angle,self.elevation,self.projection[0],
                                  (width/2+offset_x,height/2+offset_y),bytes.fromhex(background[1:]),
                                  wire=self.display_mode=="edges")
                raster=True
            else:
                projected = [(*self.project_point(point), depth(point)*self.projection[0]) for point in surface.points]
                raster = rasterize_surface(surface, projected, width, height, colors, bytes.fromhex(background[1:]))
                if raster:
                    self._raster_labels = raster[1]
                    self.image = tk.PhotoImage(data=raster[0], format="PPM", master=self)
                    item = self.create_image(0, 0, image=self.image, anchor="nw")
                    self.tag_lower(item)
            rendered = []
            for index, (solid, color) in (() if raster else indexed):
                if index in self.scene_wire or self.display_mode == "wire":
                    continue
                selected = index == self.selected_solid
                rgb = bytes.fromhex(("#eda56b" if selected else color)[1:])
                for triangle in preview_triangles(solid, geometry, clip_bounds, samples):
                    a, b, c = triangle
                    first, second = (tuple(v-u for u, v in zip(a, p)) for p in (b, c))
                    outward = tuple(first[(i+1)%3]*second[(i+2)%3]-first[(i+2)%3]*second[(i+1)%3] for i in range(3))
                    facing = depth(outward)
                    if facing <= 0:
                        continue
                    light = .56 + .44 * facing / math.hypot(*outward)
                    rendered.append((sum(map(depth, triangle)), triangle, "#" + bytes(int(v*light) for v in rgb).hex()))
            for _, face, rgb in sorted(rendered):
                self.create_polygon(*(v for point in face for v in self.project_point(point)), fill=rgb, outline=rgb)
        # Keep a separate layer for the active obstacle. A drag should only
        # submit the moving outline, even with thousands of static neighbours.
        static_key = None
        if active_gpu and geometry.planar and self.scene_shapes is None and self.selected_solid is not None:
            static_key = (tuple((i,s) for i,s in enumerate(project.solids) if i != self.selected_solid),
                          geometry, project.profile, project.boundaries, self.dark, detail_unit, len(indexed)>=32)
        reuse_static = static_key is not None and static_key == getattr(self, "_static_key", None)
        static_paths = []
        for index, (solid, color) in drawing_objects(self, indexed):
            region = geometry.planar and self.scene_shapes is None and index>=len(project.solids)
            shade = color if region else "#f4c166" if self.dark and index == self.selected_solid else (
                "#9b580e" if index == self.selected_solid else color
            )
            if geometry.planar and not region:
                clipped = periodic and (self.scene_shapes is None or index in self.scene_periodic)
                # Small round obstacles need fewer vertices at this zoom. Always
                # keep the exact periodic cuts, polygon corners and editing handles.
                samples = 48
                if len(indexed) >= 32 and solid.kind in ("circle","ellipse"):
                    radius = max(solid.a, solid.b if solid.kind == "ellipse" else solid.a)*detail_unit
                    samples = 16 if radius < 12 else 24 if radius < 32 else 48
                key = (solid, geometry, project.profile, project.boundaries, clipped, samples)
                cached = self._planar_paths.get(key)
                if cached is None:
                    pieces = world_contours.get(key)
                    if pieces is None:
                        if clipped and project.profile is None:
                            low, high = solid.bounds(geometry)
                            clipped = min(low[:2]) < 0 or high[0] > geometry.length or high[1] > geometry.height
                        pieces = planar_pieces(project, solid) if clipped else (section(solid, samples),)
                    contour = section(solid, samples)
                    points = tuple(map(self.project_point, contour))
                    paths = tuple(points if piece is contour else tuple(map(self.project_point, piece))
                                  for piece in pieces)
                    cached = points, paths, pieces
                current_paths[key] = cached
                points, paths, pieces = cached
                next_contours[key] = pieces
                centre = self.project_point((solid.x, solid.y, 0))
                for path, piece in zip(paths, pieces):
                    if not active_gpu:
                        self.create_polygon(*path, fill='', outline=shade, width=2, tags='world')
                    elif not cached_world:
                        if static_key is not None and index != self.selected_solid:
                            if not reuse_static:
                                static_paths.append(tuple((*p, 0) for p in (*piece, piece[0])))
                        else:
                            self.world_paths.setdefault((shade, 2), []).append(tuple((*p, 0) for p in (*piece, piece[0])))
                    self.object_hits.append((index, path, centre))
            else:
                points, centre = self._draw_solid(solid, geometry, maximum, screen, shade,
                                                  geometry.planar or self.display_mode in ("wire", "edges") or index in self.scene_wire or index == self.selected_solid,
                                                  clip_bounds=clip_bounds)
                self.object_hits.append((index,points,centre))
            self.objects.setdefault(index,(points, centre))
            if region:
                spec=project.refinement_regions[index-len(project.solids)]
                self.create_line(*(v for p in (*points,points[0]) for v in p),fill=shade,width=3 if index==self.selected_solid else 2,dash=(6,3))
                self.create_text(centre[0],min(p[1] for p in points)-12,text=f'{solid.name} · h={spec.cell_size:g} m',fill=shade)
            if not self.show_grid and solid.kind == "polygon" and index == self.selected_solid and self.draft is None:
                for face, (a, b) in enumerate(pairwise((*points, points[0])), 1):
                    self.create_text((a[0] + b[0]) / 2 + 4, (a[1] + b[1]) / 2 - 5,
                                     text=str(face), anchor="sw", fill=foreground)
        if geometry.planar:
            self._planar_paths = current_paths
            self._world_contours = next_contours
        if self.draft and self.draft.points:
            self._draw_path(lambda p: screen((p[0] / maximum, p[1] / maximum, 0)), border)
        if self.manipulation_enabled and self.selected_solid in self.objects:
            points, _ = self.objects[self.selected_solid]
            x, y = max(p[0] for p in points) + 2, max(p[1] for p in points) + 2
            self.handle = x, y
            self.create_rectangle(x - 5, y - 5, x + 5, y + 5, outline=background, fill="#eda56b")
            shape = shapes[self.selected_solid][0]
            center_world = (shape.x, shape.y, 0 if geometry.planar else shape.z)
            center_screen = self.project_point(center_world)
            for axis in range(2 if geometry.planar else 3):
                direction = axis_direction(shape, axis)
                unit_screen = self.project_point(tuple(v+d for v, d in zip(center_world, direction)))
                vector = tuple(b-a for a, b in zip(center_screen, unit_screen))
                length = math.hypot(*vector)
                if length < 1e-5:
                    continue
                extent = axis_extent(shape, axis)
                edge = tuple(v+extent*d for v, d in zip(center_screen, vector))
                point = tuple(v+14*d/length for v, d in zip(edge, vector))
                self.axis_handles[axis] = point, vector
                color = ("#eda56b", "#82bd91", "#7bb6d9")[axis]
                self.create_line(*edge, *point, fill=color, width=2)
                self.create_rectangle(point[0]-5, point[1]-5, point[0]+5, point[1]+5, fill=color, outline=background)
                self.create_text(point[0]+9, point[1]-9, text="XYZ"[axis], fill=color, font=("Segoe UI", 9, "bold"))
            if geometry.planar:
                _, centre = self.objects[self.selected_solid]
                rx, ry = centre[0], min(p[1] for p in points) - 26
                self.rotation_handle = rx, ry
                self.create_line(centre[0], min(p[1] for p in points), rx, ry, fill=border, dash=(3, 3))
                self.create_oval(rx-9, ry-9, rx+9, ry+9, fill=background, outline="#eda56b", width=2)
                self.create_text(rx, ry, text="↻", fill="#eda56b", font=("Segoe UI", 11, "bold"))
        nz = 1 if geometry.planar else project.mesh.nz
        footer = (f"Malha de base · {project.mesh.nx} × {project.mesh.ny} × {nz}" if self.show_grid
                  else f"{geometry.length:g} × {geometry.height:g} × {geometry.depth:g} m")
        if fitted:
            footer = (f"{self.fitted_count} células hexaédricas · 1 camada em Z" if generated else
                      f"{project.mesh.radial_cells} camadas radiais · concentração {project.mesh.radial_grading:g}")
        if local:
            footer = (f"{self.fitted_count} células · 1 camada em Z" if generated else
                      f"Faixa de {project.mesh.refine_band:g} m · células de base selecionadas em destaque")
        if gmsh:
            footer = f"{self.fitted_count} células · 1 camada em Z" if generated else "Geometria pronta para malhar"
        if periodic:footer+=' · Obstáculos continuam no lado periódico oposto'
        hints = "Roda: zoom · Botão direito: mover vista"
        if self.on_select:
            hints += " · Alças X/Y: dimensão · Canto: proporcional"
            if geometry.planar:
                hints += " · ↻: rotação (Shift: 15°)"
        if not geometry.planar:
            hints += " · Arraste o fundo para girar"
        if self.show_axes and not geometry.planar:
            origin = width - 63, height - 67
            for label, point, color in (("X", (1, 0, 0), "#eda56b"),
                                         ("Y", (0, 1, 0), "#82bd91"), ("Z", (0, 0, 1), "#7bb6d9")):
                px, py = rotate(point)
                end = origin[0] + px * 36, origin[1] - py * 36
                self.create_line(*origin, *end, fill=color, width=2, arrow="last", tags="hud")
                self.create_text(end[0], end[1] - 7, text=label, fill=color, tags="hud")
        self.create_text(18, height - 15, text=footer + "\n" + hints, anchor="sw", fill=foreground,
                         font=("Segoe UI", 9), tags="hud")
        overlay = getattr(self, "_draw_overlay", None)
        if overlay:
            overlay()
        self.addtag_all("scene")
        self.dtag("hud", "scene")
        self.tag_raise("hud")
        if active_gpu:
            if not cached_world:
                layers=[(tuple(paths),color,weight) for (color,weight),paths in self.world_paths.items()]
                if static_key is not None:
                    if not reuse_static:
                        self._static_key = static_key
                        self._static_layer = (tuple(static_paths), "#efa678" if self.dark else "#ad4f23", 2)
                    layers.insert(0,self._static_layer)
                if mesh_layer:layers.insert(0,mesh_layer)
                self._world_layers_key=world_cache_key
                self._world_layers_val=tuple(layers)
            active_gpu.world_lines(self._world_layers_val)
            active_gpu.present()
        else:
            self._world_layers_key=None
            self._world_layers_val=None

    def _draw_solid(self, solid, geometry, length_scale, screen, shade, wire=True,clip_bounds=None):
        def project(point):
            return screen(tuple(value / length_scale for value in point))

        active_gpu = getattr(self, "_active_gpu", None)
        cached_world = getattr(self, "_cached_world", False)

        def outline(points, closed=True):
            if clip_bounds:
                points=clip_polygon(points,*clip_bounds) if closed else clip_segment(*points,*clip_bounds)
                if len(points)<2:return
            if not wire:
                return
            if not cached_world:
                physical=tuple(points)
                if closed:physical+=physical[:1]
                self.world_paths.setdefault((shade,2),[]).append(physical)
            if active_gpu:
                return
            path = [project(point) for point in points]
            if closed:
                path.append(path[0])
            self.create_line(*(coordinate for point in path for coordinate in point), fill=shade, width=2,tags="world")

        low, high = solid.bounds(geometry)
        centre = project((solid.x, solid.y, 0 if geometry.planar else solid.z))
        if not wire and not geometry.planar:
            if clip_bounds:
                clip_lo, clip_hi = clip_bounds
                low = tuple(max(a, b) for a, b in zip(low, clip_lo))
                high = tuple(min(a, b) for a, b in zip(high, clip_hi))
            if any(lo >= hi for lo, hi in zip(low, high)):
                return (), centre
            xs, ys = zip(*(
                project((x, y, z))
                for x in (low[0], high[0])
                for y in (low[1], high[1])
                for z in (low[2], high[2])
            ))
            x0, x1 = min(xs), max(xs)
            y0, y1 = min(ys), max(ys)
            return ((x0, y0), (x1, y0), (x1, y1), (x0, y1)), centre
        section_xy = section(solid)
        ellipsoid = solid.kind in ("sphere", "ellipsoid")
        z = solid.z if ellipsoid else low[2]
        base = [(x, y, z) for x, y in section_xy]
        outline(base)
        if geometry.planar:
            return [project(p) for p in base], centre
        if ellipsoid:
            b, c = (solid.a, solid.a) if solid.kind == "sphere" else (solid.b, solid.c)
            angles = [i * math.tau / 48 for i in range(48)]
            xz = [(*solid.rotate_xy((solid.x + solid.a * math.cos(t), solid.y)), solid.z + c * math.sin(t)) for t in angles]
            yz = [(*solid.rotate_xy((solid.x, solid.y + b * math.cos(t))), solid.z + c * math.sin(t)) for t in angles]
            outline(xz)
            outline(yz)
            points = [*base, *xz, *yz]
        else:
            top = ([(solid.x, solid.y, high[2])] * len(base) if solid.kind == "cone"
                   else [(x, y, high[2]) for x, y in section_xy])
            if solid.kind != "cone":
                outline(top)
            spacing = max(1, len(base) // 4)
            for a, b in zip(base[::spacing], top[::spacing]):
                outline((a, b), closed=False)
            points = [*base, *top]
        if clip_bounds:
            points=[p for triangle in preview_triangles(solid,geometry,clip_bounds) for p in triangle]
        return convex_outline(project(p) for p in points), centre

    def _draw_path(self, project, border):
        draft = self.draft
        path, _ = flatten(draft.points, draft.handles, closed=draft.closed, steps=20)
        if len(path) > 1:
            if draft.closed:
                path = (*path, path[0])
            self.create_line(*(value for point in path for value in project(point)), fill="#EDA56B", width=2)
        for i, point in enumerate(draft.points):
            x, y = project(point)
            self.create_rectangle(x - 3, y - 3, x + 3, y + 3,
                                  fill=border if i == draft.node else "#EDA56B", outline="")
        if draft.edge is not None and (pair := draft.handles[draft.edge]):
            ends = (draft.points[draft.edge], draft.points[(draft.edge + 1) % len(draft.points)])
            for anchor, handle in zip(ends, pair):
                x, y = project(handle)
                self.create_line(*project(anchor), x, y, fill=border, dash=(3, 3))
                self.create_oval(x - 5, y - 5, x + 5, y + 5, fill=border, outline="")


def convex_outline(points):
    def half(chain):
        hull = []
        for x, y in chain:
            while len(hull) >= 2:
                a, b = hull[-2]
                c, d = hull[-1]
                if (c - a) * (y - b) - (d - b) * (x - a) > 0:
                    break
                hull.pop()
            hull.append((x, y))
        return hull[:-1]

    ordered = sorted(set(points))
    return half(ordered) + half(reversed(ordered)) if len(ordered) >= 3 else ordered


def inside(point, polygon):
    x, y = point
    hit = False
    for (a, b), (c, d) in zip(polygon, polygon[1:] + polygon[:1]):
        if (b > y) != (d > y) and x < a + (c - a) * (y - b) / (d - b):
            hit = not hit
    return hit
