"""Adapt a planar transient between solver segments."""

import math
import os
import re
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from .adaptive_planar import PlanarLevel, remap_fields
from .run_control import stopping
from .backend import Cancelled
from .field_data import PlanarMesh, field_times, processor_results, read_items, sample_frame_indices, transient_frames
from .mesh import POLYMESH_FILES, dictionary_header, prepare_xy_refinement, run_case_command
from .project import BODY_FITTED_ADAPTIVE_METHODS
from .quality import parse_check_mesh
from .section_mesh import section_boundary_types, write_planar
from .solution_results import internal_values


def cells_to_refine(topology, velocity, inlet_speed, threshold):
    jumps = [0.0] * topology.count
    for left, right in topology.connections:
        jump = math.dist(velocity[left], velocity[right]) / inlet_speed
        jumps[left] = max(jumps[left], jump)
        jumps[right] = max(jumps[right], jump)
    candidates = (cell for cell, jump in enumerate(jumps) if jump >= threshold)
    return sorted(candidates, key=lambda cell: (-jumps[cell], cell))[:max(1, topology.count // 10)]


def mapped_field(template, values, kind):
    if kind == "vector":
        rows = ("(" + " ".join(format(component, ".17g") for component in value) + ")" for value in values)
    else:
        rows = (format(value, ".17g") for value in values)
    entry = f"internalField nonuniform List<{kind}>\n{len(values)}\n(\n" + "\n".join(rows) + "\n);"
    return re.sub(r"\binternalField\s+[^;]+;", entry, template, count=1)


def check_adapted_mesh(stage, case, backend, emit, cancel):
    output = []

    def relay(line):
        output.append(line)
        emit(line)

    code = run_case_command(stage, backend, ["checkMesh", "-constant", "-allTopology", "-allGeometry"],
                            relay, cancel, log_dir=case)
    return parse_check_mesh("".join(output), code)


def write_checkpoint(case, current, velocity, pressure):
    for name, values, kind in (("U", velocity, "vector"), ("p", pressure, "scalar")):
        template = (case / "0" / name).read_text(encoding="ascii")
        (current / name).write_text(mapped_field(template, values, kind), encoding="ascii")
    # Let pimpleFoam regenerate the face fluxes from the mapped velocity.
    (current / "phi").unlink(missing_ok=True)


def refine(stage, checkpoint, case, topology, backend, emit, cancel, flow):
    mesh = stage / "constant/polyMesh"
    current = stage / checkpoint
    velocity = internal_values(current / "U", "vector", topology.count, vectors=True)
    selected = cells_to_refine(topology, velocity, flow.inlet_speed, flow.adapt_threshold)
    if not selected:
        emit(f"Adaptação em t = {checkpoint} s: limiar de velocidade não atingido.\n")
        return topology

    prepare_xy_refinement(stage, selected)
    if run_case_command(stage, backend, ["refineMesh", "-overwrite"], emit, cancel, log_dir=case):
        raise RuntimeError(f"refineMesh falhou. Consulte {case / 'refineMesh.log'}.")
    refined = PlanarMesh.load(mesh)
    if refined.count <= topology.count:
        raise RuntimeError(f"refineMesh não aumentou o número de células. Consulte {case / 'refineMesh.log'}.")

    if not check_adapted_mesh(stage, case, backend, emit, cancel).status.startswith("Aprovada"):
        raise RuntimeError(f"Malha adaptada sem aprovação. Consulte {case / 'checkMesh.log'}.")

    address = read_items(current / "polyMesh/cellMap", lambda body: list(map(int, body.split())))
    if len(address) != refined.count or set(address) != set(range(topology.count)):
        raise ValueError("O mapa de células do refineMesh não corresponde à malha anterior.")
    pressure = internal_values(current / "p", "scalar", topology.count)
    write_checkpoint(case, current, [velocity[label] for label in address], [pressure[label] for label in address])
    (current / "polyMesh/cellMap").unlink()
    emit(f"Adaptação em t = {checkpoint} s: {topology.count} → {refined.count} células.\n")
    return refined


def adapt_fitted(stage, checkpoint, case, base, topology, project, backend, emit, cancel):
    if cancel.is_set():
        raise Cancelled("Execução cancelada.")
    current = stage / checkpoint
    flow = project.flow
    threshold = flow.adapt_gradient
    lower = threshold / 3 if flow.adapt_coarsen_gradient is None else flow.adapt_coarsen_gradient
    velocity = internal_values(current / "U", "vector", topology.count, vectors=True)
    periodic = project.periodic_translations()
    scores = topology.gradients(velocity, periodic)
    retained = {i for i in topology.selected if scores[i] >= lower}
    candidates = sorted((i for i, score in enumerate(scores) if i not in retained and score >= threshold),
                        key=lambda i: (-scores[i], i))
    capacity = max(1, int(base.count * (flow.adapt_refine_percent / 100))) - len(retained)
    selected = frozenset(retained.union(candidates[:capacity]))
    if selected == topology.selected:
        emit(f"Adaptação 2D em t = {checkpoint} s: {topology.count} células mantidas.\n")
        return topology

    updated = base.refined(selected, periodic)
    mesh = stage / "constant/polyMesh"
    previous = stage / "previous-polyMesh"
    mesh.rename(previous)
    types = (section_boundary_types(project) if project.mesh.method == "snappy2d" else
             {name: role for name, role, _ in project.boundary_specs()})
    write_planar(project, mesh, dictionary_header, updated.points, updated.cells, updated.boundary, types)
    quality = check_adapted_mesh(stage, case, backend, emit, cancel)
    if quality.status == "Reprovada":
        mesh.rename(stage / "rejected-polyMesh")
        previous.rename(mesh)
        emit(f"Adaptação 2D em t = {checkpoint} s: proposta reprovada. A malha anterior foi mantida.\n")
        return topology
    if not quality.status.startswith("Aprovada"):
        raise RuntimeError(f"checkMesh não concluiu a verificação da adaptação. Consulte {case / 'checkMesh.log'}.")
    pressure = internal_values(current / "p", "scalar", topology.count)
    write_checkpoint(case, current, *remap_fields(topology, updated, velocity, pressure))
    added, removed = len(selected - topology.selected), len(topology.selected - selected)
    emit(f"Adaptação 2D em t = {checkpoint} s: {topology.count} → {updated.count} células "
         f"({added} regiões refinadas, {removed} desrefinadas).\n")
    return updated


@contextmanager
def adaptive_directory(case, prefix):
    parent = os.path.abspath(case)
    if os.name == "nt":
        # The portable Python runtime can enumerate paths over MAX_PATH but
        # fail to delete their files during TemporaryDirectory cleanup.
        parent = "\\\\?\\" + parent
    with TemporaryDirectory(prefix=prefix, dir=parent) as directory:
        # The backend translates a regular drive-letter path into a WSL path.
        yield case / Path(directory).name


def run_adaptive(case, project, backend, emit, cancel, solve, *, stop=None):
    with adaptive_directory(case, "checkpoints-") as scratch:
        return _run_adaptive(case, project, backend, emit, cancel, solve, scratch, stop=stop)


def _run_adaptive(case, project, backend, emit, cancel, solve, scratch, *, stop=None):
    flow = project.flow
    mesh = case / "constant/polyMesh"
    displayed_mesh = mesh
    last_displayed_topology = mesh
    base = PlanarLevel.load(mesh) if project.mesh.method in BODY_FITTED_ADAPTIVE_METHODS or project.refinement_regions or project.mesh.refine_outer_walls else None
    topology = base if base is not None else PlanarMesh.load(mesh)
    control = (case / "system/controlDict").read_text(encoding="ascii")
    checkpoint, step, passes = "0", 0, 0
    checkpoint_source = case / checkpoint
    frame_count = 1 if flow.reconstruction == "latest" else flow.reconstruction_frames
    selected = sample_frame_indices(flow.iterations, frame_count) if flow.selected_reconstruction else None
    selection = iter(selected or ())
    next_selected = next(selection, None)
    while step < flow.iterations:
        adapt_now = step > 0
        passes += int(adapt_now)
        next_step = min(step + flow.adapt_interval, flow.iterations) if passes < flow.adapt_passes else flow.iterations
        with adaptive_directory(case, "adaptive-") as stage:
            shutil.copytree(case / "constant", stage / "constant", ignore=shutil.ignore_patterns("polyMesh"))
            shutil.copytree(mesh, stage / "constant/polyMesh", ignore=shutil.ignore_patterns("sets"))
            shutil.copytree(case / "system", stage / "system")
            restart = stage / checkpoint
            restart.mkdir()
            for field in ("U", "p", "phi"):
                source = checkpoint_source / field
                if source.is_file():
                    shutil.copyfile(source, restart / field)
            segment = re.sub(r"(\bstartTime\s+)[^;]+", rf"\g<1>{checkpoint}", control)
            segment = re.sub(r"(\bendTime\s+)[^;]+", rf"\g<1>{next_step * flow.delta_t:.17g}", segment)
            (stage / "system/controlDict").write_text(segment, encoding="ascii")
            refined = topology
            if adapt_now and base is not None:
                refined = adapt_fitted(stage, checkpoint, case, base, topology, project, backend, emit, cancel)
            elif adapt_now:
                refined = refine(stage, checkpoint, case, topology, backend, emit, cancel, flow)
            if selected is None:
                solve(stage, checkpoint)
                times = ([time for time in field_times(stage) if float(time) > float(checkpoint)] if stopping(stop)
                         else transient_frames(stage, flow.delta_t, step, next_step))
                if not times:
                    raise RuntimeError("A simulação parou sem gravar um novo passo completo.")
                visible = times
            else:
                indices = []
                while next_selected is not None and next_selected < next_step:
                    indices.append(next_selected - step)
                    next_selected = next(selection, None)
                times = solve(stage, checkpoint, frame_indices=indices)
                if not stopping(stop) and not math.isclose(float(times[-1]), next_step * flow.delta_t,
                                     rel_tol=0, abs_tol=flow.delta_t * 1e-4):
                    raise RuntimeError("A reconstrução não gravou o tempo final do bloco adaptativo.")
                visible = times if stopping(stop) or next_step - step - 1 in indices else times[:-1]
                archive = case / "decomposed" / f"ate_{times[-1]}"
                archive.mkdir(parents=True)
                for rank in processor_results(stage):
                    rank.rename(archive / rank.name)
                shutil.copytree(stage / "constant", archive / "constant")
                shutil.copytree(stage / "system", archive / "system")
                (archive / "case.foam").touch()
            if refined is not topology:
                mesh = scratch / f"mesh-{step}"
                mesh.mkdir()
                for name in POLYMESH_FILES:
                    shutil.copy2(stage / "constant/polyMesh" / name, mesh / name)
                topology = refined
            for time in visible:
                shutil.move(stage / time, case / time)
            if visible and mesh != last_displayed_topology:
                displayed_mesh = case / visible[0] / "polyMesh"
                shutil.copytree(mesh, displayed_mesh)
                last_displayed_topology = mesh
            if stopping(stop):
                return topology.count, displayed_mesh
            checkpoint, step = times[-1], next_step
            if checkpoint in visible:
                checkpoint_source = case / checkpoint
            else:
                checkpoint_source = scratch / "last"
                checkpoint_source.mkdir(exist_ok=True)
                for field in ("U", "p", "phi"):
                    source = stage / checkpoint / field
                    target = checkpoint_source / field
                    if source.is_file():
                        shutil.copy2(source, target)
                    else:
                        target.unlink(missing_ok=True)
    return topology.count, displayed_mesh
