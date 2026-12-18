"""Pick boundary patches directly on the projected model."""

import math
from itertools import groupby, pairwise

from .loading import read_data
from .geometry import FACE_LABELS, FACE_NAMES, ROLE_LABELS
from .periodic_geometry import crosses_periodic, fluid_loops
from .paths import sample_segment
from .surfaces import section
from .viewport import Viewport, inside


COLORS = {"inlet": "#69bbf4", "outlet": "#ecac70", "wall": "#8b9d92",
          "slip": "#86ce94", "cyclic": "#c49ce6"}


def planar_boundaries(project):
    if crosses_periodic(project):
        specs={name:role for name,role,_ in project.boundary_specs()}
        for path,names in fluid_loops(project):
            # Keep patch identity, but submit contiguous edges as one polyline.
            for name, indices in groupby(range(len(names)), names.__getitem__):
                start = next(indices)
                end = start + 1 + sum(1 for _ in indices)
                line = path[start:end] + (path[end % len(path)],)
                if name.startswith('solid_'):
                    bits=name.split('_');index=int(bits[1])-1;face=int(bits[3])-1 if len(bits)>2 else 0
                    key=('solid',index,face);caption=project.solids[index].name
                elif name.startswith('face_'):
                    key=('profile',int(name[5:])-1);caption='Domínio · '+name
                else:
                    index=FACE_NAMES.index(name);key=('box',index);caption=FACE_LABELS[index]
                yield key,caption,specs.get(name, "wall"),line
        return
    if project.profile:
        profile = project.profile
        for i, (a, b) in enumerate(pairwise((*profile.points, profile.points[0]))):
            path = sample_segment(a, b, profile.handles[i] if profile.handles else None)
            yield ("profile", i), f"Domínio · face {i + 1}", profile.roles[i], path
    else:
        x, y = project.geometry.length, project.geometry.height
        contour = ((0, 0), (x, 0), (x, y), (0, y), (0, 0))
        for index, edge in zip((2, 1, 3, 0), pairwise(contour)):
            yield ("box", index), FACE_LABELS[index], project.boundaries.faces[index], edge
    for index, shape in enumerate(project.solids):
        path = section(shape, 64)
        paths = (tuple(pairwise((*path, path[0]))) if shape.kind in ("polygon", "rectangle", "triangle")
                 else ((*path, path[0]),))
        for i, line in enumerate(paths):
            name = f"{shape.name} · face {i + 1}" if len(paths) > 1 else shape.name
            roles = shape.edge_roles
            yield ("solid", index, i), name, roles[i % len(roles)] if roles else "wall", line


class BoundaryView(Viewport):
    def __init__(self, parent, pick):
        super().__init__(parent, show_grid=False)
        self.pick = pick
        self.selected = None
        self.targets = []
        self.press = None
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._click)

    def _press(self, event):
        self.focus_set()
        self.press = event.x, event.y
        self._remember(event)

    def _click(self, event):
        point = event.x, event.y
        if self.press is None or math.dist(point, self.press) > 5:
            return
        target = self.target_at(point)
        if target:
            self.pick(target, event)

    def target_at(self, point):
        if self.project and not self.project.geometry.planar:
            return next((row[:3] for row in reversed(self.targets) if inside(point, row[3])), None)
        distance, hit = 12, None
        for key, caption, role, path in self.targets:
            for a, b in pairwise(path):
                dx, dy = b[0] - a[0], b[1] - a[1]
                squared = dx * dx + dy * dy
                if not squared:
                    continue
                t = max(0, min(1, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / squared))
                d = math.dist(point, (a[0] + t * dx, a[1] + t * dy))
                if d < distance:
                    distance, hit = d, (key, caption, role)
        return hit

    def _draw_overlay(self):
        self.targets = []
        if not self.project_point:
            return
        if self.project.geometry.planar:
            signature = (self.project.geometry, self.project.solids, self.project.boundaries,
                         self.project.profile, self.project.patch_pairs, self.project.external is not None,
                         self.project.mesh.method)
            if signature != getattr(self, "_patch_signature", None):
                self._patches = read_data(self, "Preparando fronteiras", lambda project: tuple(planar_boundaries(project)), self.project)
                self._patch_signature = signature
            for key, name, role, line in self._patches:
                if key[0] == "solid" and len(line) > 32:
                    solid = self.project.solids[key[1]]
                    if solid.kind in ("circle", "ellipse"):
                        radius = max(solid.a, solid.b if solid.kind == "ellipse" else solid.a)*self.detail_unit
                        if radius < 32:
                            # Keep endpoints of every clipped arc, including the seam.
                            stride = max(1, (len(line)-1)//(16 if radius < 12 else 32))
                            line = line[:-1:stride] + line[-1:]
                path = tuple(map(self.project_point, line))
                self.targets.append((key, name, role, path))
                width = 5 if key == self.selected else 3
                if self._active_gpu:
                    if not self._cached_world:
                        self.world_paths.setdefault((COLORS[role], width), []).append(tuple((*p, 0) for p in line))
                else:
                    self.create_line(*path, fill=COLORS[role], width=width)
        else:
            self._draw_faces()
        self.tag_raise("hud")

    def _draw_faces(self):
        g = self.project.geometry
        x, y, z = g.length, g.height, g.depth
        faces = (
            ((0, 0, 0), (0, y, 0), (0, y, z), (0, 0, z)),
            ((x, 0, 0), (x, y, 0), (x, y, z), (x, 0, z)),
            ((0, 0, 0), (x, 0, 0), (x, 0, z), (0, 0, z)),
            ((0, y, 0), (x, y, 0), (x, y, z), (0, y, z)),
            ((0, 0, 0), (x, 0, 0), (x, y, 0), (0, y, 0)),
            ((0, 0, z), (x, 0, z), (x, y, z), (0, y, z)),
        )
        si, co = math.sin(self.angle), math.cos(self.angle)
        rise, tilt = math.sin(self.elevation), math.cos(self.elevation)
        normals = (-si * tilt, si * tilt, co * tilt, -co * tilt, -rise, rise)
        for i, vertices in enumerate(faces):
            if normals[i] <= 1e-8:
                continue
            key, role = ("box", i), self.project.boundaries.faces[i]
            path = tuple(map(self.project_point, vertices))
            self.targets.append((key, FACE_LABELS[i], role, path))
            self.create_polygon(*(v for p in path for v in p), fill=COLORS[role], stipple="gray25",
                                outline=COLORS[role], width=5 if key == self.selected else 2)
            x, y = (sum(values) / 4 for values in zip(*path))
            self.create_text(x, y, text=f"{FACE_LABELS[i]} · {ROLE_LABELS[role]}", fill=COLORS[role])
