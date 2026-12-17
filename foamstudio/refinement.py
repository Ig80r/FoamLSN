"""Local size controls; refinement shapes never become fluid obstacles."""

import math
from functools import lru_cache
from itertools import pairwise

from .geometry import FACE_NAMES
from .local_refine import point_box_distance,segment_distance
from .surfaces import section
from .planar import inside


def region_distance_expression(region):
    shape = region.shape
    angle = math.radians(shape.angle)
    cosine,sine = math.cos(angle),math.sin(angle)
    u = f"(({cosine:.17g})*(x-({shape.x:.17g}))+({sine:.17g})*(y-({shape.y:.17g})))"
    v = f"(-({sine:.17g})*(x-({shape.x:.17g}))+({cosine:.17g})*(y-({shape.y:.17g})))"
    if shape.kind=='rectangle':
        return f"Sqrt(Max(Abs({u})-({shape.a/2:.17g}),0)^2+Max(Abs({v})-({shape.b/2:.17g}),0)^2)"
    b = shape.a if shape.kind=='circle' else shape.b
    return f"Max(Sqrt(({u}/({shape.a:.17g}))^2+({v}/({b:.17g}))^2)-1,0)*({min(shape.a,b):.17g})"


def size_controls(project,bulk,outer_walls=(),obstacles=(),start=1000):
    """Return Gmsh field definitions, active tags, and the smallest target size."""
    mesh = project.mesh
    rows,tags,sizes = [],[],[bulk]
    def distance_field(curves,size,band):
        nonlocal start
        if not curves:
            return
        if size>bulk:
            raise ValueError("O tamanho refinado junto às paredes deve ser menor ou igual à malha geral.")
        distance,threshold = start,start+1
        start += 2
        rows.extend((f"Field[{distance}] = Distance;",f"Field[{distance}].CurvesList = {{{', '.join(map(str,curves))}}};",
                     f"Field[{distance}].Sampling = 150;",f"Field[{threshold}] = Threshold;",
                     f"Field[{threshold}].InField = {distance};",f"Field[{threshold}].SizeMin = {size:.17g};",
                     f"Field[{threshold}].SizeMax = {bulk:.17g};",f"Field[{threshold}].DistMin = {band/4:.17g};",
                     f"Field[{threshold}].DistMax = {band:.17g};"))
        tags.append(threshold);sizes.append(size)
    if mesh.refine_outer_walls:
        distance_field(outer_walls,mesh.outer_wall_size or bulk/3,mesh.outer_wall_band)
    if mesh.refine_obstacles:
        distance_field(obstacles,mesh.gmsh_wall_size or bulk/3,mesh.refine_band)
    for region in project.refinement_regions:
        if not region.enabled:
            continue
        if region.cell_size>bulk:
            raise ValueError(f"A região {region.shape.name} deve ter tamanho de célula menor ou igual à malha geral.")
        band = region.transition or max(3*region.cell_size,bulk)
        expression = (f"({region.cell_size:.17g})+({bulk-region.cell_size:.17g})*"
                      f"Min(1,({region_distance_expression(region)})/({band:.17g}))")
        rows.extend((f"// Refinement region: {region.shape.kind}",f"Field[{start}] = MathEval;",
                     f'Field[{start}].F = "{expression}";'))
        tags.append(start);sizes.append(region.cell_size);start+=1
    return rows,tags,min(sizes)


def outer_wall_segments(project):
    if project.profile:
        points,sources = project.profile.samples
        return tuple((a,b) for index,(a,b) in enumerate(pairwise((*points,points[0])))
                     if project.profile.roles[sources[index]] in ('wall','slip'))
    x,y = project.geometry.length,project.geometry.height
    segments = (((0,0),(0,y)),((x,0),(x,y)),((0,0),(x,0)),((0,y),(x,y)))
    return tuple(edge for edge,role in zip(segments,project.boundaries.faces) if role in ('wall','slip'))


@lru_cache(maxsize=128)
def region_outline(shape):
    polygon = section(shape,64)
    xs,ys = zip(*polygon)
    low,high = (min(xs),min(ys)),(max(xs),max(ys))
    return polygon,low,high


def region_hits_rectangle(region,box):
    shape = region.shape
    polygon,low,high = region_outline(shape)
    if box[2]<low[0] or box[0]>high[0] or box[3]<low[1] or box[1]>high[1]:
        return False
    if shape.kind=='circle':
        return point_box_distance((shape.x,shape.y),box)<=shape.a
    center = ((box[0]+box[2])/2,(box[1]+box[3])/2)
    return inside(center,polygon) or any(segment_distance(a,b,box)==0 for a,b in pairwise((*polygon,polygon[0])))


def additional_cells(project,rectangles,*,level=0):
    result = set()
    walls = outer_wall_segments(project) if project.mesh.refine_outer_walls else ()
    for index,box in enumerate(rectangles):
        span = max(box[2]-box[0],box[3]-box[1])
        if walls:
            target = project.mesh.outer_wall_size
            still_refine = span>target*(1+1e-8) if target else level<project.mesh.refinement
            if still_refine and any(segment_distance(a,b,box)<=project.mesh.outer_wall_band for a,b in walls):
                result.add(index)
        for region in project.refinement_regions:
            if region.enabled and span>region.cell_size*(1+1e-8) and region_hits_rectangle(region,box):
                result.add(index)
                break
    return result
