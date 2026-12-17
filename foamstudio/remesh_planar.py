"""Rebuild an imported planar fluid mesh from its existing boundary contours."""

import math
from collections import defaultdict

from .gmsh_mesh import run_gmsh
from .planar import inside
from .project import GMSH_ALGORITHMS
from .refinement import size_controls
from .section_mesh import signed_area


def imported_geometry_script(project,points,cells,boundary):
    bulk = project.mesh.gmsh_size or max(project.geometry.length,project.geometry.height)/60
    incidence = defaultdict(list)
    for _,vertices in cells:
        if signed_area(tuple(points[i][:2] for i in vertices))<0:
            vertices = vertices[::-1]
        for a,b in zip(vertices,vertices[1:]+vertices[:1]):
            incidence[tuple(sorted((a,b)))].append((a,b))
    edges = [rows[0] for rows in incidence.values() if len(rows)==1]
    if any(len(rows)>2 for rows in incidence.values()):
        raise ValueError("A malha importada tem arestas não manifold; não é possível reconstruir o fluido.")
    following = {}
    for a,b in edges:
        if a in following:
            raise ValueError("Os contornos importados precisam ser fechados e sem ramificações.")
        following[a]=b
    contours=[]
    while following:
        start=next(iter(following));vertices=[start];current=start
        while True:
            if current not in following:
                raise ValueError("O contorno importado está aberto.")
            current=following.pop(current)
            if current==start:
                break
            vertices.append(current)
        if len(vertices)<3:
            raise ValueError("Contorno importado sem área.")
        contours.append(vertices)
    if not contours:
        raise ValueError("Não há contornos para regerar a malha 2D.")
    used=sorted({i for loop in contours for i in loop})
    nodes={old:index for index,old in enumerate(used,1)}
    rows=[f"Point({nodes[i]}) = {{{points[i][0]:.17g}, {points[i][1]:.17g}, 0, {bulk:.17g}}};" for i in used]
    groups=defaultdict(list);curves={};outer_walls=[];obstacles=[];loops=[]
    overrides=project.external.get('roles',{})
    from .gmsh_import import ROLE_NAMES
    for vertices in contours:
        polygon=tuple(points[i][:2] for i in vertices)
        outer=signed_area(polygon)>0
        tags=[]
        for a,b in zip(vertices,vertices[1:]+vertices[:1]):
            tag=len(curves)+1
            curves[tag]=(points[a][:2],points[b][:2])
            rows.append(f"Line({tag}) = {{{nodes[a]}, {nodes[b]}}};")
            name=boundary.get(tuple(sorted((a,b))),'unassignedWall')
            groups[name].append(tag);tags.append(tag)
            role=overrides.get(name,ROLE_NAMES.get(name.casefold(),'wall'))
            if outer and role in ('wall','slip'):
                outer_walls.append(tag)
            elif not outer:
                obstacles.append(tag)
        loop=len(loops)+1
        rows.append(f"Curve Loop({loop}) = {{{', '.join(map(str,tags))}}};")
        loops.append((loop,polygon,outer))
    surfaces=[]
    for loop,polygon,outer in loops:
        if not outer:
            continue
        holes=[other for other,shape,is_outer in loops if not is_outer and inside(shape[0],polygon)
               and not any(is_small and small!=loop and inside(shape[0],small_polygon) and inside(small_polygon[0],polygon)
                           for small,small_polygon,is_small in loops)]
        # A fluid island inside a hole is its own positive loop and surface.
        tag=len(surfaces)+1;surfaces.append(tag)
        rows.append(f"Plane Surface({tag}) = {{{', '.join(map(str,(loop,*holes)))}}};")
    if not surfaces:
        raise ValueError("Não foi encontrado um contorno externo de fluido na malha importada.")
    for name,tags in groups.items():
        rows.append(f'Physical Curve("{name}") = {{{", ".join(map(str,tags))}}};')
    rows.append(f'Physical Surface("fluid") = {{{", ".join(map(str,surfaces))}}};')
    for name_a,name_b,shift in project.patch_pairs:
        targets=set(groups[name_b])
        for first in groups[name_a]:
            translated=tuple((p[0]+shift[0],p[1]+shift[1]) for p in curves[first])
            tolerance=max(project.geometry.length,project.geometry.height)*1e-8
            match=next((tag for tag in targets if min(
                max(math.dist(p,q) for p,q in zip(translated,curves[tag])),
                max(math.dist(p,q) for p,q in zip(translated,curves[tag][::-1])))<tolerance),None)
            if match is None:
                raise ValueError(f"Os contornos periódicos {name_a}/{name_b} não têm segmentos coincidentes por translação.")
            targets.remove(match)
            rows.append(f"Periodic Curve {{{match}}} = {{{first}}} Translate {{{shift[0]:.17g}, {shift[1]:.17g}, 0}};")
    controls,tags,minimum=size_controls(project,bulk,outer_walls,obstacles,start=1)
    rows+=controls
    if tags:
        combined=max(tags)+1
        rows.extend((f"Field[{combined}] = Min;",f"Field[{combined}].FieldsList = {{{', '.join(map(str,tags))}}};",
                     f"Background Field = {combined};"))
    rows.extend((f"Mesh.Algorithm = {GMSH_ALGORITHMS[project.mesh.gmsh_algorithm][1]};",
                 "Mesh.AlgorithmSwitchOnFailure = 0;","Mesh.SubdivisionAlgorithm = 0;","Mesh.RecombineAll = 0;",
                 "Mesh.RecombinationAlgorithm = 1;","Mesh.ElementOrder = 1;","Mesh.MshFileVersion = 2.2;","Mesh.Binary = 0;",
                 "Mesh.MeshSizeFromPoints = 0;","Mesh.MeshSizeFromCurvature = 0;","Mesh.MeshSizeExtendFromBoundary = 0;",
                 f"Mesh.MeshSizeMin = {minimum:.17g};",f"Mesh.MeshSizeMax = {bulk:.17g};"))
    if project.mesh.gmsh_quads:
        rows.append(f"Recombine Surface {{{', '.join(map(str,surfaces))}}};")
    return '\n'.join(rows)+'\n'


def remesh_import(project,parts,case,emit,cancel,executable):
    from .gmsh_import import mesh_parts,read_msh
    script=imported_geometry_script(project,*parts)
    # Input coordinates have already been converted to metres.
    path=run_gmsh(script,2,case,emit,cancel,executable)
    return mesh_parts(read_msh(path,1.0),2)
