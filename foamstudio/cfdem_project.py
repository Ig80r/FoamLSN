"""Attach CFDEM and LIGGGHTS to a checked FoamLSN CFD project."""

import json
import math
import re
import shutil
from collections import defaultdict
from decimal import Decimal
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from .backend import Cancelled
from .cfdem import run_profile, run_smoke
from .cfdem_periodic import canonical_position, image_distance, nearby_images, periodic_axes
from .periodic_geometry import crosses_periodic
from .cfdem_sizing import COUPLING_LABELS, coupling_regime, dem_sizing
from .exchange import cross, mesh_triangles, normal, write_triangles
from .geometry import foam_vector
from .mesh import dictionary_header, latest_report, new_run
from .project import Project, write_json
from .gravity import dem_gravity, gravity_field
from .flow_models import availability
from .particle_insertion import insertion_plan, write_insertion_schedule
from .simulation import prepare_simulation
from .volume_view import VolumeMesh


def validate_coupled_project(project):
    flow = project.flow
    reason=availability(flow.model,planar=project.geometry.planar,coupled=True)
    if reason:raise ValueError(reason)
    if not flow.transient:
        raise ValueError("Selecione Transiente no Solver para executar o CFD–DEM.")
    if flow.adaptive or flow.courant_controlled or flow.use_gpu:
        raise ValueError("Neste perfil CFDEM, use CPU, malha fixa e passo CFD fixo (Courant alvo = 0).")
    if flow.outer_correctors != 1:
        raise ValueError("O CFDEM usa PISO. Defina um corretor externo na aba Solver.")
    if flow.rheology != "Newtonian":
        raise ValueError("Selecione um fluido newtoniano para este perfil do OpenFOAM 6.")
    if flow.cores < 2:
        raise ValueError("Selecione pelo menos dois processos MPI para este perfil CFDEM.")
    if project.dem is None:
        raise ValueError("Configure a partícula na aba Física.")


def insertion_points(mesh, planar, diameter, count, cancel, *, spanning_walls=None, cylinder=False, periodic=(False,False,False)):
    center = tuple((lo + hi) / 2 for lo, hi in zip(mesh.low, mesh.high))
    cells = [[] for _ in range(mesh.count)]
    for index, owner in enumerate(mesh.owners):
        cells[owner].append(index)
    for index, neighbour in enumerate(mesh.neighbours):
        cells[neighbour].append(index)
    candidates = []
    radius = diameter / 2
    for index, cell in enumerate(cells):
        if index % 1024 == 0 and cancel.is_set():
            raise Cancelled("Operação cancelada.")
        vertices = {point for face in cell for point in mesh.faces[face]}
        if not vertices:
            continue
        midpoint = tuple(math.fsum(mesh.points[i][axis] for i in vertices) / len(vertices) for axis in range(3))
        point = (*midpoint[:2], center[2]) if planar else midpoint
        fits = True
        for face in cell if spanning_walls is None else ():
            indices = mesh.faces[face]
            # Test the fluid side of the face using its original mesh winding.
            polygon = tuple(mesh.points[i] for i in indices)
            direction = tuple(math.fsum((a[(j+1)%3] - b[(j+1)%3]) * (a[(j+2)%3] + b[(j+2)%3])
                                         for a, b in zip(polygon, polygon[1:] + polygon[:1])) for j in range(3))
            distance = sum(n * (p - q) for n, p, q in zip(direction, point, polygon[0]))
            sign = -1 if mesh.owners[face] == index else 1
            if sign * distance < radius * math.hypot(*direction):
                fits = False
                break
        if fits:
            candidates.append(point)
    candidates.sort(key=lambda value: math.dist(value, center))
    if spanning_walls is not None:
        return specified_positions(mesh, planar, diameter, candidates, spanning_walls, cancel,
                                   required=count, cylinder=cylinder, periodic=periodic)
    selected = []
    # A sphere wholly inside its own cell cannot overlap a sphere in another cell.
    for point in candidates:
        selected.append(point)
        if len(selected) == count:
            return selected
    raise ValueError(f"A inserção automática encontrou {len(selected)} células onde uma esfera cabe inteira, "
                     f"para {count} partículas solicitadas. Em Física → Posições e saídas DEM, você pode definir "
                     "os centros manualmente.")


def distance_to_triangle(point, triangle):
    def delta(a, b):
        return tuple(x-y for x, y in zip(a, b))

    def dot(a, b):
        return sum(x*y for x, y in zip(a, b))

    surface_normal = normal(triangle)
    length = math.hypot(*surface_normal)
    edges = tuple(zip(triangle, triangle[1:] + triangle[:1]))
    if length and all(dot(cross(delta(b, a), delta(point, a)), surface_normal) >= 0 for a, b in edges):
        return abs(dot(delta(point, triangle[0]), surface_normal)) / length
    distances = []
    for a, b in edges:
        edge = delta(b, a)
        size = dot(edge, edge)
        fraction = max(0, min(1, dot(delta(point, a), edge)/size)) if size else 0
        distances.append(math.dist(point, tuple(x + fraction*v for x, v in zip(a, edge))))
    return min(distances)


def specified_positions(mesh, planar, diameter, points, wall_names, cancel, *, required=None, cylinder=False, periodic=(False,False,False)):
    radius = diameter / 2
    middle_z = (mesh.low[2] + mesh.high[2]) / 2
    wall_triangles = [(triangle, tuple((min(axis) - radius, max(axis) + radius) for axis in zip(*triangle)))
                      for triangle in mesh_triangles(mesh, only=wall_names)]
    positions, bins = [], defaultdict(list)
    bounded_axes = 2 if cylinder else 3
    shape = "cilindro" if cylinder else "esfera"
    lengths=tuple(b-a for a,b in zip(mesh.low,mesh.high))
    bin_counts=tuple(max(1,math.floor(length/diameter)) if active else 0 for length,active in zip(lengths,periodic))
    bin_widths=tuple(length/count if count else diameter for length,count in zip(lengths,bin_counts))
    for index, row in enumerate(points, 1):
        if cancel.is_set():
            raise Cancelled("Operação cancelada.")
        if len(row) == 2 and not planar:
            raise ValueError(f"Informe Z na posição {index} do projeto 3D.")
        point = (*row[:2], middle_z) if cylinder or len(row) == 2 else row
        point=canonical_position(point,mesh.low,mesh.high,periodic)
        if (not all((a <= p < b) if periodic[axis] else (a + radius <= p <= b - radius)
                    for axis,(p,a,b) in enumerate(zip(point[:bounded_axes],mesh.low,mesh.high)))
                or mesh.locate(point) is None):
            if required is not None:
                continue
            raise ValueError(f"A partícula {index} ({shape}) não cabe no domínio de fluido na posição {point} m.")
        if any(distance_to_triangle(image, triangle) < radius
               for image in nearby_images(point,radius,mesh.low,mesh.high,periodic)
               for triangle, bounds in wall_triangles if all(low <= v <= high for v, (low, high) in zip(image, bounds))):
            if required is not None:
                continue
            raise ValueError(f"A partícula {index} começa sobreposta a uma parede DEM.")
        key = tuple(math.floor((value-low)/width) for value,low,width in zip(point,mesh.low,bin_widths))
        neighbours={tuple(v%count if count else v for v,count in zip(row,bin_counts))
                    for row in product(*(range(value-1,value+2) for value in key))}
        if any(image_distance(point,other,mesh.low,mesh.high,periodic) < diameter
               for neighbour in neighbours for other in bins.get(neighbour, ())):
            if required is not None:
                continue
            raise ValueError(f"A partícula {index} começa sobreposta a outra partícula.")
        bins[key].append(point)
        positions.append(point)
        if required is not None and len(positions) == required:
            return positions
    if required is not None:
        raise ValueError(f"Há espaço para {len(positions)} de {required} partículas nos centros testados. "
                         "Revise o diâmetro, as paredes ou defina posições iniciais.")
    return positions


def minimum_cell_volume(mesh, mesh_case):
    quality = mesh_case / "quality.json"
    if quality.is_file():
        metrics = json.loads(quality.read_text(encoding="utf-8")).get("metrics", {})
        volume = metrics.get("Volume mínimo (m³)")
        if volume and volume > 0:
            return volume
    vertices = [tuple(p - q for p, q in zip(point, mesh.low)) for point in mesh.points]
    volumes = [0.0] * mesh.count
    for index, face in enumerate(mesh.faces):
        a, *other = (vertices[point] for point in face)
        contribution = math.fsum(sum(v * w for v, w in zip(a, cross(b, c)))
                                 for b, c in zip(other, other[1:])) / 6
        volumes[mesh.owners[index]] += contribution
        if index < len(mesh.neighbours):
            volumes[mesh.neighbours[index]] -= contribution
    result = min(volumes)
    if not math.isfinite(result) or result <= 0:
        raise ValueError("A malha precisa de células com volume positivo para selecionar o acoplamento.")
    return result


def prepare_coupled_project(case, mesh_case, project, tutorial, cancel):
    validate_coupled_project(project)
    cfd, dem = case / "CFD", case / "DEM"
    patches = dict(prepare_simulation(cfd, mesh_case, project, coupled=True))
    mesh = VolumeMesh(cfd / "constant/polyMesh")
    missing = mesh.patches.keys() - patches.keys()
    if missing:
        raise ValueError("Revise os tipos das fronteiras em Física: " + ", ".join(sorted(missing)))
    periodic = periodic_axes(mesh,patches,allow_partial=project.profile is not None or crosses_periodic(project))
    diameter = project.dem.diameter_um * 1e-6
    widths = tuple(hi - lo for lo, hi in zip(mesh.low, mesh.high))
    cell_volume = minimum_cell_volume(mesh, mesh_case)
    thickness = widths[2] if project.geometry.planar else None
    preliminary = coupling_regime(project.dem, project.flow.density, cell_volume, thickness=thickness)[0]
    cylinder = project.geometry.planar and preliminary == "resolved"
    minimum_width = min(widths[:2] if cylinder else widths)
    if diameter >= minimum_width:
        raise ValueError(f"O diâmetro da partícula ({diameter:.6g} m) deve ser menor que a menor extensão "
                         f"do domínio de inserção ({minimum_width:.6g} m).")
    if project.flow.cores > mesh.count:
        raise ValueError("O número de processos MPI é maior que o número de células.")
    ports = {name for name, role in patches.items() if role in ("inlet", "outlet") and mesh.patches.get(name)}
    exits = ports if project.dem.exit_patches is None else set(project.dem.exit_patches)
    if exits - ports:
        raise ValueError("Saídas DEM inválidas para esta malha: " + ", ".join(sorted(exits - ports)))
    wall_names = {name for name, role in patches.items() if role in ("wall", "slip") and mesh.patches.get(name)} | (ports - exits)
    manual_positions = project.dem.positions_for_insertion
    generated = project.dem.insertion_pattern != "mesh" or project.dem.insertion_mode == "script"
    positions = (() if generated else specified_positions(mesh, project.geometry.planar, diameter, manual_positions, wall_names, cancel,
                                     cylinder=cylinder,periodic=periodic)
                 if manual_positions else insertion_points(mesh, project.geometry.planar, diameter, project.dem.particles,
                                                           cancel, spanning_walls=wall_names if preliminary == "resolved" or any(periodic) else None,
                                                           cylinder=cylinder,periodic=periodic))
    dem_dt = project.flow.delta_t / project.dem.substeps
    events = insertion_plan(project.dem, mesh.low, mesh.high, project.geometry.planar, dem_dt, positions)
    if any(step >= project.flow.iterations * project.dem.substeps for step, _, _ in events):
        raise ValueError("Há inserções programadas após o fim da simulação. Aumente o tempo no Solver ou reduza a quantidade/taxa/intervalo.")
    grouped = defaultdict(list)
    for step, point, velocity in events:
        if project.geometry.planar and velocity[2] != 0:
            raise ValueError("A velocidade de inserção em Z deve ser zero no projeto 2D.")
        grouped[step].append((point, velocity))
    checked = []
    for step, rows in grouped.items():
        points = specified_positions(mesh, project.geometry.planar, diameter, [p for p, _ in rows], wall_names,
                                     cancel, cylinder=cylinder, periodic=periodic)
        checked.extend((step, point, velocity) for point, (_, velocity) in zip(points, rows))
    events = tuple(checked)
    positions = [point for step, point, _ in events if step == 0]
    counts = defaultdict(int)
    if manual_positions or generated or preliminary == "resolved":
        for _, point, _ in events:
            counts[mesh.locate(point)] += 1
    regime, size_ratio, volume_ratio, solids, loading = coupling_regime(
        project.dem, project.flow.density, cell_volume, occupancy=max(counts.values(), default=1), thickness=thickness)
    solver = "cfdemSolverIB" if regime == "resolved" else "cfdemSolverPiso"
    dem.mkdir()
    walls = []
    if wall_names:
        write_triangles(dem / "walls.stl", mesh_triangles(mesh, only=wall_names), cancel)
        walls.extend(("fix cadWalls all mesh/surface file ../DEM/walls.stl type 1",
                      "fix meshWalls all wall/gran model hertz tangential history mesh n_meshes 1 meshes cadWalls"))
    if project.geometry.planar and not cylinder:
        walls.extend(f"fix slab{index} all wall/gran model hertz tangential history primitive type 1 zplane {z:.15g}"
                     for index, z in enumerate((mesh.low[2], mesh.high[2])))

    count = project.dem.substeps
    delta = Decimal(str(project.flow.delta_t))
    dem_dt = float(delta / count)
    estimate = dem_sizing(project.dem, cfd_dt=float(delta), inlet_speed=project.flow.inlet_speed,
                          kinematic_viscosity=project.flow.viscosity, fluid_density=project.flow.density,
                          gravity_m_s2=math.hypot(*project.gravity_settings.vector))
    dem_input = (tutorial / "DEM/in.liggghts_run").read_text(encoding="utf-8")
    dem_input = dem_gravity(dem_input, project.gravity_settings)
    limits = list(zip(mesh.low, mesh.high))
    if cylinder:
        z = (mesh.low[2] + mesh.high[2]) / 2
        # Mesh topology uses a 3D stencil, including periodic STL ghosts. A thin
        # artificial Z period creates ghosts outside its allocated stencil (3.8,
        # region_neighbor_list_I.h:165). Keep the physical CFD slab unchanged.
        half_box = max(thickness / 2, 2 * diameter, max(widths[:2]) if wall_names else 0)
        limits[2] = (z - half_box, z + half_box)
    bounds = " ".join(f"{value:.15g}" for pair in limits for value in pair)
    insert = tuple(f"create_atoms 1 single {foam_vector(position)[1:-1]} units box" for position in positions)
    dem_input = re.sub(r"(?m)^[ \t]*fix[ \t]+\w+[ \t]+all[ \t]+wall/gran[^\n]*\n", "", dem_input)
    density = project.dem.density * thickness if cylinder else project.dem.density
    time_commands = f"timestep {dem_dt:.17g}"
    if not cylinder:
        time_commands += f"\nfix demStep all check/timestep/gran {count} 0.1 0.1 vmax {estimate.estimated_speed:.15g}"
    edits = {
        r"^region[ \t]+reg\b.*$": f"region reg block {bounds} units box",
        r"^create_atoms\b.*$": "\n".join((*walls, *insert)),
        r"^set[ \t]+group[ \t]+all[ \t]+diameter\b.*$": (
            f"set group all diameter {diameter:.15g} density {density:.15g}" if positions else
            "# Particle properties will be assigned at the scheduled insertion."),
        r"^timestep\b.*$": time_commands,
        r"\bcouple_every[ \t]+\d+": f"couple_every {count}",
        r"\bprint[ \t]+\d+(?=\s+\")": f"print {count}",
        r"^neighbor[ \t]+\S+": f"neighbor {diameter:.15g}",
        r"\bbinsize[ \t]+\S+": f"binsize {max(2 * diameter, min(widths) / 4):.15g}",
    }
    flags=tuple("p" if active or (cylinder and axis==2) else "f" for axis,active in enumerate(periodic))
    edits[r"^boundary[ \t]+f[ \t]+f[ \t]+f[ \t]*$"] = ("dimension 2\n" if cylinder else "") + "boundary " + " ".join(flags)
    if cylinder:
        edits[r"^fix[ \t]+\S+[ \t]+all[ \t]+couple/cfd/force[^\n]*$"] = (
            "fix cfd2 all couple/cfd/force\nfix foamlsnPlane all enforce2d")
    for pattern, value in edits.items():
        dem_input, matches = re.subn(pattern, lambda _: value, dem_input, flags=re.M)
        if matches != 1:
            raise ValueError(f"O tutorial CFDEM não contém o comando DEM esperado ({pattern}).")
    # Initialize velocities only for step-zero particles; scheduled particles get
    # their own properties and velocity when their event is executed.
    if positions:
        commands = []
        for index, (_, _, velocity) in enumerate((e for e in events if e[0] == 0), 1):
            if any(velocity):
                commands += [f"group foamlsnInitial id {index}",
                             "velocity foamlsnInitial set " + " ".join(f"{v:.17g}" for v in velocity) + " units box",
                             "group foamlsnInitial delete"]
        if commands:
            dem_input = re.sub(r"(?m)^(set group all diameter[^\n]*)$", lambda m: m[0] + "\n" + "\n".join(commands), dem_input)
    for name, value in (("youngsModulus", project.dem.young_pa), ("poissonsRatio", project.dem.poisson)):
        dem_input = re.sub(rf"(?m)(\b{name}\s+peratomtype\s+)\S+", rf"\g<1>{value:.15g}", dem_input)
    dem_input = re.sub(r"(?m)^(variable\s+v([xyz])\s+equal\s+)v[xyz]\[1\]",
                       lambda match: f"{match[1]}vcm(all,{match[2]})", dem_input)
    dump = f"dump dmp all custom {count} ../DEM/post/particles.lammpstrj id x y z vx vy vz radius"
    dem_input, matches = re.subn(r"(?m)^[ \t]*dump\s+dmp\s+all\s+custom[^\n]*$", dump, dem_input)
    if not matches:
        dem_input += "\n" + dump + "\n"
    (dem / "in.liggghts_run").write_text(dem_input, encoding="utf-8", newline="\n")

    original = tutorial / "CFD"
    for name in ("liggghtsCommands",):
        shutil.copyfile(original / "constant" / name, cfd / "constant" / name)
    (cfd / "constant/g").write_text(gravity_field(project.gravity_settings), encoding="ascii")
    if any(step > 0 for step, _, _ in events):
        schedule = write_insertion_schedule(dem, events, count, project.flow.iterations, diameter, density,
                                            mesh.low, mesh.high, periodic)
        (cfd / "constant/liggghtsCommands").write_text(dictionary_header("liggghtsCommands") + schedule, encoding="utf-8")
    coupling = (original / "constant/couplingProperties").read_text(encoding="utf-8")
    if regime == "one_way":
        coupling = re.sub(r"(?m)^(voidFractionModel\s+)\w+", r"\g<1>noVoidFraction", coupling)
        # Piso reads implicitCouple unconditionally. Keep it registered and clamp Ksl to zero.
        coupling, matches = re.subn(r"(?m)^(implicitCoupleProps\s*\{)", r"\g<1>\n    KslLimit 0;", coupling)
        if matches != 1:
            raise ValueError("O tutorial precisa das propriedades implicitCouple para configurar o PISO unidirecional.")
    elif regime == "resolved":
        ib = tutorial / "IB"
        coupling = (ib / "couplingProperties").read_text(encoding="utf-8")
        max_cells = min(mesh.count, max(1000, math.ceil(8 / volume_ratio)))
        coupling = re.sub(r"(\bmaxCellsPerParticle\s+)\d+", rf"\g<1>{max_cells}", coupling)
        if cylinder:
            coupling = re.sub(r"(?m)^voidFractionModel[^\n]+", "voidFractionModel cylinderVoidFraction;", coupling)
            coupling = re.sub(r"(?m)^locateModel[^\n]+", "locateModel engine;", coupling)
            coupling = re.sub(r"(?m)^IOModel[^\n]+", "IOModel off;", coupling)
            coupling = re.sub(r"forceModels\s*\([^)]*\);", "forceModels (cylinderIBForce);", coupling)
            coupling += (f"\ncylinderVoidFractionProps {{ maxCellsPerParticle {max_cells}; }}\n"
                         "engineProps { treeSearch true; }\n"
                         "cylinderIBForceProps {}\n")
        (cfd / "constant/dynamicMeshDict").write_text(dictionary_header("dynamicMeshDict") +
            "dynamicFvMesh staticFvMesh;\n", encoding="ascii")
        control = cfd / "system/controlDict"
        control_text = control.read_text(encoding="ascii").replace("cfdemSolverPiso;", "cfdemSolverIB;")
        if cylinder:
            control_text += '\nlibs ("libfoamlsnCylinder.so");\n'
        control.write_text(control_text, encoding="ascii")
        solution = cfd / "system/fvSolution"
        text = solution.read_text(encoding="ascii")
        # OpenFOAM 6 expands dictionary references in declaration order.
        anchor = "pFinal { $p; relTol 0; }"
        if anchor not in text:
            raise ValueError("O campo p precisa estar configurado antes do solver phiIB.")
        text = text.replace(anchor, anchor + "\n    phiIB { $p; relTol 0; }",1)
        solution.write_text(text, encoding="ascii")
    elif project.geometry.planar:
        coupling = re.sub(r"(?m)^(voidFractionModel\s+)\w+", r"\g<1>centre", coupling)
        if not re.search(r"(?m)^[ \t]*centreProps\b", coupling):
            coupling += "\ncentreProps { alphaMin 0.1; }\n"
    coupling = re.sub(r"(?m)^couplingInterval\s+\d+", f"couplingInterval {count}", coupling)
    if any(periodic) and regime == "two_way" and not project.geometry.planar:
        # Distribute marker points across MPI and periodic interfaces consistently.
        coupling = re.sub(r"(?m)^(locateModel\s+)\w+", r"\g<1>engineIB", coupling)
        match = re.search(r"\bdividedProps\s*\{([^{}]*)\}", coupling)
        if match:
            body = re.sub(r"\bprocBoundaryCorrection\s+\w+\s*;", "", match[1])
            coupling = coupling[:match.start()] + "dividedProps { procBoundaryCorrection true; " + body + "}" + coupling[match.end():]
        else:
            coupling += "\ndividedProps { alphaMin 0.1; procBoundaryCorrection true; }\n"
        coupling += "\nengineIBProps { treeSearch true; }\n"
    if any(periodic):
        blocked=" ".join(f"{axis} {'false' if active else 'true'};" for axis,active in zip("xyz",periodic))
        coupling += f"\ncheckPeriodicCells true;\nwall_blockPeriodicityCheck {{ {blocked} }}\n"
    if cylinder:
        lengths=tuple(width if active else 0 for width,active in zip(widths,periodic))
        coupling=coupling.replace("cylinderVoidFractionProps {", "cylinderVoidFractionProps { " +
                                  f"periodicLengths {foam_vector(lengths)}; periodicLow {foam_vector(mesh.low)};")
    (cfd / "constant/couplingProperties").write_text(coupling, encoding="utf-8", newline="\n")
    fields = {name: original / "0" / name for name in ("voidfraction", "Us", "Ksl", "rho", "vSmoothField", "sSmoothField")}
    if regime == "resolved":
        fields["phiIB"] = ib / "phiIB"
    for name, source in fields.items():
        data = source.read_text(encoding="utf-8").split("boundaryField", 1)[0]
        if name == "rho":
            data = re.sub(r"(?m)^internalField\s+uniform\s+[^;]+;",
                          f"internalField uniform {project.flow.density:.15g};", data)
        boundary_types = {"empty": "empty", "cyclic": "cyclic"}
        if name == "phiIB":
            boundary_types.update(inlet="fixedValue; value uniform 0", outlet="fixedValue; value uniform 0")
        conditions = "\n".join(f"    {patch} {{ type {boundary_types.get(role, 'zeroGradient')}; }}"
                               for patch, role in patches.items() if patch in mesh.patches)
        (cfd / "0" / name).write_text(data + f"boundaryField\n{{\n{conditions}\n}}\n",
                                      encoding="utf-8", newline="\n")
    axes = [1, 1, 1]
    axes[max(range(2 if project.geometry.planar else 3), key=widths.__getitem__)] = project.flow.cores
    (cfd / "system/decomposeParDict").write_text(dictionary_header("decomposeParDict") +
        f"numberOfSubdomains {project.flow.cores};\nmethod simple;\nsimpleCoeffs {{ n {foam_vector(axes)}; delta 0.001; }}\n",
        encoding="ascii", newline="\n")
    if any(step > 0 for step, _, _ in events):
        control = cfd / "system/controlDict"
        data = control.read_text(encoding="utf-8")
        if '"libfoamlsnCylinder.so"' not in data:
            control.write_text(data + '\nlibs ("libfoamlsnCylinder.so");\n', encoding="utf-8")
    project.save(case / "input.json")
    write_json(case / "cfdem-input.json", {
        "cells": mesh.count, "particles": project.dem.particles, "ranks": project.flow.cores,
        "gravity_enabled": project.gravity_settings.enabled, "gravity_m_s2": project.gravity_settings.vector,
        "exchanges": project.flow.iterations, "dem_steps": project.flow.iterations * count,
        "end_time_s": str(delta * project.flow.iterations), "initial_position_m": events[0][1],
        "initial_positions_m": positions, "dem_exit_patches": sorted(exits), "planar": project.geometry.planar,
        "insertion_events": events, "insertion_mode": project.dem.insertion_mode,
        "insertion_pattern": project.dem.insertion_pattern,
        "dem_dt_s": dem_dt, "diameter_m": diameter, "velocity_statistic": "center_of_mass",
        "reconstruction_mode": project.flow.reconstruction,
        "reconstruction_frames_requested": project.flow.reconstruction_frames,
        "coupling_mode": regime, "solver": solver, "cell_size_ratio": size_ratio, "cell_volume_ratio": volume_ratio,
        "particle_geometry": "cylinder2d" if cylinder else "sphere",
        "periodic_axes": periodic, "dem_boundary_flags": flags,
        "periodic_bounds_m": (mesh.low,mesh.high),
        "periodic_lengths_m": tuple(width if active else 0 for width,active in zip(widths,periodic)),
        "initial_local_solids_fraction_estimate": solids, "initial_mass_loading_estimate": loading,
    })


def run_coupled_project(project_path, project, backend, profile, emit, cancel, *, stop=None):
    validate_coupled_project(project)
    report = latest_report(project_path, project, backend.version)
    if not report or not report[1]["status"].startswith("Aprovada"):
        raise ValueError("Gere e aprove a malha da configuração atual na aba Malha.")
    mesh = report[0]
    flow = project.flow
    estimate = dem_sizing(project.dem, cfd_dt=flow.delta_t, inlet_speed=flow.inlet_speed,
                          kinematic_viscosity=flow.viscosity, fluid_density=flow.density,
                          min_cell_volume=report[1].get("metrics", {}).get("Volume mínimo (m³)"),
                          gravity_m_s2=math.hypot(*project.gravity_settings.vector))
    case = new_run(mesh / "cfdem")
    try:
        with TemporaryDirectory(prefix=".cfdem-", dir=case.parent) as folder:
            tutorial = Path(folder)
            if run_profile(backend, profile, "template-project", tutorial, 20, emit, cancel):
                raise RuntimeError("Não foi possível carregar o tutorial do perfil CFDEM.")
            if cancel.is_set():
                raise Cancelled("Operação cancelada.")
            prepare_coupled_project(case, mesh, project, tutorial, cancel)
    except (OSError, ValueError, RuntimeError):
        shutil.rmtree(case, ignore_errors=True)
        raise
    config = json.loads((case / "cfdem-input.json").read_text(encoding="utf-8"))
    emit(f"{config['solver']} · {COUPLING_LABELS[config['coupling_mode']]}\n"
         f"Δ equivalente/d = {config['cell_size_ratio']:.3g}; Vc/Vp = {config['cell_volume_ratio']:.3g}; "
         f"fração sólida inicial estimada = {config['initial_local_solids_fraction_estimate']:.3g}.\n")
    if config["coupling_mode"] == "resolved" and config["cell_size_ratio"] > .25:
        emit("Fronteira imersa: refine a malha ao redor da partícula e verifique a convergência espacial.\n")
    if config["particle_geometry"] == "cylinder2d":
        emit(f"Cilindros 2D · passo DEM {flow.delta_t / project.dem.substeps:.4g} s. "
             "Verifique o passo com um teste de convergência dos contatos.\n")
    elif config["coupling_mode"] == "resolved":
        emit(f"Passo DEM: {flow.delta_t / project.dem.substeps:.4g} s; "
             f"estimativa de contato: {0.1 * min(estimate.rayleigh, estimate.hertz):.4g} s.\n")
    else:
        emit(f"Passo DEM: {flow.delta_t / project.dem.substeps:.4g} s; referência inicial: {estimate.step_limit:.4g} s.\n"
             f"Troca CFD–DEM: {flow.delta_t:.4g} s; referência inicial: {estimate.exchange_limit:.4g} s.\n")
    return case, run_smoke(backend, profile, case, None, emit, cancel, prepared_mesh=True, stop=stop)


def latest_coupled_result(mesh, project):
    for path in sorted((mesh / "cfdem").glob("*/cfdem-result.json"), reverse=True):
        if Project.load(path.parent / "input.json") == project:
            return path.parent, json.loads(path.read_text(encoding="utf-8"))
    return None
