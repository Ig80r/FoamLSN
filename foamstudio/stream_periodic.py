"""Translational cyclic boundaries for visualization of instantaneous flow."""
import math
import re
from dataclasses import dataclass

from .field_data import read_topology
from .periodic import vector
from .planar import inside
from .section_mesh import patches


@dataclass(frozen=True)
class Plane:
    origin: tuple
    outward: tuple
    shift: tuple
    spans: tuple = ()

    def contains(self, point, tolerance):
        if not self.spans:
            return True
        axis = max(range(len(point)), key=lambda i: abs(self.outward[i]))
        uv = point[:axis]+point[axis+1:]
        for polygon in self.spans:
            if len(uv) == 1:
                if polygon[0]-tolerance <= uv[0] <= polygon[1]+tolerance:
                    return True
            elif inside(uv, polygon):
                return True
            else:
                for a,b in zip(polygon, polygon[1:]+polygon[:1]):
                    dx,dy = b[0]-a[0],b[1]-a[1]
                    t = ((uv[0]-a[0])*dx+(uv[1]-a[1])*dy)/(dx*dx+dy*dy or 1)
                    if 0 <= t <= 1 and math.dist(uv,(a[0]+t*dx,a[1]+t*dy)) <= tolerance:
                        return True
        return False


def box_planes(low, high, axes):
    result = []
    for axis, active in enumerate(axes[:len(low)]):
        if active:
            for sign, origin in ((-1,low),(1,high)):
                normal = tuple(sign if k == axis else 0 for k in range(len(low)))
                result.append(Plane(origin,normal,tuple((a-b)*n for a,b,n in zip(low,high,normal))))
    return tuple(result)


def cyclic_planes(mesh, grid, project, planar):
    """Use the solved case, including native CFD–DEM meshes without input.json."""
    dim = 2 if planar else 3
    if project and not (project.external or project.profile or project.patch_pairs):
        axes = tuple(role == "cyclic" for role in project.boundaries.faces[::2])
        return box_planes(grid.low[:dim],grid.high[:dim],axes)
    boundary = mesh/"boundary"
    if not boundary.exists():
        return ()
    pairs = {}
    for name, body in re.findall(r"(\w+)\s*\{([^{}]*)\}",boundary.read_text(encoding="ascii")):
        other = re.search(r"\bneighbourPatch\s+(\w+)\s*;",body)
        if (other and re.search(r"\btype\s+cyclic\s*;",body)
                and not re.search(r"\btransform\s+rotational\s*;",body)):
            pairs[name] = other[1]
    if not pairs:
        return ()
    if hasattr(grid,"faces"):
        points, faces = grid.points, grid.faces
    else:
        points, faces, _, _ = read_topology(mesh)
    groups = patches(boundary)
    def center(name):
        coords = zip(*(points[j] for i in groups[name] for j in faces[i]))
        return tuple((min(col)+max(col))/2 for col in coords)[:dim]
    planes = []
    for name, other in pairs.items():
        if not groups.get(name) or not groups.get(other):
            continue
        origin = center(name)
        shift = tuple(b-a for a,b in zip(origin,center(other)))
        normal = vector(faces[groups[name].start],points)[:dim]
        length = math.hypot(*normal)
        if not length or not math.hypot(*shift):
            continue
        if sum(a*b for a,b in zip(shift,normal)) > 0:
            length = -length
        normal = tuple(v/length for v in normal)
        axis = max(range(dim), key=lambda i: abs(normal[i]))
        spans = []
        for i in groups[name]:
            projected = tuple(points[k][:axis]+points[k][axis+1:dim] for k in faces[i])
            spans.append((min(projected)[0],max(projected)[0]) if planar else projected)
        planes.append(Plane(points[faces[groups[name].start][0]][:dim],normal,shift,tuple(spans)))
    return tuple(planes)


def advance(start, end, planes):
    """Split a step at each outgoing face. Never connect the seam in screen space."""
    crossings = []
    for _ in range(len(start)+1):
        best = None
        for plane in planes:
            n = plane.outward
            travel = sum((b-a)*u for a,b,u in zip(start,end,n))
            if travel <= 0:
                continue
            gap = sum((p-a)*u for p,a,u in zip(plane.origin,start,n))
            eps = math.hypot(*plane.shift)*1e-11
            if gap < -eps or gap > travel+eps:
                continue
            t = max(0.,min(1.,gap/travel))
            hit = tuple(a+t*(b-a) for a,b in zip(start,end))
            if (best is None or t < best[0]) and plane.contains(hit,eps):
                best = t,hit,plane,eps
        if best is None:
            break
        _, hit, plane, eps = best
        start = tuple(x+s for x,s in zip(hit,plane.shift))
        crossings.append((hit,start))
        # An exact landing on an upper face belongs to the adjacent interior
        # cell even for half-open cell locators.
        end = tuple(x+s+eps*n for x,s,n in zip(end,plane.shift,plane.outward))
    return end, crossings
