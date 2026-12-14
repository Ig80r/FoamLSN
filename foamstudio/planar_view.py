"""Triangulate planar cells once, retaining OpenFOAM cell labels and real edges."""
from itertools import pairwise
from .field_data import FittedMesh, PlanarMesh
from .section_mesh import signed_area, turn
from .volume_view import Surface


def polygon_triangles(polygon):
    """Ear clipping preserves concave fluid boundaries, without fan-filled holes."""
    order=list(range(len(polygon)))
    if signed_area(polygon)<0:order.reverse()
    faces=[]
    while len(order)>3:
        for i,b in enumerate(order):
            a,c=order[i-1],order[(i+1)%len(order)]
            if turn(polygon[a],polygon[b],polygon[c])<=0:continue
            if any(all(turn(polygon[u],polygon[v],polygon[p])>=0 for u,v in ((a,b),(b,c),(c,a)))
                   for p in order if p not in (a,b,c)):continue
            faces.append((a,b,c));order.pop(i);break
        else:
            # Collinear boundary points do not add fluid area.
            flat=next((i for i,b in enumerate(order)
                       if turn(polygon[order[i-1]],polygon[b],polygon[order[(i+1)%len(order)]])==0),None)
            if flat is None:raise ValueError('Polígono 2D inválido para visualização.')
            order.pop(flat)
    if len(order)==3:faces.append(tuple(order))
    return faces


def field_surface(grid):
    if isinstance(grid,FittedMesh):polygons=grid.polygons
    elif isinstance(grid,PlanarMesh):
        polygons=(((a,b),(c,b),(c,d),(a,d)) for a,b,c,d in grid.rectangles)
    else:
        xs,ys,_=grid.edges
        polygons=(((a,b),(c,b),(c,d),(a,d)) for b,d in pairwise(ys) for a,c in pairwise(xs))
    points=[];faces=[];labels=[];edges=set()
    for cell,polygon in enumerate(polygons):
        polygon=tuple(polygon)
        if len(polygon)>1 and polygon[0]==polygon[-1]:polygon=polygon[:-1]
        base=len(points);physical=tuple((x,y,0) for x,y in polygon);points.extend(physical)
        for face in polygon_triangles(polygon):faces.append(tuple(base+i for i in face));labels.append(cell)
        for a,b in pairwise(physical+physical[:1]):edges.add((a,b) if a<b else (b,a))
    return Surface(tuple(points),tuple(faces),tuple(labels),tuple(edges))
