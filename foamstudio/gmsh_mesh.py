"""Generate planar Gmsh meshes and extrude them into OpenFOAM cells."""

import importlib.util
import math
import os
import shlex
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from .backend import Cancelled
from .geometry import FACE_NAMES
from .project import GMSH_ALGORITHMS
from .section_mesh import signed_area, split_cell, write_planar
from .surfaces import section
from .refinement import size_controls
from .periodic_geometry import crosses_periodic, fluid_loops, domain_contour, image_rows
from .planar import area, inside


def circular_runs(path, names, circles, tolerance):
    """Recover exact arcs only on unchanged stretches of a periodic circle.

    Keep mixed polygon intersections on their original chords.
    """
    # The overlay finds intersections on sampled chords. At a junction
    # between two circular walls restore their analytic intersection.
    path = list(path)
    for i, name in enumerate(names):
        if name == names[i-1] or name not in circles or names[i-1] not in circles:
            continue
        candidates = []
        for (x,y), r in circles[names[i-1]]:
            for (u,v), s in circles[name]:
                d = math.hypot(u-x,v-y)
                if not abs(r-s) < d < r+s:
                    continue
                a = (r*r - s*s + d*d)/(2*d)
                h = math.sqrt(max(0, r*r - a*a))
                dx,dy = (u-x)/d,(v-y)/d
                for sign in (-1,1):
                    q = (x+a*dx-sign*h*dy,y+a*dy+sign*h*dx)
                    if math.dist(q,path[i]) < min(r,s)*.025:
                        candidates.append(q)
        if candidates:
            path[i] = min(candidates,key=lambda q:math.dist(q,path[i]))
    path = tuple(path)
    ends = (*path[1:], path[0])
    centers = []
    for name, a, b in zip(names, path, ends):
        center = next((c for c, radius in circles.get(name, ())
                       if abs(math.dist(a, c)-radius) <= tolerance
                       and abs(math.dist(b, c)-radius) <= tolerance), None)
        centers.append(center)
    first = next((i for i, c in enumerate(centers)
                  if (names[i-1], centers[i-1]) != (names[i], c)), 0)
    path = path[first:] + path[:first]
    names = names[first:] + names[:first]
    centers = centers[first:] + centers[:first]
    vertices, labels, arcs = [], [], []
    i = 0
    while i < len(path):
        center = centers[i]
        j = i + 1
        if center is not None:
            while j < len(path) and centers[j] == center and names[j] == names[i]:
                j += 1
        # Each built-in Gmsh arc must be shorter than pi. Split evenly,
        # including the small caps at a periodic cut.
        span = sum(math.dist(path[k], path[(k+1) % len(path)]) for k in range(i,j))
        count = min(j-i, max(2, math.ceil(span / (math.pi/2 * math.dist(path[i],center))))) if center else 1
        for n in range(count):
            vertices.append(path[i + round(n*(j-i)/count)])
            labels.append(names[i])
            arcs.append(center)
        i = j
    return tuple(vertices), labels, arcs


def wrapped_geometry(project, point, loop, limit_short_edges, wall, bulk):
    """Build open notches at periodic cuts, keeping their obstacle patch names."""
    contours=fluid_loops(project)
    if not contours:raise ValueError('Os obstáculos ocuparam todo o domínio fluido.')
    groups=defaultdict(list);segments={};positive=[];holes=[]
    contour=domain_contour(project);epsilon=max(project.geometry.length,project.geometry.height)*1e-12
    def snap(p):
        for a,b in zip(contour,(*contour[1:],contour[0])):
            delta=tuple(y-x for x,y in zip(a,b));length=sum(v*v for v in delta)
            t=sum((v-x)*d for v,x,d in zip(p,a,delta))/length
            q=tuple(x+min(1,max(0,t))*d for x,d in zip(a,delta))
            if math.dist(p,q)<=epsilon:return q
        return p
    circles = defaultdict(list)
    for index, image in image_rows(project):
        if image.kind == "circle":
            circles[f"solid_{index+1}"].append(((image.x,image.y),image.a))
    center_ids = {}
    for i,(path,names) in enumerate(contours,1):
        path=tuple(map(snap,path))
        original = path
        path, names, arcs = circular_runs(path, names, circles, epsilon)
        for center in arcs:
            if center and center not in center_ids:
                center_ids[center] = point(*center)
        tags=loop([point(x,y) for x,y in path], arcs=[center_ids.get(c) for c in arcs])
        for tag,name,a,b in zip(tags,names,path,(*path[1:],path[0])):
            groups[name].append(tag);segments[tag]=(a,b)
            limit_short_edges((a,b),(tag,),wall if name.startswith('solid_') else bulk)
            if name in circles and project.mesh.refine_obstacles:
                target = circles[name][0][1] / 4
                if target < wall:
                    limit_short_edges((a,b),(tag,),wall, curvature=target)
        (positive if area(original)>0 else holes).append((i,original))
    surfaces=[]
    for tag,(_,path) in enumerate(positive,1):
        rings=[positive[tag-1][0],*(i for i,hole in holes if inside(hole[0],path))]
        surfaces.append(f'Plane Surface({tag}) = {{{", ".join(map(str,rings))}}};')
    face_tags={name:tags for name,tags in groups.items() if not name.startswith('solid_')}
    constraints=[];tolerance=max(project.geometry.length,project.geometry.height)*1e-8
    for a,b,(dx,dy) in project.periodic_translations():
        unused=set(face_tags.get(b,()))
        for master in face_tags.get(a,()):
            target=[(p[0]+dx,p[1]+dy) for p in segments[master]]
            slave=next((tag for tag in unused if all(any(math.dist(p,q)<=tolerance for q in segments[tag]) for p in target)),None)
            if slave is None:raise ValueError(f'Os recortes dos obstáculos não coincidem no par periódico {a}/{b}.')
            unused.remove(slave)
            constraints.append(f'Periodic Curve {{{slave}}} = {{{master}}} Translate {{{dx:.17g}, {dy:.17g}, 0}};')
        if unused:raise ValueError(f'Os recortes dos obstáculos não coincidem no par periódico {a}/{b}.')
    return (surfaces,list(range(1,len(positive)+1)),
            [f'Physical Curve("{name}") = {{{", ".join(map(str,tags))}}};' for name,tags in groups.items()],
            face_tags,[tag for name,tags in groups.items() if name.startswith('solid_') for tag in tags],constraints)


def geometry_script(project):
    box, mesh = project.geometry, project.mesh
    if not box.planar:
        raise ValueError("O motor Gmsh integrado gera malhas para projetos 2D.")
    bulk = mesh.gmsh_size or max(box.length, box.height) / 60
    circle_sizes = [s.a / 4 for s in project.solids if s.kind == "circle"]
    wall = mesh.gmsh_wall_size or min([bulk / 3, *circle_sizes])
    if project.solids and mesh.refine_obstacles and wall > bulk:
        raise ValueError("O tamanho junto ao sólido deve ser menor ou igual ao tamanho no fluido.")
    points, curves, loops, groups = [], [], [], []
    short_edges = defaultdict(list)

    def point(x, y):
        points.append(f"Point({len(points) + 1}) = {{{x:.17g}, {y:.17g}, 0, {bulk:.17g}}};")
        return len(points)

    def loop(vertices, kind="Line", center=None, major=None, hole=False, handles=(), arcs=()):
        tags = []
        for index, (a, b) in enumerate(zip(vertices, vertices[1:] + vertices[:1])):
            primitive = kind
            if arcs and arcs[index]:
                primitive, nodes = "Circle", (a, arcs[index], b)
            elif handles and handles[index]:
                nodes = (a, *(point(x, y) for x, y in handles[index]), b)
                primitive = "Bezier"
            else:
                nodes = (a, b) if center is None else (a, center, b) if major is None else (a, center, major, b)
            curves.append(f"{primitive}({len(curves) + 1}) = {{{', '.join(map(str, nodes))}}};")
            tags.append(len(curves))
        order = [-tag for tag in reversed(tags)] if hole else tags
        loops.append(f"Curve Loop({len(loops) + 1}) = {{{', '.join(map(str, order))}}};")
        return tags

    def limit_short_edges(vertices, tags, size, curvature=None):
        if curvature:
            # Group comparable radii to avoid one Distance field per particle.
            short_edges[2.0**math.floor(math.log2(curvature))].extend(tags)
            return
        # Keep each physical boundary intact. Fine sizing near a short edge
        # avoids a thin cell joining that edge directly to the coarser mesh.
        for a, b, tag in zip(vertices, vertices[1:] + vertices[:1], tags):
            length = math.dist(a, b)
            if 0 < length < size / 8:
                _, exponent = math.frexp(length / size)
                short_edges[math.ldexp(size, exponent - 1)].append(tag)

    wrapped=crosses_periodic(project)
    if wrapped:
        surfaces,fluid_tags,groups,face_tags,solid_curves,constraints=wrapped_geometry(project,point,loop,limit_short_edges,wall,bulk)
    if not wrapped:
        contour = project.profile.points if project.profile else ((0, 0), (box.length, 0), (box.length, box.height), (0, box.height))
        outer = loop([point(x, y) for x, y in contour], handles=project.profile.handles if project.profile else ())
        if project.profile:
            limit_short_edges(contour, outer, bulk)
        face_tags = ({f"face_{i + 1}": tag for i, tag in enumerate(outer)} if project.profile else
                     dict(zip(FACE_NAMES, (4, 2, 1, 3))))
        for name, tag in face_tags.items():
            groups.append(f'Physical Curve("{name}") = {{{tag}}};')
        solid_curves = []
        for i, solid in enumerate(project.solids, 1):
            if solid.kind in ("circle", "ellipse"):
                b = solid.a if solid.kind == "circle" else solid.b
                vertices = [point(*solid.rotate_xy(p)) for p in ((solid.x + solid.a, solid.y), (solid.x, solid.y + b),
                                                               (solid.x - solid.a, solid.y), (solid.x, solid.y - b))]
                center = point(solid.x, solid.y)
                is_circle = math.isclose(solid.a, b, rel_tol=1e-13)
                tags = loop(vertices, "Circle" if is_circle else "Ellipse", center,
                            None if is_circle else vertices[0 if solid.a >= b else 1], hole=True)
            else:
                vertices = section(solid)
                tags = loop([point(x, y) for x, y in vertices], hole=True)
                limit_short_edges(vertices, tags, wall)
            names = solid.groups(i)
            if len(names) > 1:
                groups.extend(f'Physical Curve("{name}") = {{{tag}}};' for name, tag in zip(names, tags))
            else:
                groups.append(f'Physical Curve("solid_{i}") = {{{", ".join(map(str, tags))}}};')
            solid_curves.extend(tags)
        surfaces=[f"Plane Surface(1) = {{{', '.join(map(str, range(1, len(loops) + 1)))}}};"]
        fluid_tags=[1]
    controls = [
        *surfaces,
        f'Physical Surface("fluid") = {{{", ".join(map(str,fluid_tags))}}};',
        f"Mesh.Algorithm = {GMSH_ALGORITHMS[mesh.gmsh_algorithm][1]};",
        "Mesh.AlgorithmSwitchOnFailure = 0;",
        # Installed Gmsh preferences must not silently subdivide/recombine this case.
        "Mesh.SubdivisionAlgorithm = 0;", "Mesh.RecombineAll = 0;",
        "Mesh.RecombinationAlgorithm = 1;",
        "Mesh.ElementOrder = 1;", "Mesh.MshFileVersion = 2.2;", "Mesh.Binary = 0;",
        "Mesh.MeshSizeFromPoints = 0;", "Mesh.MeshSizeFromCurvature = 0;", "Mesh.MeshSizeExtendFromBoundary = 0;",
        f"Mesh.MeshSizeMax = {bulk:.17g};",
        f"Mesh.MeshSizeMin = {min(short_edges, default=wall if solid_curves else bulk):.17g};",
    ]
    if wrapped:
        controls.extend(constraints)
        if circle_sizes:
            controls.append("Mesh.MinimumCirclePoints = 24;")
    else:
        for a, b, (dx, dy) in project.periodic_translations():
            controls.append(f"Periodic Curve {{{face_tags[b]}}} = {{{face_tags[a]}}} Translate {{{dx:.17g}, {dy:.17g}, 0}};")
    fields = []
    if solid_curves and mesh.refine_obstacles:
        controls.extend(("Field[1] = Distance;", f"Field[1].CurvesList = {{{', '.join(map(str, solid_curves))}}};",
                         "Field[1].Sampling = 150;", "Field[2] = Threshold;", "Field[2].InField = 1;",
                         f"Field[2].SizeMin = {wall:.17g};", f"Field[2].SizeMax = {bulk:.17g};",
                         f"Field[2].DistMin = {mesh.refine_band / 4:.17g};",
                         f"Field[2].DistMax = {mesh.refine_band:.17g};"))
        fields.append(2)
    for distance, (size, tags) in zip(range(3, 3 + 2 * len(short_edges), 2), sorted(short_edges.items())):
        # Use two field tags per size class and keep the growth rate local.
        threshold = distance + 1
        controls.extend((
            f"Field[{distance}] = Distance;",
            f"Field[{distance}].CurvesList = {{{', '.join(map(str, tags))}}};",
            f"Field[{threshold}] = Threshold;",
            f"Field[{threshold}].InField = {distance};",
            f"Field[{threshold}].SizeMin = {size:.17g};",
            f"Field[{threshold}].SizeMax = {bulk:.17g};",
            f"Field[{threshold}].DistMin = {size:.17g};",
            f"Field[{threshold}].DistMax = {size + 2.5 * (bulk - size):.17g};",
        ))
        fields.append(threshold)
    roles = {name:role for name,role,_ in project.boundary_specs()}
    walls = [tag for name,tags in face_tags.items() if roles.get(name) in ('wall','slip')
             for tag in (tags if wrapped else (tags,))]
    additional,extra_tags,minimum = size_controls(project,bulk,walls,start=max(1000,max(fields,default=0)+1))
    controls.extend(additional)
    fields.extend(extra_tags)
    controls.append(f"Mesh.MeshSizeMin = {min(minimum,wall if solid_curves and mesh.refine_obstacles else bulk,*short_edges):.17g};")
    if len(fields) > 1:
        combined = fields[-1] + 1
        controls.extend((f"Field[{combined}] = Min;",
                         f"Field[{combined}].FieldsList = {{{', '.join(map(str, fields))}}};"))
        controls.append(f"Background Field = {combined};")
    elif fields:
        controls.append(f"Background Field = {fields[0]};")
    if mesh.gmsh_quads:
        controls.append(f'Recombine Surface {{{", ".join(map(str,fluid_tags))}}};')
    return "\n".join(points + curves + loops + groups + controls) + "\n"


def read_msh(path, project):
    lines = path.read_text(encoding="utf-8").splitlines()

    def records(name):
        start = lines.index("$" + name)
        return lines[start + 2:lines.index("$End" + name, start + 2)]

    try:
        physical = {(int(dim), int(tag)): name for dim, tag, name in map(shlex.split, records("PhysicalNames"))}
        nodes = {}
        for row in records("Nodes"):
            tag, x, y, z = row.split()
            point = tuple(map(float, (x, y, z)))
            if not all(map(math.isfinite, point)) or abs(point[2]) > 1e-9 * max(project.geometry.length, project.geometry.height):
                raise ValueError("A malha Gmsh não está no plano XY.")
            nodes[int(tag)] = point[:2]
        cells, edges = [], {}
        for row in records("Elements"):
            _, kind, tags, *values = map(int, row.split())
            labels = tuple(values[tags:])
            if kind == 1:
                edges[tuple(sorted(labels))] = physical[(1, values[0])]
            elif kind in (2, 3) and physical[(2, values[0])] == "fluid":
                coords = tuple(nodes[p] for p in labels)
                area = signed_area(coords)
                if not math.isfinite(area) or not area:
                    raise ValueError("O Gmsh produziu uma célula sem área.")
                cells.append(labels if area > 0 else labels[::-1])
    except (KeyError, IndexError) as error:
        raise ValueError("O arquivo Gmsh tem conectividade ou grupos físicos incompletos.") from error
    if not cells:
        raise ValueError("O Gmsh não gerou células no domínio de fluido.")
    used = sorted({label for cell in cells for label in cell})
    index = {label: i for i, label in enumerate(used)}
    xy = [nodes[label] for label in used]
    destinations = {tuple(index[p] for p in edge): name for edge, name in edges.items() if all(p in index for p in edge)}
    types = {name: role for name, role, _ in project.boundary_specs()}
    tolerance = 1e-8 * max(project.geometry.length, project.geometry.height)
    for a, b, shift in project.periodic_translations():
        key=lambda p:tuple(round(v/tolerance) for v in p)
        spans = [sorted((tuple(sorted(((xy[p][0] - dx, xy[p][1] - dy) for p in edge),key=key))
                        for edge, name in destinations.items() if name == patch)
                        ,key=lambda edge:tuple(map(key,edge)))
                 for patch, (dx, dy) in ((a, (0, 0)), (b, shift))]
        if len(spans[0]) != len(spans[1]) or any(max(math.dist(p, q), math.dist(r, s)) > tolerance
                                                 for (p, r), (q, s) in zip(*spans)):
            raise ValueError(f"O Gmsh gerou faces não coincidentes no par periódico {a}/{b}.")
    polygons = [part for cell in cells for part in split_cell(tuple(index[p] for p in cell), xy)]
    if project.periodic_translations():
        polygons = split_corner_triangles(xy, polygons, destinations, types)
    return xy, polygons, destinations, types


def split_corner_triangles(xy, polygons, boundary, types):
    """Give corner prisms two internal neighbours without moving patch edges."""
    result = []
    for cell in polygons:
        if len(cell) == 3:
            sides = tuple(zip(cell, cell[1:]+cell[:1]))
            walls = sum(types.get(boundary.get((min(a,b),max(a,b)))) in ("wall","slip") for a,b in sides)
            if walls == 2:
                center = len(xy)
                xy.append(tuple(sum(coords)/3 for coords in zip(*(xy[i] for i in cell))))
                result.extend((a,b,center) for a,b in sides)
                continue
        result.append(cell)
    return result


def generate_gmsh(project, case, output, header, emit, cancel, executable=None):
    emit(f"Gerando malha Gmsh · {GMSH_ALGORITHMS[project.mesh.gmsh_algorithm][0]}\n")
    if project.mesh.gmsh_size > min(project.geometry.length, project.geometry.height):
        emit("Aviso: o tamanho geral em metros supera a menor dimensão do domínio. Confira as unidades na aba Malha.\n")
    script = geometry_script(project)
    if "Mesh.MinimumCirclePoints" in script:
        emit("Contorno periódico 2D com arcos de círculo e controle local de curvatura.\n")
    results = run_gmsh(script, 2, case, emit, cancel, executable)
    emit("Convertendo a malha 2D para o OpenFOAM…\n")
    write_planar(project, output, header, *read_msh(results, project))


def run_gmsh(script, dimension, case, emit, cancel, executable=None):
    if cancel.is_set():
        raise Cancelled("Execução cancelada.")
    source, results = case / "geometry.geo", case / "geometry.msh"
    source.write_text(script, encoding="ascii")
    binary = executable or os.environ.get("FOAMSTUDIO_GMSH") or shutil.which("gmsh")
    if binary:
        command = [str(Path(binary).resolve()) if Path(binary).is_file() else binary, source.name,
                   f"-{dimension}", "-format", "msh2", "-o", results.name, "-nopopup"]
    elif importlib.util.find_spec("gmsh"):
        command = [sys.executable, "-c",
                   f"import gmsh; gmsh.initialize(); gmsh.open('geometry.geo'); gmsh.model.mesh.generate({dimension}); "
                   "gmsh.write('geometry.msh'); gmsh.finalize()"]
    else:
        raise RuntimeError("Selecione o executável Gmsh na aba Malha ou instale o pacote Python com pip install gmsh.")
    execute_gmsh(command, case, results, emit, cancel)
    return results


def execute_gmsh(command, case, results, emit, cancel):
    logfile = case / "gmsh.log"
    with logfile.open("wb") as log, logfile.open("rb") as reader:
        pending = b""

        def forward(final=False):
            nonlocal pending
            pending += reader.read()
            if final:
                chunk, pending = pending, b""
            else:
                end = pending.rfind(b"\n") + 1
                chunk, pending = pending[:end], pending[end:]
            if chunk:
                emit(chunk.decode("utf-8", errors="replace").replace("\r\n", "\n"))

        with subprocess.Popen(command, cwd=case, stdout=log, stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
            while process.poll() is None:
                forward()
                if cancel.wait(.1):
                    process.kill()
                    raise Cancelled("Geração Gmsh cancelada.")
            forward(final=True)
    if process.returncode or not results.is_file():
        raise RuntimeError(f"O Gmsh não gerou a malha. Consulte {logfile}.")
