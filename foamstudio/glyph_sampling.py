"""Deterministic sampling of cell-centred OpenFOAM fields for velocity glyphs."""

from array import array
from bisect import bisect_right
from itertools import pairwise
import math
from random import Random

from .field_data import FittedMesh, PlanarMesh


def grid_seeds(bounds, count):
    """Aspect-aware regular spacing, with partial rows spread across the width."""
    x0,y0,x1,y1 = bounds
    ny = min(count,max(1,round(math.sqrt(count*(y1-y0)/(x1-x0)))))
    for j in range(ny):
        nx = (j+1)*count//ny-j*count//ny
        for i in range(nx):
            yield x0+(x1-x0)*(i+.5)/nx, y0+(y1-y0)*(j+.5)/ny

ALL = "Todos os pontos"
NTH = "A cada N pontos"
BOUNDS = "Uniforme pelos limites"
AREA = "Uniforme por área da superfície"
VOLUME = "Uniforme por volume"
MODES = (ALL, NTH, BOUNDS, AREA, VOLUME)


def polygons(grid):
    if isinstance(grid, FittedMesh):
        yield from grid.polygons
    elif isinstance(grid, PlanarMesh):
        for a,b,c,d in grid.rectangles:
            yield ((a,b),(c,b),(c,d),(a,d))
    else:
        xs,ys,_ = grid.edges
        for b,d in pairwise(ys):
            for a,c in pairwise(xs):
                yield ((a,b),(c,b),(c,d),(a,d))


def vertex_colors(grid, values, shade, background):
    """Match field_surface's per-cell point order without changing its pick labels."""
    totals = {}
    for index, polygon in enumerate(polygons(grid)):
        value = values[index]
        if value is not None:
            for point in polygon:
                count,total = totals.get(point,(0,0.))
                totals[point] = (count+1,total+value)
    colors = {p:shade(total/count) for p,(count,total) in totals.items()}
    result = bytearray()
    for index, polygon in enumerate(polygons(grid)):
        if polygon[0] == polygon[-1]:
            polygon = polygon[:-1]
        for point in polygon:
            result.extend(colors[point] if values[index] is not None else background)
    return bytes(result)


def nodes(cells, stride):
    # Shared mesh vertices must appear only once, with equal weight per
    # incident fluid cell even if a face has been split into several triangles.
    adjacency = {}
    for label, polygon in cells:
        for p in polygon:
            if p not in adjacency:
                adjacency[p] = [] if len(adjacency) % stride == 0 else None
            labels = adjacency[p]
            if labels is not None and label not in labels:
                labels.append(label)
    for point,labels in adjacency.items():
        if labels:
            yield point,tuple(labels)


def triangles(cells):
    from .planar_view import polygon_triangles
    for index, polygon in cells:
        for i,j,k in polygon_triangles(polygon):
            yield index, (polygon[i],polygon[j],polygon[k])


def area_samples(faces, count, seed):
    # Stratify the cumulative area, then draw a uniform barycentric point
    # inside each chosen triangle. A refined cell receives no extra weight.
    areas = array("d")
    total = 0.
    for _, (a,b,c) in faces():
        if len(a) == 2:
            weight = abs((b[0]-a[0])*(c[1]-a[1])-(c[0]-a[0])*(b[1]-a[1]))
        else:
            x,y,z = (v-u for u,v in zip(a,b))
            i,j,k = (v-u for u,v in zip(a,c))
            weight = math.hypot(y*k-z*j,z*i-x*k,x*j-y*i)
        total += weight
        areas.append(total)
    if total <= 0:
        return
    rng = Random(seed)
    iterator = iter(enumerate(faces()))
    current = -1
    for n in range(count):
        choice = min(len(areas)-1,bisect_right(areas, (n+rng.random())*total/count))
        while current < choice:
            current, (label, (a,b,c)) = next(iterator)
        u,v = rng.random(),rng.random()
        if u+v > 1:
            u,v = 1-u,1-v
        yield tuple(x+u*(y-x)+v*(z-x) for x,y,z in zip(a,b,c)),(label,)


def planar_samples(grid, locate, vectors, style):
    if style.sampling == BOUNDS:
        for point in grid_seeds((*grid.low[:2],*grid.high[:2]),style.count):
            i = locate(*point)
            if i is not None and vectors[i] is not None:
                yield point,(i,)
        return
    def cells():
        return ((i,p) for i,p in enumerate(polygons(grid)) if vectors[i] is not None)
    if style.sampling == AREA:
        yield from area_samples(lambda:triangles(cells()), style.count, style.seed)
    else:
        yield from nodes(cells(), style.stride if style.sampling == NTH else 1)


def spatial_samples(grid, surface, style):
    def faces():
        for face,label in zip(surface.triangles,surface.labels):
            yield label,tuple(surface.points[i] for i in face)
    if style.sampling == VOLUME:
        # Rejection sampling retains the true fluid volume distribution,
        # including interior cells, without populating solid cavities.
        rng = Random(style.seed)
        locate = grid.locate
        found = 0
        for _ in range(32*style.count):
            point = tuple(rng.uniform(a,b) for a,b in zip(grid.low,grid.high))
            label = locate(point)
            if label is not None:
                yield point,(label,)
                found += 1
                if found == style.count:
                    break
    elif style.sampling == AREA:
        yield from area_samples(faces,style.count,style.seed)
    elif style.sampling == BOUNDS and surface.triangles:
        # For an axis-aligned cut, distribute samples over its two free axes.
        from .streamlines import cell_locator
        widths = [max(axis)-min(axis) for axis in zip(*surface.points)]
        _,i,j = sorted(range(3),key=widths.__getitem__)
        origin = surface.points[surface.triangles[0][0]]
        polygons = tuple(tuple((p[i],p[j]) for p in triangle) for _,triangle in faces())
        xs,ys = zip(*(p for triangle in polygons for p in triangle))
        low,high = (min(xs),min(ys),0),(max(xs),max(ys),1)
        if low[0] >= high[0] or low[1] >= high[1]:
            return
        locate = cell_locator(FittedMesh(low,high,polygons))
        for x,y in grid_seeds((*low[:2],*high[:2]),style.count):
            index = locate(x,y)
            if index is not None:
                point = list(origin)
                point[i],point[j] = x,y
                yield tuple(point),(surface.labels[index],)
    else:
        yield from nodes(faces(),style.stride if style.sampling == NTH else 1)


def glyph_values(samples, vectors, values):
    for point,labels in samples:
        if len(labels)==1:
            vector,scalar = vectors[labels[0]],values[labels[0]]
        else:
            vector = tuple(sum(axis)/len(labels) for axis in zip(*(vectors[i] for i in labels)))
            scalar = sum(values[i] for i in labels)/len(labels)
        yield point,vector,math.hypot(*vector),scalar
