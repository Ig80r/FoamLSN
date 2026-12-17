"""Prepare and run a short CFDEMcoupling-PUBLIC settling tutorial."""

import hashlib
import json
import math
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import Element, ElementTree, SubElement

from .cfdem_case import configure_box
from .cfdem_periodic import canonical_position
from .field_data import field_times, processor_results, sample_frame_indices
from .project import write_json
from .gravity import dem_gravity, gravity_field
from .run_control import solver_stop, stopping
from .paraview_scene import write_scene
from .case_fields import CaseFields


TUTORIAL = "cfdemSolverPiso/settlingTestMPI"
SOLVER = "cfdemSolverPiso"
DRIVER = Path(__file__).with_name("cfdem_smoke.sh")
SUPERVISOR = Path(__file__).with_name("supervise.py")


def setting(data, name, pattern, terminator=";"):
    matches = list(re.finditer(rf"^[ \t]*{name}[ \t]+({pattern})[ \t]*{terminator}", data, re.M))
    if len(matches) != 1:
        raise ValueError(f"Configuração {name} ausente ou ambígua no tutorial {TUTORIAL}.")
    return matches[0]


def prepare_smoke(tutorial, case, exchanges=5, *, diameter=None, density=None, record_frames=False, setup=None, gravity=None):
    if exchanges < 1:
        raise ValueError("Informe pelo menos uma troca CFD–DEM.")
    if case.exists():
        raise FileExistsError(f"Escolha uma pasta nova: {case}.")
    if setup is not None:
        setup.validate(diameter)
    case.parent.mkdir(parents=True, exist_ok=True)
    number = r"[0-9.eE+-]+"
    control_path = Path("CFD/system/controlDict")
    dem_path = Path("DEM/in.liggghts_run")
    coupling_path = Path("CFD/constant/couplingProperties")
    control = (tutorial / control_path).read_text(encoding="utf-8")
    dem = (tutorial / dem_path).read_text(encoding="utf-8")
    coupling = (tutorial / coupling_path).read_text(encoding="utf-8")
    delta = Decimal(setting(control, "deltaT", number)[1])
    dem_dt = Decimal(setting(dem, "timestep", number, terminator=r"(?=\s|$)")[1])
    stride = int(setting(coupling, "couplingInterval", r"\d+")[1])
    if stride != 100 or dem_dt != Decimal("0.00001") or delta != dem_dt * stride:
        raise ValueError("Use o tutorial oficial settlingTestMPI com Δt CFD de 0,001 s e 100 passos DEM por troca.")
    if (setting(control, "application", r"\w+")[1] != SOLVER
            or setting(coupling, "dataExchangeModel", r"\w+")[1] != "twoWayMPI"):
        raise ValueError("O tutorial deve usar cfdemSolverPiso e twoWayMPI.")
    particle = {}
    if diameter is not None and density is not None:
        if not all(math.isfinite(value) and value > 0 for value in (diameter, density)):
            raise ValueError("Informe diâmetro e densidade positivos para a partícula.")
        pattern = (rf"(^[ \t]*set[ \t]+group[ \t]+all[ \t]+diameter[ \t]+){number}"
                   rf"([ \t]+density[ \t]+){number}(?=\s|$)")
        dem, count = re.subn(pattern, lambda match: f"{match[1]}{diameter:.15g}{match[2]}{density:.15g}", dem, flags=re.M)
        if count != 1:
            raise ValueError("A definição de diâmetro e densidade da partícula é ambígua ou está ausente.")
        particle = {"diameter_m": diameter, "particle_density_kg_m3": density}
    cfd_steps = {
        "endTime": str(delta * exchanges),
        "writeControl": "timeStep",
        "writeInterval": "1" if record_frames else str(exchanges),
        "runTimeModifiable": "false",
    }
    for key, value in cfd_steps.items():
        match = setting(control, key, r"[\w.+-]+")
        control = control[:match.start(1)] + value + control[match.end(1):]
    # Keep the standard case's physical inputs intact. Copy only input files,
    # excluding logs, old time directories, and decomposed meshes.
    with TemporaryDirectory(prefix="cfdem-", dir=case.parent) as temporary:
        work = Path(temporary) / "case"
        paths = [dem_path]
        for folder in ("CFD/0", "CFD/constant", "CFD/system"):
            paths.extend(path.relative_to(tutorial) for path in (tutorial / folder).iterdir()
                         if path.is_file() and not path.name.startswith(("log", ".")))
        digest = hashlib.sha256()
        for relative in sorted(paths):
            target = work / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            data = (tutorial / relative).read_bytes()
            digest.update(relative.as_posix().encode() + b"\0" + hashlib.sha256(data).digest())
            if relative == control_path:
                target.write_text(control, encoding="utf-8", newline="\n")
            elif relative == dem_path and particle:
                target.write_text(dem, encoding="utf-8", newline="\n")
            else:
                # A Git checkout on Windows can have CRLF.
                target.write_bytes(data.replace(b"\r\n", b"\n"))
        for relative in (Path("CFD/system/blockMeshDict"), Path("CFD/system/decomposeParDict"),
                         coupling_path, dem_path):
            if not (work / relative).is_file():
                raise ValueError(f"Arquivo obrigatório do tutorial ausente: {relative}.")
        blocks = (work / "CFD/system/blockMeshDict").read_text(encoding="utf-8")
        decompose = (work / "CFD/system/decomposeParDict").read_text(encoding="utf-8")
        if (len(re.findall(r"^[ \t]*hex\b", blocks, re.M)) != 1
                or not re.search(r"^[ \t]*hex\s*\([^)]*\)\s*\(\s*4\s+20\s+4\s*\)", blocks, re.M)
                or setting(decompose, "numberOfSubdomains", r"\d+")[1] != "2"
                or len(re.findall(r"^[ \t]*create_atoms\s+1\s+single\b", dem, re.M)) != 1
                or len(re.findall(r"^[ \t]*create_atoms\b", dem, re.M)) != 1):
            raise ValueError("Use a malha original de 320 células, dois processos e uma partícula do settlingTestMPI.")
        config = {
            "tutorial": TUTORIAL, "source_sha256": digest.hexdigest(),
            "cells": 320, "particles": 1, "ranks": 2, "exchanges": exchanges,
            "dem_steps": exchanges * stride, "end_time_s": str(delta * exchanges),
            **particle,
        }
        if setup is not None:
            configure_box(work, setup, diameter, dem)
            config.update(cells=math.prod(setup.cells), dimensions_m=setup.dimensions, mesh_cells=setup.cells,
                          planar=setup.box.planar, flow_axis="XY"[setup.axis], inlet_speed_m_s=setup.speed,
                          flow_model="kEpsilon" if setup.turbulent else "laminar")
        if gravity is not None:
            gravity.validate_dimension(bool(setup and setup.box.planar))
            path = work / dem_path
            path.write_text(dem_gravity(path.read_text(encoding="utf-8"),gravity),encoding="utf-8",newline="\n")
            (work / "CFD/constant/g").write_text(gravity_field(gravity),encoding="ascii")
            config.update(gravity_enabled=gravity.enabled,gravity_m_s2=gravity.vector)
        write_json(work / "cfdem-input.json", config)
        work.rename(case)
    return case


def dem_samples(path):
    rows = []
    for line in path.read_text(encoding="ascii").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        row = tuple(map(float, line.split()))
        if len(row) != 4 or not all(math.isfinite(value) for value in row):
            raise ValueError("A amostra DEM deve conter tempo e três componentes de velocidade finitos.")
        rows.append(row)
    return rows


def particle_positions(cfd, times):
    """Read CFDEM's ASCII positions from the MPI rank that owns the particle."""
    scalar = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
    record = re.compile(rf"^[ \t]*\([ \t]*({scalar})[ \t]+({scalar})[ \t]+({scalar})[ \t]*\)[ \t]+\d+[ \t]*$", re.M)
    positions = {}
    metadata=cfd.parent/"cfdem-input.json"
    config=json.loads(metadata.read_text(encoding="utf-8")) if metadata.is_file() else {}
    bounds=config.get("periodic_bounds_m")
    axes=config.get("periodic_axes",(False,False,False))
    for time in times:
        points = tuple(tuple(map(float, match.groups()))
                       for path in sorted(cfd.glob(f"processor*/{time}/lagrangian/particleCloud/positions"))
                       for match in record.finditer(path.read_text(encoding="ascii")))
        if points and all(math.isfinite(value) for point in points for value in point):
            if bounds and any(axes):points=tuple(canonical_position(point,*bounds,axes) for point in points)
            positions[time] = tuple(dict.fromkeys(points))
    return positions


@dataclass(frozen=True)
class DemParticle:
    identifier: int
    position: tuple
    velocity: tuple
    radius: float


def particle_trajectory(case, times, dt):
    """Read selected DEM frames for the in-app viewer, retaining particle IDs."""
    return dict(iter_particle_frames(case, dt, times=times))


def iter_particle_frames(case, dt, *, times=None):
    """Stream native DEM frames independently of the reconstructed CFD subset."""
    path = case / "DEM/post/particles.lammpstrj"
    if not dt or not path.is_file():
        return {}
    wanted = {round(float(time) / dt): time for time in times} if times is not None else None
    fields = "id x y z vx vy vz radius".split()
    with path.open(encoding="ascii") as stream:
        for line in stream:
            if line.strip() != "ITEM: TIMESTEP":
                continue
            step = int(next(stream, ""))
            if next(stream, "").strip() != "ITEM: NUMBER OF ATOMS":
                raise ValueError("Contagem de partículas ausente no dump DEM.")
            count = int(next(stream, ""))
            header = next(stream, "")
            box=None
            if header.startswith("ITEM: BOX BOUNDS"):
                flags=header.split()[3:]
                rows=[tuple(map(float,next(stream, "").split())) for _ in range(3)]
                if len(flags)==3 and all(len(row)==2 for row in rows):
                    low,high=tuple(zip(*rows))
                    if any(b<=a for a,b in zip(low,high)):
                        raise ValueError("Caixa DEM inválida no dump de partículas.")
                    box=low,high,tuple(flag=="pp" for flag in flags)
                header = next(stream, "")
            if not header.startswith("ITEM: ATOMS "):
                raise ValueError("Cabeçalho de partículas ausente no dump DEM.")
            columns = header.split()[2:]
            indices = [columns.index(field) for field in fields]
            points = []
            for _ in range(count):
                row = next(stream, "").split()
                if len(row) != len(columns):
                    raise ValueError("Registro de partículas incompleto no dump DEM.")
                if wanted is None or step in wanted:
                    identifier, *values = (row[index] for index in indices)
                    x, y, z, vx, vy, vz, radius = map(float, values)
                    if radius <= 0 or not all(math.isfinite(value) for value in (x, y, z, vx, vy, vz, radius)):
                        raise ValueError("Posição, raio ou velocidade inválida no dump DEM.")
                    # LIGGGHTS applies PBC during neighbour rebuilds; output can
                    # briefly lie beyond a face. Display the equivalent box image.
                    position=canonical_position((x,y,z),*box) if box else (x,y,z)
                    points.append(DemParticle(int(identifier), position, (vx, vy, vz), radius))
            if wanted is None or step in wanted:
                time = format(step * dt, ".15g") if wanted is None else wanted[step]
                yield time, tuple(sorted(points, key=lambda point: point.identifier))


def paraview_case(case, times, positions, velocities, *, trajectory=None):
    """Expose reconstructed fluid fields and the DEM samples as ParaView datasets."""
    cfd = case / "CFD"
    marker = cfd / "case.foam"
    if not times or not (cfd / "constant/polyMesh/points").is_file():
        raise ValueError("Não há malha e campos CFD gravados para abrir no ParaView.")
    if not marker.exists():
        marker.touch()
    metadata = case / "cfdem-input.json"
    config = json.loads(metadata.read_text(encoding="utf-8")) if metadata.is_file() else {}
    dt = config.get("dem_dt_s")
    ranks = processor_results(cfd)
    rank_times = field_times(ranks[0]) if ranks else []
    labels = {round(float(time) / dt): time for time in (*rank_times, *times)} if dt else {}
    end = max(map(float, times))
    trajectory = trajectory or {}
    positions = dict(positions)

    def frames():
        if dt and (case / "DEM/post/particles.lammpstrj").is_file():
            # Read the full dump even when the viewer has cached only one frame.
            # Export incrementally rather than retaining every particle in RAM.
            for time, records in iter_particle_frames(case, dt):
                if float(time) <= end + max(1e-12, dt * 1e-4):
                    name = labels.get(round(float(time) / dt), time)
                    yield name, tuple(p.position for p in records), records
        else:
            positions.update({time: tuple(p.position for p in records) for time, records in trajectory.items()})
            if rank_times:
                for time, points in particle_positions(cfd, rank_times).items():
                    positions.setdefault(time, points)
            for time in sorted(positions, key=float):
                if float(time) <= end + 1e-8:
                    yield time, positions[time], trajectory.get(time, ())

    output = case / "foamlsn-paraview"
    output.mkdir(exist_ok=True)
    series = Element("VTKFile", type="Collection", version="0.1", byte_order="LittleEndian")
    collection = SubElement(series, "Collection")
    velocity_at = {row[0]: row[1:] for row in velocities}
    exported = 0
    for index, (time, points, records) in enumerate(frames()):
        exported += 1
        name = f"particula-{index:06d}.vtp"
        vtk = Element("VTKFile", type="PolyData", version="0.1", byte_order="LittleEndian")
        count = str(len(points))
        mesh = SubElement(SubElement(vtk, "PolyData"), "Piece", NumberOfPoints=count, NumberOfVerts=count,
                          NumberOfLines="0", NumberOfStrips="0", NumberOfPolys="0")
        velocity = velocity_at.get(float(time))
        point_data = SubElement(mesh, "PointData")
        if records:
            SubElement(point_data, "DataArray", type="Int64", Name="ID", format="ascii").text = " ".join(str(p.identifier) for p in records)
            SubElement(point_data, "DataArray", type="Float64", Name="Raio_m", format="ascii").text = " ".join(str(p.radius) for p in records)
            SubElement(point_data, "DataArray", type="Float64", Name="Velocidade_DEM", NumberOfComponents="3",
                       format="ascii").text = " ".join(str(v) for p in records for v in p.velocity)
        else:
            if velocity is not None and len(points) == 1:
                SubElement(point_data, "DataArray", type="Float64", Name="Velocidade_DEM", NumberOfComponents="3",
                           format="ascii").text = " ".join(map(str, velocity))
            SubElement(point_data, "DataArray", type="Int64", Name="ID", format="ascii").text = " ".join(str(i+1) for i in range(len(points)))
            radius = config.get("diameter_m", .0001) / 2
            SubElement(point_data, "DataArray", type="Float64", Name="Raio_m", format="ascii").text = " ".join(str(radius) for _ in points)
        SubElement(SubElement(mesh, "Points"), "DataArray", type="Float64", NumberOfComponents="3",
                   format="ascii").text = " ".join(str(v) for point in points for v in point)
        vertices = SubElement(mesh, "Verts")
        SubElement(vertices, "DataArray", type="Int32", Name="connectivity", format="ascii").text = " ".join(map(str, range(len(points))))
        SubElement(vertices, "DataArray", type="Int32", Name="offsets", format="ascii").text = " ".join(map(str, range(1, len(points) + 1)))
        ElementTree(vtk).write(output / name, encoding="utf-8", xml_declaration=True)
        SubElement(collection, "DataSet", timestep=time, group="", part="0", file=name)
    if not exported:
        return marker, ()
    particles = output / "particulas.pvd"
    ElementTree(series).write(particles, encoding="utf-8", xml_declaration=True)
    decomposed = config.get('reconstruction_mode')=='decomposed' or len(rank_times) > len(times)
    write_scene(case, {**config, "paraview_decomposed": decomposed})
    return marker, (particles,)


def summarize_smoke(case, config, elapsed=None, *, stopped=False):
    end = float(config["end_time_s"])
    fields=CaseFields(case/'CFD',decomposed=True if config.get('reconstruction_mode')=='decomposed' else None)
    reconstructed = [time for time in field_times(case / "CFD") if float(time) > 0]
    available=[time for time in fields.times if float(time)>0]
    final = case / "CFD" / available[-1] if available else None
    if stopped and final:
        config = {**config, "requested_end_time_s": config["end_time_s"], "end_time_s": final.name,
                  "stopped": float(final.name) < end - 1e-8}
        end = float(final.name)
    elif final and not math.isclose(float(final.name), end, rel_tol=0, abs_tol=1e-8):
        final = None
    if final is None or any(not fields.has_field(final.name,field) for field in ("U", "p", "voidfraction")):
        raise RuntimeError("Os resultados não contêm U, p e voidfraction completos no tempo final esperado.")
    rows = dem_samples(case / "DEM/post/velocity.txt")
    if stopped:
        rows = [row for row in rows if row[0] <= end + 1e-8]
    if not rows or not math.isclose(rows[-1][0], end, rel_tol=0, abs_tol=1e-8):
        raise RuntimeError("O DEM não gravou a velocidade da partícula no tempo final do CFD.")
    if config.get("stopped"):
        target = float(config["requested_end_time_s"])
        config["exchanges_completed"] = round(end * config["exchanges"] / target)
        if config.get("dem_dt_s"):
            config["dem_steps_completed"] = round(end / config["dem_dt_s"])
    summary = {**config, "elapsed_s": round(elapsed, 3) if elapsed is not None else None,
               "dem_samples": len(rows),
               "particle_velocity_m_s": list(rows[-1][1:]), "cfd_output": final.name,
               "reconstructed_frames": len(reconstructed),'available_frames':len(available)}
    if config.get("insertion_events"):
        logfile = case / "cfdem.log"
        log = logfile.read_text(encoding="utf-8", errors="replace") if logfile.is_file() else ""
        inserted = len(re.findall(r"(?m)^FOAMLSN_INSERTED step=\d+\s*$", log))
        skipped = len(re.findall(r"(?m)^FOAMLSN_INSERTION_SKIPPED step=\d+.*$", log))
        summary.update(particles_requested=config["particles"],
                       particles_inserted=len(config.get("initial_positions_m", ())) + inserted,
                       insertions_skipped=skipped)
    if config.get("dem_dt_s"):
        trajectory = particle_trajectory(case, [final.name], config["dem_dt_s"])
        if final.name in trajectory:
            summary["particles_final"] = len(trajectory[final.name])
    times = fields.times
    trajectory = particle_trajectory(case, times, config.get("dem_dt_s"))
    positions = particle_positions(case / "CFD", times)
    if config.get("initial_positions_m") and "0" in times:
        positions.setdefault("0", config["initial_positions_m"])
    if (case / "CFD/constant/polyMesh/points").is_file():
        paraview_case(case, times, positions, rows, trajectory=trajectory)
    write_json(case / "cfdem-result.json", summary)
    return summary


def reconstruct_cfdem_sample(case, count):
    times = [time for time in field_times(case / "processor0") if float(time) > 0]
    if not times or count < 1:
        raise ValueError("Informe a quantidade de quadros e verifique os tempos gravados pelo solver MPI.")
    selected = [times[index] for index in sample_frame_indices(len(times), count)]
    print(f"Reconstruindo {len(selected)} de {len(times)} tempos CFD.", flush=True)
    for start in range(0, len(selected), 250):
        batch = selected[start:start + 250]
        subprocess.run(["reconstructPar", "-noZero", "-noLagrangian", "-time", ",".join(batch)],
                       cwd=case, check=True)
    if set(selected).difference(field_times(case)):
        raise RuntimeError("O reconstructPar não gravou todos os quadros CFD selecionados.")


def run_profile(backend, profile, mode, case, timeout, emit, cancel, *, ranks=None, reconstruction=None,
                solver=None, particle_geometry=None):
    if profile and not PurePosixPath(profile).is_absolute():
        raise ValueError("O perfil CFD–DEM deve ser o caminho Linux absoluto de um script de ambiente.")
    cwd = backend._path(case)
    command = [*backend._shell(), "-c", 'exec python3 "$@"', "foamlsn-cfdem",
               backend._path(SUPERVISOR), "--command", cwd, "timeout", "--kill-after=5s",
               str(timeout), "bash", backend._path(DRIVER), mode, profile]
    if ranks is not None:
        command.append(str(ranks))
        if reconstruction is not None:
            selection, frames = reconstruction
            command.extend((selection, str(frames)))
            if solver is not None:
                command.append(solver)
                if particle_geometry is not None:
                    command.append(particle_geometry)
    return backend.run_command(command, emit, cancel)


def run_settling(backend, profile, case, exchanges, timeout, emit, cancel, *, diameter, density, setup=None, stop=None, gravity=None):
    if case.exists():
        raise FileExistsError(f"Escolha uma pasta nova: {case}.")
    case.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="cfdem-template-", dir=case.parent) as directory:
        tutorial = Path(directory)
        if run_profile(backend, profile, "template", tutorial, 20, emit, cancel):
            raise RuntimeError("Não foi possível carregar o tutorial do CFDEM. Consulte o console.")
        prepare_smoke(tutorial, case, exchanges, diameter=diameter, density=density, record_frames=True, setup=setup, gravity=gravity)
    return run_smoke(backend, profile, case, timeout, emit, cancel, stop=stop)


def run_smoke(backend, profile, case, timeout, emit, cancel, *, prepared_mesh=False, stop=None):
    if timeout is not None and timeout < 1:
        raise ValueError("Informe um limite de execução positivo em segundos.")
    config = json.loads((case / "cfdem-input.json").read_text(encoding="utf-8"))
    if (case / "CFD/processor0").exists() or (not prepared_mesh and (case / "CFD/constant/polyMesh").exists()):
        raise ValueError("Este ensaio já foi iniciado. Prepare uma nova cópia do tutorial para repetir.")
    started = time.monotonic()
    with (case / "cfdem.log").open("w", encoding="utf-8") as report:
        def relay(line):
            report.write(line)
            emit(line)

        reconstruction = (config.get("reconstruction_mode", "all"), config.get("reconstruction_frames_requested", 10))
        with solver_stop(case / "CFD", stop, relay):
            code = run_profile(backend, profile, "project" if prepared_mesh else "run", case, timeout or 0, relay, cancel,
                               ranks=config["ranks"] if prepared_mesh else None,
                               reconstruction=reconstruction if prepared_mesh else None, solver=config.get("solver"),
                               particle_geometry=config.get("particle_geometry"))
    if code in (124, 137):
        raise RuntimeError(f"O ensaio foi interrompido após atingir o limite de execução. Consulte {case / 'cfdem.log'}.")
    if code:
        raise RuntimeError(f"Falha no ambiente ou na execução CFD–DEM (código {code}). Consulte {case / 'cfdem.log'}.")
    return summarize_smoke(case, config, time.monotonic() - started, stopped=stopping(stop))
