"""Generate native OpenFOAM dictionaries and retain isolated mesh runs."""

import json
import math
import re
import shutil
import tempfile
import threading
from collections import OrderedDict
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path

from .backend import Cancelled
from .cad3d import generate_volume
from .field_data import PlanarMesh
from .geometry import FACE_NAMES, PATCH_TYPES, foam_vector
from .gmsh_mesh import generate_gmsh
from .gmsh_import import generate_import
from .local_refine import cells_near_walls
from .refinement import additional_cells
from .ogrid import mesh_contents
from .project import Project, mesh_methods, write_json
from .quality import parse_check_mesh
from .section_mesh import write_section
from .snappy import SLAB_LAYERS, analytic_surface, slab_depth, snappy_case_project, snappy_contents, stl_resolution
from .surfaces import write_stl
from .periodic_geometry import box_axes, crosses_periodic
from .periodic import order_faces


def synchronize_periodic_cut(case,project):
    """Keep matching fluid faces on the two sides of a Cartesian seam."""
    from .field_data import read_items, read_topology
    from .section_mesh import patches
    mesh=case/'constant/polyMesh'
    points,faces,owners,_=read_topology(mesh)
    spans=patches(mesh/'boundary')
    groups={name:[(owners[i],faces[i]) for i in span] for name,span in spans.items()}
    pairs=[(a,b,(*shift,0) if len(shift)==2 else shift) for a,b,shift in project.periodic_translations()]
    order_faces(groups,points,pairs)
    target=mesh/'sets/fluidCells'
    cells=set(read_items(target,lambda body:list(map(int,body.split()))))
    # At corners, removing a cell can propagate to another pair; close the set.
    changed=True
    while changed:
        changed=False
        for a,b,_ in pairs:
            for (i,_),(j,_) in zip(groups[a],groups[b]):
                if (i in cells)!=(j in cells):
                    cells.discard(i);cells.discard(j);changed=True
    target.write_text(dictionary_header('fluidCells','cellSet')+f'{len(cells)}\n(\n'+
                      '\n'.join(map(str,sorted(cells)))+'\n)\n',encoding='ascii')


def dictionary_header(name: str, field_class: str = "dictionary") -> str:
    return f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       {field_class};
    object      {name};
}}

"""


def block_mesh_dict(project: Project) -> str:
    if project.mesh.method == "ogrid":
        return dictionary_header("blockMeshDict") + mesh_contents(project)
    box = project.geometry
    slab = project.mesh.method == "snappy2d"
    nx, ny = project.mesh.nx, project.mesh.ny
    nz = SLAB_LAYERS if slab else 1 if box.planar else project.mesh.nz
    x, y, z = (format(size, ".17g") for size in (box.length, box.height, slab_depth(project) if slab else box.depth))
    faces = ("0 4 7 3", "1 2 6 5", "0 1 5 4", "3 7 6 2", "0 3 2 1", "4 5 6 7")
    patches = []
    for index, role in enumerate(project.boundaries.active(box.planar)):
        neighbour = f" neighbourPatch {FACE_NAMES[index ^ 1]};" if role == "cyclic" else ""
        patches.append(f"{FACE_NAMES[index]} {{ type {PATCH_TYPES[role]};{neighbour} faces (({faces[index]})); }}")
    if slab:
        patches.extend(f"{name} {{ type symmetryPlane; faces (({face})); }}"
                       for name, face in zip(FACE_NAMES[4:], faces[4:]))
    elif box.planar:
        patches.append("frontAndBack { type empty; faces ((0 3 2 1) (4 5 6 7)); }")
    if project.solids and project.mesh.method not in ("snappy", "snappy2d"):
        patches.append("obstacles { type wall; faces (); }")
    boundary = "\n    ".join(patches)
    grading = foam_vector((project.mesh.gx, project.mesh.gy, 1.0 if box.planar else project.mesh.gz)) \
        if project.mesh.method == "graded" else "(1 1 1)"
    return dictionary_header("blockMeshDict") + f"""scale 1;
vertices
(
    (0 0 0) ({x} 0 0) ({x} {y} 0) (0 {y} 0)
    (0 0 {z}) ({x} 0 {z}) ({x} {y} {z}) (0 {y} {z})
);
blocks
(
    hex (0 1 2 3 4 5 6 7) ({nx} {ny} {nz}) simpleGrading {grading}
);
edges ();
boundary
(
    {boundary}
);
mergePatchPairs ();
"""


def topo_set_dict(project: Project) -> str:
    box = project.geometry
    ends = (box.length, box.height, box.depth)
    cells = (project.mesh.nx, project.mesh.ny, project.mesh.nz)
    dims = 2 if box.planar else 3
    operations = [
        "{ name fluidCells; type cellSet; action new; source boxToCell; "
        f"min (0 0 0); max {foam_vector(ends)}; }}"
    ]
    for index, solid in enumerate(project.meshing_solids, 1):
        low, high = solid.bounds(box)
        for axis in range(dims):
            ratio = (project.mesh.gx, project.mesh.gy, project.mesh.gz)[axis] if project.mesh.method == "graded" else 1
            count = cells[axis]
            first = last = ends[axis] / count
            if count > 1 and ratio != 1:
                log_step = -abs(math.log(ratio)) / (count - 1)
                larger = ends[axis] * math.expm1(log_step) / math.expm1(count * log_step)
                first, last = (larger / ratio, larger) if ratio > 1 else (larger, larger * ratio)
            if not box_axes(project)[axis] and (low[axis] <= first / 2 or high[axis] >= ends[axis] - last / 2):
                raise ValueError(f"{solid.name} alcança a camada de células externa. Afaste o sólido ou refine a malha.")
        operations.append("{ name fluidCells; type cellSet; action subtract; source "
                          + solid.topo_source(box, index) + " }")
    return dictionary_header("topoSetDict") + "actions\n(\n    " + "\n    ".join(operations) + "\n);\n"


CONTROL_DICT = dictionary_header("controlDict") + """startFrom       startTime;
startTime       0;
stopAt          endTime;
endTime         1;
deltaT          1;
writeControl    timeStep;
writeInterval   1;
writeFormat     ascii;
writePrecision  12;
writeCompression off;
runTimeModifiable false;
"""

def fv_schemes(divergence: str = "default none;", ddt: str = "steadyState") -> str:
    return dictionary_header("fvSchemes") + """ddtSchemes
{
    default """ + ddt + """;
}
gradSchemes
{
    default Gauss linear;
}
divSchemes
{
    """ + divergence + """
}
laplacianSchemes
{
    default Gauss linear corrected;
}
interpolationSchemes
{
    default linear;
}
snGradSchemes
{
    default corrected;
}
"""

FV_SOLUTION = dictionary_header("fvSolution") + """solvers
{
}
"""
POLYMESH_FILES = ("points", "faces", "owner", "neighbour", "boundary")


def prepare_xy_refinement(case, selected):
    name = "foamstudioAdapt"
    sets = case / "constant/polyMesh/sets"
    sets.mkdir(exist_ok=True)
    labels = "\n".join(map(str, selected))
    (sets / name).write_text(dictionary_header(name, "cellSet") + f"{len(selected)}\n(\n{labels}\n)\n", encoding="ascii")
    controls = dictionary_header("refineMeshDict") + f"""set {name};
coordinateSystem global;
globalCoeffs
{{
    tan1 (1 0 0);
    tan2 (0 1 0);
}}
directions (tan1 tan2);
useHexTopology false;
geometricCut false;
writeMesh false;
"""
    (case / "system/refineMeshDict").write_text(controls, encoding="ascii")


def prepare_case(case: Path, project: Project) -> None:
    project = snappy_case_project(project)
    if project.mesh.method not in mesh_methods(project.geometry.planar, imported=project.external is not None,
                                               legacy=project.mesh.method):
        dimension = "3D" if project.geometry.planar else "2D"
        raise ValueError(f"O método de malha selecionado só aceita geometrias {dimension}.")
    if project.mesh.method == "local" and (not project.geometry.planar or not (
            project.solids or project.refinement_regions or project.mesh.refine_outer_walls)):
        raise ValueError("Refino local requer um domínio 2D com obstáculos, paredes refinadas ou regiões de refino.")
    slab = project.mesh.method == "snappy2d"
    if slab:
        if not project.geometry.planar or not project.solids or min(project.mesh.nx, project.mesh.ny) < 2:
            raise ValueError("A seção snappy requer um domínio 2D, ao menos um obstáculo e duas células por eixo XY.")
        if project.mesh.nx * project.mesh.ny * SLAB_LAYERS > 2_147_483_647:
            raise ValueError("A malha da lâmina excede o intervalo de índices de 32 bits.")
    system = case / "system"
    system.mkdir(parents=True, exist_ok=True)
    dictionaries = {
        "controlDict": CONTROL_DICT,
        "fvSchemes": fv_schemes(),
        "fvSolution": FV_SOLUTION,
    }
    if project.mesh.method in ("gmsh", "gmsh3d", "external"):
        for name, content in dictionaries.items():
            (system / name).write_text(content, encoding="ascii", newline="\n")
        return
    dictionaries["blockMeshDict"] = block_mesh_dict(project)
    if project.mesh.method in ("snappy", "snappy2d"):
        if not slab and (project.geometry.planar or not project.solids
                         or min(project.mesh.nx, project.mesh.ny, project.mesh.nz) < 2):
            raise ValueError("snappyHexMesh requer um domínio 3D, um obstáculo e pelo menos duas células em cada eixo.")
        topo_set_dict(project)
        dictionaries["snappyHexMeshDict"] = dictionary_header("snappyHexMeshDict") + snappy_contents(project)
    elif project.solids and project.mesh.method != "ogrid":
        dictionaries["topoSetDict"] = topo_set_dict(project)
    for index, solid in enumerate(project.meshing_solids, 1):
        if slab and solid.kind != "circle":
            surfaces = case / "constant" / "triSurface"
            surfaces.mkdir(parents=True, exist_ok=True)
            write_stl(surfaces / f"solid_{index}.stl", solid, replace(project.geometry, depth=slab_depth(project)),
                      samples=128, padding=1.0)
        elif project.mesh.method == "snappy" and analytic_surface(solid, project.geometry, f"solid_{index}"):
            continue
        elif project.mesh.method not in ("ogrid", "snappy2d") and (project.mesh.method == "snappy"
                or solid.kind in ("ellipse", "triangle", "cone", "prism", "ellipsoid")
                or (solid.angle and solid.kind in ("rectangle", "box"))):
            surfaces = case / "constant" / "triSurface"
            surfaces.mkdir(parents=True, exist_ok=True)
            options = stl_resolution(project, solid) if project.mesh.method == "snappy" else {}
            write_stl(surfaces / f"solid_{index}.stl", solid, project.geometry, **options)
    if slab:
        for index,region in enumerate(project.refinement_regions,1):
            if region.enabled and region.shape.kind!='circle':
                surfaces=case/'constant/triSurface';surfaces.mkdir(parents=True,exist_ok=True)
                write_stl(surfaces/f"refine_region_{index}.stl",region.shape,
                          replace(project.geometry,depth=slab_depth(project)),samples=96,padding=1.0)
    for name, content in dictionaries.items():
        (system / name).write_text(content, encoding="ascii", newline="\n")


def new_run(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ-")
    return Path(tempfile.mkdtemp(prefix=timestamp, dir=directory))


def run_case_command(case: Path, backend, args, emit, cancel, *, log_dir=None) -> int:
    command = args[3] if args[0] == "mpirun" else args[-1] if args[0] == "gpu" else args[0]
    with ((log_dir or case) / f"{command}.log").open("a" if log_dir else "w", encoding="utf-8") as file:
        def relay(line):
            file.write(line)
            file.flush()
            emit(line)

        relay(f"$ {' '.join(args)}\n")
        return backend.run(args, case, relay, cancel)


def run_mesh(project_path: Path, project: Project, backend, emit, cancel, *, gmsh_executable=None) -> Path:
    case = new_run(project_path.parent / f"{project_path.stem}-cases")
    prepare_case(case, project)
    project.save(case / "input.json")
    project = snappy_case_project(project)
    if project.mesh.method == "snappy":
        write_json(case / "snappy_obstacles.json", [solid.name for solid in project.meshing_solids])
    engine = {
        "version": f"v{backend.version}", "distro": backend.distro, "bashrc": backend.bashrc,
    }
    slab = None
    if project.mesh.method == "snappy2d":
        previous = latest_report(project_path, project, backend.version)
        if previous and previous[1]["status"] == "Reprovada" and any(
            "Concave cells" in message for message in previous[1]["messages"]
        ):
            candidate = previous[0] / "snappy3d-polyMesh"
            if all((candidate / name).is_file() for name in POLYMESH_FILES):
                slab = candidate
                engine["slab_run"] = previous[0].name
    write_json(case / "engine.json", engine)
    emit(f"\nCaso: {case}\n")

    poly_mesh = case / "constant" / "polyMesh"
    if project.mesh.method == "gmsh":
        generate_gmsh(project, case, poly_mesh, dictionary_header, emit, cancel, gmsh_executable)
    elif project.mesh.method == "gmsh3d":
        generate_volume(project, case, poly_mesh, dictionary_header, emit, cancel, gmsh_executable)
    elif project.mesh.method == "external":
        generate_import(project, case, poly_mesh, dictionary_header, emit, cancel, gmsh_executable)
    elif slab:
        if cancel.is_set():
            raise Cancelled("Execução cancelada.")
        emit(f"Reextraindo a lâmina 3D de {slab.parent.name}.\n")
        poly_mesh.mkdir(parents=True)
        for name in POLYMESH_FILES:
            shutil.copy2(slab / name, poly_mesh / name)
    elif run_case_command(case, backend, ["blockMesh"], emit, cancel):
        raise RuntimeError(f"blockMesh falhou. Consulte {case / 'blockMesh.log'}.")
    if any(not (poly_mesh / name).is_file() for name in POLYMESH_FILES):
        raise RuntimeError(f"O gerador terminou com arquivos polyMesh ausentes em {case}.")
    if project.mesh.method == "local" or (project.geometry.planar and project.mesh.method in ('uniform','graded') and
                                          (project.refinement_regions or project.mesh.refine_outer_walls)):
        topology = PlanarMesh.load(poly_mesh)
        targets=[r.cell_size for r in project.refinement_regions if r.enabled]
        if project.mesh.refine_outer_walls and project.mesh.outer_wall_size:
            targets.append(project.mesh.outer_wall_size)
        base=max((max(box[2]-box[0],box[3]-box[1]) for box in topology.rectangles),
                 default=max(project.geometry.length/project.mesh.nx,project.geometry.height/project.mesh.ny))
        passes=max(project.mesh.refinement,math.ceil(math.log2(base/min(targets)))+1 if targets else 0)
        if passes>10:
            raise ValueError("O tamanho solicitado exigiria mais de dez níveis de refino. Aumente a resolução de base ou o tamanho local.")
        for level in range(1, passes + 1):
            selected=set(cells_near_walls(project,topology.rectangles,cancel)) if (
                project.mesh.method=='local' and project.mesh.refine_obstacles and level<=project.mesh.refinement) else set()
            selected.update(additional_cells(project,topology.rectangles,level=level-1))
            selected=sorted(selected)
            if cancel.is_set():
                raise Cancelled("Execução cancelada.")
            if not selected:
                if level==1 and project.mesh.method=='local' and not project.refinement_regions and not project.mesh.refine_outer_walls:
                    raise RuntimeError("Nenhuma célula selecionada para refino. Verifique a faixa e os obstáculos.")
                break
            if topology.count + 3 * len(selected) > 2_147_483_647:
                raise RuntimeError("O refino local excederia o limite de células.")
            prepare_xy_refinement(case, selected)
            emit(f"Refino local 2D · nível {level} · {len(selected)} de {topology.count} células selecionadas.\n")
            if run_case_command(case, backend, ["refineMesh", "-overwrite"], emit, cancel, log_dir=case):
                raise RuntimeError(f"refineMesh falhou. Consulte {case / 'refineMesh.log'}.")
            refined = PlanarMesh.load(poly_mesh)
            if refined.count <= topology.count:
                raise RuntimeError(f"refineMesh não aumentou o número de células. Consulte {case / 'refineMesh.log'}.")
            topology = refined
            (case / "0/polyMesh/cellMap").unlink(missing_ok=True)
        if project.refinement_regions or project.mesh.refine_outer_walls:
            # refineMesh can leave collinear side faces at size transitions.
            # Re-extrude convex footprints to satisfy checkMesh face-plane tests.
            from .adaptive_planar import PlanarLevel
            from .section_mesh import split_cell,write_planar
            planar=PlanarLevel.load(poly_mesh)
            cells=[part for cell in planar.cells for part in split_cell(cell,planar.points)]
            if len(cells)!=len(planar.cells):
                types={name:role for name,role,_ in project.boundary_specs()}
                with tempfile.TemporaryDirectory(prefix='planar-repair-',dir=case) as temporary:
                    repaired=Path(temporary)/'polyMesh'
                    write_planar(project,repaired,dictionary_header,planar.points,cells,planar.boundary,types)
                    for name in POLYMESH_FILES:
                        shutil.copy2(repaired/name,poly_mesh/name)
                emit(f"Transições de refino reconstruídas: {len(planar.cells)} → {len(cells)} células convexas.\n")
    if project.mesh.method in ("snappy", "snappy2d"):
        if not slab and run_case_command(case, backend, ["snappyHexMesh", "-overwrite"], emit, cancel):
            raise RuntimeError(f"snappyHexMesh falhou. Consulte {case / 'snappyHexMesh.log'}.")
        data = (poly_mesh / "boundary").read_text(encoding="ascii")
        for index in range(1, len(project.meshing_solids) + 1):
            if not re.search(rf"(?m)^\s*solid_{index}\s*\{{[^{{}}]*\bnFaces\s+[1-9]\d*\s*;", data):
                raise RuntimeError(f"snappyHexMesh não produziu a parede solid_{index}. Revise a resolução inicial.")
        if project.mesh.method == "snappy2d":
            count, repaired, original_count = write_section(project, poly_mesh, dictionary_header)
            emit(f"Seção 2D extraída · {count} células · uma camada em Z.\n")
            if repaired:
                emit(f"Corrigidas {repaired} células de transição · {original_count} → {count} células.\n")
    elif project.solids and project.mesh.method not in ("ogrid", "gmsh", "gmsh3d"):
        for args in (["topoSet", "-constant"], ["subsetMesh", "fluidCells", "-overwrite", "-patch", "obstacles"]):
            if args[0]=='subsetMesh' and crosses_periodic(project):
                synchronize_periodic_cut(case,project)
            if run_case_command(case, backend, args, emit, cancel):
                raise RuntimeError(f"{args[0]} falhou. Consulte {case / (args[0] + '.log')}.")
        boundary_file = poly_mesh / "boundary"
        data = boundary_file.read_text(encoding="ascii")
        patch = re.search(r"(?m)^\s*obstacles\s*\{([^{}]*)\}", data)
        if not patch or not re.search(r"\bnFaces\s+[1-9]\d*;", patch[1]):
            raise RuntimeError("Nenhuma parede interna foi produzida. Aumente os sólidos ou refine a malha.")
        if not re.search(r"\btype\s+wall;", patch[1]):
            start, end = patch.span(1)
            boundary_file.write_text(data[:start] + re.sub(r"\btype\s+\w+;", "type wall;", patch[1]) + data[end:],
                                     encoding="ascii", newline="\n")
    try:
        code = run_case_command(case, backend, ["checkMesh", "-constant", "-allTopology", "-allGeometry"], emit, cancel)
    except (OSError, RuntimeError) as error:
        if project.mesh.method != "external" or isinstance(error, Cancelled):
            raise
        code = 1
        with (case / "checkMesh.log").open("a", encoding="utf-8") as log:
            log.write(f"--> FOAM FATAL: {error}\n")
        emit(f"Malha importada. Verificação indisponível: {error}\n")
    output = (case / "checkMesh.log").read_text(encoding="utf-8")
    write_json(case / "quality.json", asdict(parse_check_mesh(output, code)))
    return case


_REPORT_ENTRY_CACHE = OrderedDict()
_REPORT_LOOKUP_CACHE = OrderedDict()
_REPORT_CACHE_LOCK = threading.RLock()


def _mesh_cache_key(project: Project):
    types = tuple(PATCH_TYPES[role] for role in project.boundaries.active(project.geometry.planar))
    return (
        project.geometry,
        project.mesh,
        project.solids,
        project.refinement_regions,
        project.patch_pairs,
        types,
        project.profile,
        json.dumps(project.external, sort_keys=True) if project.external is not None else None,
        (project.parts, project.volume_roles) if project.mesh.method in ("gmsh3d", "snappy") else None,
    )


def _load_report_entry(report: Path):
    stat = report.stat()
    key = (str(report), stat.st_mtime_ns, stat.st_size)
    with _REPORT_CACHE_LOCK:
        cached = _REPORT_ENTRY_CACHE.get(key)
        if cached is not None:
            _REPORT_ENTRY_CACHE.move_to_end(key)
            return cached
    engine = json.loads((report.parent / "engine.json").read_text(encoding="utf-8"))
    input_project = Project.load(report.parent / "input.json")
    quality = json.loads(report.read_text(encoding="utf-8"))
    entry = (engine["version"], input_project, quality)
    with _REPORT_CACHE_LOCK:
        _REPORT_ENTRY_CACHE[key] = entry
        if len(_REPORT_ENTRY_CACHE) > 256:
            _REPORT_ENTRY_CACHE.popitem(last=False)
    return entry


def latest_report(project_path: Path, project: Project, version: str) -> tuple[Path, dict] | None:
    runs = project_path.parent / f"{project_path.stem}-cases"
    reports = sorted(runs.glob("*/quality.json"), reverse=True)
    if not reports:
        return None
    stamp = tuple((report.parent.name, report.stat().st_mtime_ns) for report in reports)
    lookup_key = (str(project_path), version, _mesh_cache_key(project), stamp)
    with _REPORT_CACHE_LOCK:
        cached = _REPORT_LOOKUP_CACHE.get(lookup_key)
        if cached is not None or lookup_key in _REPORT_LOOKUP_CACHE:
            _REPORT_LOOKUP_CACHE.move_to_end(lookup_key)
            return cached
    found = None
    expected_version = f"v{version}"
    for report in reports:
        engine_version, input_project, quality = _load_report_entry(report)
        if engine_version == expected_version and project.same_mesh(input_project):
            found = (report.parent, quality)
            break
    with _REPORT_CACHE_LOCK:
        _REPORT_LOOKUP_CACHE[lookup_key] = found
        if len(_REPORT_LOOKUP_CACHE) > 64:
            _REPORT_LOOKUP_CACHE.popitem(last=False)
    return found
