"""Portable project bundles and post-processing exports."""

import csv
import json
import math
import ntpath
import shutil
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from .backend import Cancelled
from .field_data import field_times, processor_results, read_items
from .mesh import run_case_command
from .project import Project
from .solution_results import internal_values
from .case_fields import CaseFields


PROJECT_FILE = "project.foamstudio.json"
CASE_FOLDER = "project.foamstudio-cases"
_is_reserved = getattr(ntpath, "isreserved", lambda name: PureWindowsPath(name).is_reserved())
EXPORT_FORMATS = {
    "openfoam": "OpenFOAM / ParaView (.foam)",
    "vtk": "VTK XML (.vtm, .vtu e .series)",
    "legacy": "VTK legado (.vtk)",
    "ensight": "EnSight Gold (.case)",
    "csv": "Campos por célula e resíduos (.csv)",
    "json": "Resumo da simulação (.json)",
}
CONVERTERS = {
    "vtk": ("VTK", ".vtm", ("foamToVTK", "-surfaceFields")),
    "legacy": ("VTK", ".vtk", ("foamToVTK", "-legacy", "-poly-decomp")),
    "ensight": ("EnSight", ".case", ("foamToEnsight",)),
}


def _check_cancel(cancel):
    if cancel.is_set():
        raise Cancelled("Operação cancelada.")


def _require_new(path):
    if path.exists() or path.is_symlink():
        raise FileExistsError(f"A pasta já existe. Escolha outro destino.\n{path}")


def _case_files(case, include):
    for source in sorted(case.iterdir()):
        if not include(source):
            continue
        if source.is_file():
            yield source
        elif source.is_dir():
            yield from (file for file in source.rglob("*") if file.is_file())


def _solution_files(case, *, include_processors=False):
    roots = {"constant", "system", *field_times(case), "0", "case.foam", "input.json",
             "engine.json", "result.json", "residuals.csv"}
    result = case / "result.json"
    if include_processors and result.is_file() and json.loads(result.read_text(encoding="utf-8")).get("reconstruction"):
        roots.update(rank.name for rank in processor_results(case))
        roots.add("decomposed")
    return _case_files(case, lambda item: item.name in roots or item.suffix == ".log")


def save_bundle(destination, project, mesh, solution, cancel):
    """Save the editable project plus its matching mesh and latest result."""
    with TemporaryDirectory(dir=destination.parent, prefix=".foamstudio-") as temp:
        stage = Path(temp)
        project.save(stage / PROJECT_FILE)
        archive = stage / "project.zip"
        with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=3) as output:
            output.write(stage / PROJECT_FILE, PROJECT_FILE)
            if mesh:
                root = PurePosixPath(CASE_FOLDER, mesh.name)
                for file in _case_files(mesh, lambda item: item.name != "simulations"):
                    _check_cancel(cancel)
                    output.write(file, root / file.relative_to(mesh).as_posix())
                if solution:
                    run = root / "simulations" / solution.name
                    for file in _solution_files(solution, include_processors=True):
                        _check_cancel(cancel)
                        output.write(file, run / file.relative_to(solution).as_posix())
        _check_cancel(cancel)
        archive.replace(destination)


def restore_bundle(archive, parent, cancel):
    destination = parent / archive.stem
    _require_new(destination)
    with TemporaryDirectory(dir=parent, prefix=".foamstudio-") as temp:
        stage = Path(temp) / "project"
        stage.mkdir()
        try:
            with ZipFile(archive) as bundle:
                for member in bundle.infolist():
                    _check_cancel(cancel)
                    names = member.filename.rstrip("/").split("/")
                    if (not all(name and name not in (".", "..") and not name.endswith((".", " "))
                                and not any(ord(char) < 32 or char in '\\:<>|"?*' for char in name)
                                and not _is_reserved(name)
                                for name in names)
                        or not (names == [PROJECT_FILE] or names[0] == CASE_FOLDER)):
                        raise ValueError("O ZIP contém um caminho incompatível com um projeto FoamStudio.")
                    path = stage.joinpath(*names)
                    if member.is_dir():
                        path.mkdir(parents=True, exist_ok=True)
                    else:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        with bundle.open(member) as source, path.open("xb") as output:
                            shutil.copyfileobj(source, output, length=1024 * 1024)
        except (BadZipFile, NotImplementedError) as error:
            raise ValueError("Não foi possível ler o ZIP do projeto.") from error
        Project.load(stage / PROJECT_FILE)
        _check_cancel(cancel)
        _require_new(destination)
        stage.rename(destination)
    return destination / PROJECT_FILE


def _copy_solution(case, destination, cancel, *, include_processors=False):
    for source in _solution_files(case, include_processors=include_processors):
        _check_cancel(cancel)
        path = destination / source.relative_to(case)
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, path)
    (destination / "case.foam").touch()


def _convert(stage, backend, command, emit, cancel):
    _check_cancel(cancel)
    data=CaseFields(stage)
    if data.decomposed:
        command=('mpirun','-np',str(len(data.ranks)),*command,'-parallel','-fileHandler','uncollated')
    if run_case_command(stage, backend, list(command), emit, cancel):
        raise RuntimeError(f"{command[0]} falhou. Consulte o console.")


def _write_csv(stage, destination, backend, emit, cancel):
    # A standalone ':' is an application separator to mpirun.
    _convert(stage, backend, ("postProcess", "-func", "writeCellCentres", "-time", "0:"), emit, cancel)
    data=CaseFields(stage)
    times = data.times
    scalars = ("k", "epsilon", "omega", "nut")
    fields = [name for name in scalars if any(data.has_field(time,name) for time in times)]
    if not times:
        raise ValueError("Nenhum campo U e p disponível para exportação.")
    mesh = stage / "constant/polyMesh"
    count = None
    with (destination / "fields.csv").open("w", newline="", encoding="ascii") as output:
        writer = csv.writer(output)
        writer.writerow(("time", "cell_id", "x_m", "y_m", "z_m", "Ux_m_s", "Uy_m_s", "Uz_m_s",
                         "speed_m_s", "p_m2_s2", *fields))
        for time in times:
            _check_cancel(cancel)
            folder = stage / time
            if (folder / "polyMesh/owner").is_file():
                mesh = folder / "polyMesh"
                count = None
            if count is None:
                labels = (max(read_items(mesh / name, lambda body: list(map(int, body.split()))), default=-1)
                          for name in ("owner", "neighbour"))
                count = max(labels) + 1
            centres = data.read(time,'C','vector',count,vectors=True)
            velocity = data.read(time,'U','vector',count,vectors=True)
            pressure = data.read(time,'p','scalar',count)
            turbulence = [data.read(time,name,'scalar',count) if data.has_field(time,name) else [""] * count
                          for name in fields]
            for index, (centre, speed, p, *values) in enumerate(zip(centres, velocity, pressure, *turbulence)):
                if index % 4096 == 0:
                    _check_cancel(cancel)
                writer.writerow((time, index, *centre, *speed, math.hypot(*speed), p, *values))
    if (stage / "residuals.csv").is_file():
        shutil.copy2(stage / "residuals.csv", destination)


def export_result(case, destination, format_key, backend, emit, cancel):
    """Export a complete run without changing the original OpenFOAM case."""
    formats = tuple(EXPORT_FORMATS) if format_key == "all" else (format_key,)
    if not all(key in EXPORT_FORMATS for key in formats):
        raise ValueError("Formato de exportação desconhecido.")
    _require_new(destination)
    with TemporaryDirectory(dir=destination.parent, prefix=".foamstudio-") as temp:
        scratch = Path(temp)
        result = scratch / "result"
        result.mkdir()
        stage = scratch / "case"
        if any(key in (*CONVERTERS, "csv") for key in formats):
            _copy_solution(case, stage, cancel,include_processors=CaseFields(case).decomposed)
        for key in formats:
            _check_cancel(cancel)
            emit(f"Exportando {EXPORT_FORMATS[key]}\n")
            folder = result / key if format_key == "all" else result
            folder.mkdir(exist_ok=True)
            if key == "openfoam":
                _copy_solution(case, folder, cancel, include_processors=True)
            elif key in CONVERTERS:
                name, suffix, command = CONVERTERS[key]
                _convert(stage, backend, command, emit, cancel)
                converted = stage / name
                if not converted.is_dir() or not any(converted.rglob(f"*{suffix}")):
                    raise RuntimeError(f"{command[0]} não produziu arquivos {suffix}. Consulte o console.")
                for path in converted.iterdir():
                    path.rename(folder / path.name)
                converted.rmdir()
            elif key == "csv":
                _write_csv(stage, folder, backend, emit, cancel)
            else:
                shutil.copy2(case / "result.json", folder / "result.json")
        _check_cancel(cancel)
        _require_new(destination)
        result.rename(destination)


def export_coupled_result(case, destination, cancel):
    """Export the paired native CFD and DEM results together."""
    _require_new(destination)
    with TemporaryDirectory(dir=destination.parent, prefix=".foamstudio-") as temp:
        output = Path(temp) / "result.zip"
        with ZipFile(output, "w", ZIP_DEFLATED, compresslevel=3) as archive:
            for file in _case_files(case, lambda _: True):
                _check_cancel(cancel)
                archive.write(file, file.relative_to(case).as_posix())
        _check_cancel(cancel)
        _require_new(destination)
        output.rename(destination)
