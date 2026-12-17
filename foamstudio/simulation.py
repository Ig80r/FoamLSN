"""Prepare and run incompressible flow on a checked OpenFOAM mesh."""

import json
import math
import os
import shutil
from pathlib import Path

from .adaptive import run_adaptive
from .field_data import field_times, processor_results, sample_frame_indices, transient_frames, verify_transient_end
from .fluids import transport_settings
from .geometry import FACE_NAMES, foam_vector
from .mesh import POLYMESH_FILES, dictionary_header, fv_schemes, latest_report, new_run, run_case_command
from .project import Project, write_json
from .solution_results import solver_failure_hint, summarize
from .run_control import solver_stop, stopping
from .snappy import snappy_case_project
from .turbulence import ras_fields, turbulence_properties
from .flow_models import availability
from .case_fields import CaseFields
from .gravity import gravity_field, gravity_source


def boundary_monitors(specs, transient):
    entries = []
    frequency = "writeTime" if transient else "timeStep"
    for role, region in (("inlet", "fsMonitorInlet"), ("outlet", "fsMonitorOutlet")):
        patch_names = " ".join(name for name, kind, _ in specs if kind == role)
        for prefix, operation, field in (("pressure", "areaAverage", "p"), ("flow", "sum", "phi")):
            entries.append(f"""    {prefix}_{region}
    {{
        type surfaceFieldValue;
        libs (fieldFunctionObjects);
        regionType patch;
        name {region};
        names ({patch_names});
        operation {operation};
        fields ({field});
        executeControl none;
        writeControl {frequency};
        writeInterval 1;
        writeFields false;
        log true;
    }}""")
    return "\nfunctions\n{\n" + "\n".join(entries) + "\n}\n"


def simulation_boundary_specs(mesh_case, project):
    if project.mesh.method in ("gmsh3d", "external"):
        return json.loads((mesh_case / "volume_patches.json").read_text(encoding="utf-8"))
    return project.boundary_specs()


def prepare_simulation(case: Path, mesh_case: Path, project: Project, *, coupled=False):
    project = snappy_case_project(project)
    flow = project.flow
    specs = simulation_boundary_specs(mesh_case, project)
    roles = {role for _, role, _ in specs}
    if not {"inlet", "outlet"} <= roles:
        raise ValueError("A simulação precisa de pelo menos uma entrada e uma saída. Confira a aba Física.")
    transient = flow.transient
    turbulent = flow.turbulent
    turbulence_fields=flow.model.fields
    field_pattern='|'.join(turbulence_fields)
    normals = {name: normal for name, role, normal in specs if role == "inlet"}
    initial = next(iter(normals.values())) if len(normals) == 1 else None
    velocity = foam_vector(v * flow.inlet_speed for v in (initial or (0, 0, 0)))
    pressure = f"{flow.outlet_pressure:.15g}"
    source = mesh_case / "constant" / "polyMesh"
    if any(not (source / name).is_file() for name in POLYMESH_FILES):
        raise RuntimeError(f"Arquivos polyMesh ausentes em {source}.")
    shutil.copytree(source, case / "constant" / "polyMesh")

    patches = [(name, role) for name, role, _ in specs]
    if project.geometry.planar:
        patches.append(("frontAndBack", "empty"))
    if project.solids and project.mesh.method not in ("gmsh", "gmsh3d"):
        patches.extend((name, "wall") for name in obstacle_patches(project))
    velocity_types = {
        "outlet": "zeroGradient", "wall": "noSlip", "slip": "slip", "cyclic": "cyclic", "empty": "empty",
    }
    if transient and turbulent:
        velocity_types["outlet"] = f"pressureInletOutletVelocity; value uniform {velocity}"
    pressure_types = {
        "inlet": "zeroGradient", "outlet": f"fixedValue; value uniform {pressure}",
        "wall": "zeroGradient", "slip": "zeroGradient", "cyclic": "cyclic", "empty": "empty",
    }
    if not coupled and project.gravity_settings.enabled:
        pressure_types.update(inlet="fixedFluxPressure", wall="fixedFluxPressure", slip="fixedFluxPressure")
    for name, normal in normals.items():
        velocity_types[name] = (f"fixedValue; value uniform {foam_vector(v * flow.inlet_speed for v in normal)}"
                                if normal else f"surfaceNormalFixedValue; refValue uniform {-flow.inlet_speed:.15g}")
    u_patches = "\n".join(f"    {name} {{ type {velocity_types[name if role == 'inlet' else role]}; }}"
                         for name, role in patches)
    p_patches = "\n".join(f"    {name} {{ type {pressure_types[role]}; }}" for name, role in patches)
    u = dictionary_header("U", "volVectorField") + f"""dimensions      [0 1 -1 0 0 0 0];
internalField   uniform {velocity};
boundaryField
{{
{u_patches}
}}
"""
    p = dictionary_header("p", "volScalarField") + f"""dimensions      [0 2 -2 0 0 0 0];
internalField   uniform {pressure};
boundaryField
{{
{p_patches}
}}
"""
    delta_t = flow.delta_t if transient else 1
    end_time = flow.iterations * delta_t
    write_control = "adjustableRunTime" if flow.courant_controlled else "timeStep"
    output_interval = f"{delta_t:.17g}" if flow.courant_controlled else 1 if transient else flow.iterations
    time_control = (f"adjustTimeStep  yes;\nmaxCo           {flow.max_courant:.15g};\n"
                    f"maxDeltaT       {delta_t:.17g};\n" if flow.courant_controlled else "")
    application = "cfdemSolverPiso" if coupled else flow.solver
    control = dictionary_header("controlDict") + f"""application     {application};
startFrom       startTime;
startTime       0;
stopAt          endTime;
endTime         {end_time:.17g};
deltaT          {delta_t:.17g};
writeControl    {write_control};
writeInterval   {output_interval};
writeFormat     ascii;
writePrecision  12;
timePrecision   16;
writeCompression off;
runTimeModifiable false;
""" + ("" if coupled else time_control + boundary_monitors(specs, transient))
    convective = "Gauss upwind" if transient else "bounded Gauss upwind"
    if flow.model.three_dimensional:
        convective='Gauss linear'
    divergence = f"default Gauss linear;\n    div(phi,U) {convective};"
    if turbulent:
        divergence += ''.join(f'\n    div(phi,{name}) {"Gauss upwind" if transient else "bounded Gauss upwind"};' for name in turbulence_fields)
    schemes = fv_schemes(divergence, "backward" if flow.model.three_dimensional else "Euler" if transient else "steadyState")
    if coupled:
        schemes += "\nfluxRequired\n{\n    default no;\n    p;\n}\n"
    if turbulent:
        schemes += "\nwallDist\n{\n    method meshWave;\n}\n"
    linear_tolerance = flow.tolerance if transient else min(1e-8, flow.tolerance / 10)
    pressure_solver = "solver GAMG; smoother twoStageGaussSeidel;" if flow.use_gpu else "solver PCG; preconditioner DIC;"
    smoother = "twoStageGaussSeidel" if flow.use_gpu else "symGaussSeidel"
    turbulent_solvers = (f'    "({field_pattern})" {{ $U; }}\n'
                         f'    "({field_pattern})Final" {{ $UFinal; }}' if turbulence_fields else "")
    correctors = flow.non_orthogonal
    coupling = f"""PISO
{{
    nCorrectors {flow.pressure_correctors};
    nNonOrthogonalCorrectors {correctors};
    pRefCell 0;
    pRefValue 0;
}}
""" if coupled else f"""PIMPLE
{{
    nOuterCorrectors {flow.outer_correctors};
    nCorrectors {flow.pressure_correctors};
    nNonOrthogonalCorrectors {correctors};
}}
""" if transient else f"""SIMPLE
{{
    nNonOrthogonalCorrectors {correctors};
    residualControl
    {{
        p   {flow.tolerance:.15g};
        U   {flow.tolerance:.15g};
        {f'"({field_pattern})" {flow.tolerance:.15g};' if turbulence_fields else ''}
    }}
}}
relaxationFactors
{{
    fields {{ p 0.3; }}
    equations {{ U 0.7; {' '.join(name+' 0.7;' for name in turbulence_fields)} }}
}}
"""
    solution = dictionary_header("fvSolution") + f"""solvers
{{
    p
    {{
        {pressure_solver}
        tolerance       {linear_tolerance:.15g};
        relTol          0.05;
    }}
    U
    {{
        solver          smoothSolver;
        smoother        {smoother};
        tolerance       {linear_tolerance:.15g};
        relTol          0.1;
    }}
    pFinal {{ $p; relTol 0; }}
    UFinal {{ $U; relTol 0; }}
{turbulent_solvers}
{'''    "(voidfraction|Ksl|UsNext|voidfractionNext|sSmoothField|vSmoothField|fSmooth)" { $U; }''' if coupled else ''}
}}
""" + coupling
    files = {
        "0/U": u, "0/p": p, "system/controlDict": control,
        "system/fvSchemes": schemes, "system/fvSolution": solution,
        "constant/transportProperties": dictionary_header("transportProperties")
        + transport_settings(flow),
        "constant/turbulenceProperties": dictionary_header("turbulenceProperties") + turbulence_properties(flow),
    }
    if not coupled:
        gravity = project.gravity_settings
        files["constant/g"] = gravity_field(gravity)
        if gravity.enabled:
            files["constant/fvOptions"] = gravity_source(gravity)
    if turbulent:
        files.update(ras_fields(flow, patches))
    if flow.cores > 1:
        files["system/decomposeParDict"] = dictionary_header("decomposeParDict") + (
            f"numberOfSubdomains {flow.cores};\nmethod scotch;\n"
        )
    for filename, contents in files.items():
        path = case / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="ascii", newline="\n")
    (case / "case.foam").touch()
    return tuple(patches)


def run_simulation(project_path: Path, project: Project, backend, emit, cancel, *, stop=None) -> tuple[Path, dict]:
    mesh = latest_report(project_path, project, backend.version)
    if not mesh or not mesh[1]["status"].startswith("Aprovada"):
        raise RuntimeError("Gere e verifique uma malha aprovada para a geometria atual antes de simular.")
    mesh_case = mesh[0]
    flow = project.flow
    unavailable=availability(flow.model,planar=project.geometry.planar,version=backend.version)
    if unavailable:raise ValueError(unavailable)
    cells = mesh[1]["metrics"].get("Células")
    if flow.cores > (os.cpu_count() or 1) or (cells and flow.cores > cells):
        raise ValueError("O número de processos excede a capacidade de CPU ou o número de células.")
    if flow.use_gpu and (not getattr(backend, "gpu_bashrc", None) or backend.version != "2606"):
        raise ValueError("GPU requer um ambiente GPU separado do OpenFOAM v2606.")
    if flow.use_gpu and flow.cores != 1:
        raise ValueError("O perfil GPU deste aplicativo executa um processo em um dispositivo.")
    case = new_run(mesh_case / "simulations")
    prepare_simulation(case, mesh_case, project)
    project.save(case / "input.json")
    write_json(case / "engine.json", {"version": f"v{backend.version}", "solver": flow.solver,
                                    "mesh_run": mesh_case.name, "cores": flow.cores, "gpu": flow.use_gpu})
    emit(f"\nSimulação: {case}\n")
    if flow.courant_controlled:
        emit(f"PIMPLE: Courant alvo ≤ {flow.max_courant:g}; Δt máximo e intervalo de saída = {flow.delta_t:g} s.\n")
    count = (2 * (project.mesh.nx + project.mesh.ny) * project.mesh.radial_cells if project.mesh.method == "ogrid"
             else cells if flow.decomposed_results or project.refinement_regions or project.mesh.refine_outer_walls or project.solids or project.mesh.method in ("snappy", "gmsh", "gmsh3d", "external") else None)
    if flow.adaptive:
        count, final_mesh = run_adaptive(
            case, project, backend, emit, cancel,
            lambda stage, checkpoint, frame_indices=None: solve_case(
                stage, flow, backend, emit, cancel, case, checkpoint, frame_indices=frame_indices, stop=stop),
            stop=stop,
        )
    else:
        solve_case(case, flow, backend, emit, cancel, stop=stop)
        if stopping(stop):
            pass
        elif flow.courant_controlled:
            verify_transient_end(processor_results(case)[0] if flow.decomposed_results else case, flow.iterations * flow.delta_t, flow.delta_t)
        elif flow.transient and not flow.selected_reconstruction:
            transient_frames(processor_results(case)[0] if flow.decomposed_results else case, flow.delta_t, 0, flow.iterations)
        final_mesh = case / "constant/polyMesh"
    result = summarize(case, project, n_cells=count, boundary=final_mesh / "boundary")
    if stopping(stop):
        result.update(stopped=True, requested_end_time=flow.iterations * (flow.delta_t if flow.transient else 1))
    if flow.selected_reconstruction:
        result["reconstruction"] = {"mode": flow.reconstruction,
                                    "frames": sum(float(time) > 0 for time in field_times(case))}
    if flow.decomposed_results:
        result['reconstruction']={'mode':'decomposed','frames':sum(float(t)>0 for t in CaseFields(case,decomposed=True).times)}
    write_json(case / "result.json", result)
    return case, result


def solve_case(case, flow, backend, emit, cancel, log_dir=None, checkpoint=None, *, frame_indices=None, stop=None):
    commands = [([flow.solver], flow.solver)]
    if flow.use_gpu:
        commands = [(["gpu", flow.solver], flow.solver)]
    elif flow.cores > 1:
        start = ["-time", checkpoint, "-no-sets"] if checkpoint is not None else []
        reconstruction = ["-noZero"] if flow.transient else ["-latestTime"]
        if checkpoint is not None:
            reconstruction.append("-newTimes")
        handler=['-fileHandler','uncollated'] if flow.decomposed_results else []
        commands = [
            (["decomposePar", *start, *handler], "decomposePar"),
            (["mpirun", "-np", str(flow.cores), flow.solver, "-parallel", *handler], flow.solver),
        ]
        if not flow.selected_reconstruction and not flow.decomposed_results:
            commands.append((["reconstructPar", *reconstruction], "reconstructPar"))

    def execute(args, command, *, append=False):
        destination = log_dir or (case if append else None)
        if run_case_command(case, backend, args, emit, cancel, log_dir=destination):
            logfile = (log_dir or case) / (command + ".log")
            message = solver_failure_hint(logfile) if command == flow.solver else ""
            raise RuntimeError(f"{command} falhou.{message} Consulte {logfile}.")

    for args, command in commands:
        if command == flow.solver:
            with solver_stop(case, stop, emit):
                execute(args, command)
        else:
            execute(args, command)
    if flow.decomposed_results:
        data=CaseFields(case,decomposed=True)
        times=[t for t in data.times if float(t)>0]
        if not times:raise RuntimeError('O solver não gravou um instante completo em todos os processos MPI.')
        if flow.transient and not stopping(stop) and not math.isclose(float(times[-1]),flow.iterations*flow.delta_t,rel_tol=0,abs_tol=flow.delta_t*1e-4):
            raise RuntimeError('Os processos MPI não gravaram o tempo final esperado.')
        emit(f'{len(times)} instantes disponíveis para leitura direta MPI; sem reconstructPar.\n')
        return times
    if not flow.selected_reconstruction:
        return None

    processors = processor_results(case)
    if not processors:
        raise RuntimeError("O solver não gerou resultados MPI para reconstruir.")
    rank = processors[0]
    if stopping(stop):
        times = [time for time in field_times(rank) if float(time) > float(checkpoint or 0)]
        if not times:
            raise RuntimeError("A simulação parou sem gravar um novo passo completo.")
        count = 1 if flow.reconstruction == "latest" else flow.reconstruction_frames
        indices = sample_frame_indices(len(times), count)
    elif checkpoint is None:
        if flow.courant_controlled:
            verify_transient_end(rank, flow.iterations * flow.delta_t, flow.delta_t)
            times = [time for time in field_times(rank) if float(time) > 0]
        else:
            times = transient_frames(rank, flow.delta_t, 0, flow.iterations)
        count = 1 if flow.reconstruction == "latest" else flow.reconstruction_frames
        indices = sample_frame_indices(len(times), count)
    else:
        times = [time for time in field_times(rank) if float(time) > float(checkpoint) + flow.delta_t * 1e-4]
        if not times or any(index >= len(times) for index in frame_indices):
            raise RuntimeError("O bloco adaptativo não contém todos os quadros MPI solicitados.")
        indices = sorted({*frame_indices, len(times) - 1})
    selected = [times[index] for index in indices]
    emit(f"Reconstruindo {len(selected)} de {len(times)} tempos gravados pelo solver.\n")
    if selected == times and len(times) > 1 and checkpoint is None:
        execute(["reconstructPar", "-noZero"], "reconstructPar")
    elif selected == times[-1:]:
        execute(["reconstructPar", "-latestTime", "-noZero"], "reconstructPar")
    else:
        # Bound the Windows-to-WSL command size for large frame selections.
        for first in range(0, len(selected), 250):
            options = ["-time", ",".join(selected[first:first + 250]), "-noZero"]
            execute(["reconstructPar", *options], "reconstructPar", append=first > 0)
    missing = set(selected).difference(field_times(case))
    if missing:
        raise RuntimeError(f"O reconstructPar não gravou todos os quadros solicitados ({len(missing)} ausentes).")
    return selected


def obstacle_patches(project):
    if project.mesh.method in ("snappy", "snappy2d", "gmsh"):
        count=len(project.solids) if project.mesh.method=='gmsh' else len(project.meshing_solids)
        return [f"solid_{index}" for index in range(1, count + 1)]
    return ["obstacles"]


def latest_simulation(mesh_case: Path, project: Project) -> tuple[Path, dict] | None:
    for result in sorted((mesh_case / "simulations").glob("*/result.json"), reverse=True):
        previous = Project.load(result.parent / "input.json")
        if previous.flow == project.flow and previous.boundaries == project.boundaries:
            return result.parent, json.loads(result.read_text(encoding="utf-8"))
    return None
