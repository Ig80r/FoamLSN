"""Run explicitly selected Python geometry and particle scripts in a separate process."""

import codecs
import runpy
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from .backend import Cancelled
from .project import DemSettings, Project, mesh_methods


TEMPLATE = '''"""Exemplo: canal 2D com obstáculo circular."""

from dataclasses import replace

from foamstudio.geometry import Solid
from foamstudio.project import Box


def build(project):
    geometry = Box(length=1.0, height=0.2, depth=0.02, planar=True)
    obstacle = Solid("circle", "Obstáculo", .38, .10, .01, .035, .035, .02)
    mesh = replace(project.mesh, method="gmsh", nz=1, gmsh_size=.02)
    flow = replace(project.flow, adaptive=False)
    return replace(project, geometry=geometry, mesh=mesh, solids=(obstacle,), profile=None, flow=flow)
'''


PARTICLE_TEMPLATE = '''"""Exemplo de posições iniciais DEM. Coordenadas em metros."""


def particles(project):
    # Linha de partículas no interior de uma caixa que começa na origem.
    box = project.geometry
    count = project.dem.particles if project.dem else 1
    xs = (box.length * (0.2 + 0.6 * (i + 0.5) / count) for i in range(count))
    if box.planar:
        return [(x, box.height / 2) for x in xs]
    return [(x, box.height / 2, box.depth / 2) for x in xs]
'''

INSERTION_TEMPLATE = '''"""Inserção programada: metros, segundos e passos DEM.
Importe em Física → Inserção de partículas → Importar Python.
Cada evento pode definir step OU time_s, position e velocity (m/s).
O Python roda uma vez; o plano resultante é salvo no projeto.
"""

def insertion(project):
    box = project.geometry
    # Dez partículas por segundo durante um segundo, com velocidade inicial.
    for i in range(10):
        yield {"time_s": i / 10,
               "position": (box.length * .2, box.height * .75, box.depth / 2),
               "velocity": (.1, 0., 0.)}
'''


def run_geometry_script(script, project, emit, cancel, *, workspace):
    return run_project_script(script, project, emit, cancel, workspace=workspace)


def run_particle_script(script, project, emit, cancel, *, workspace):
    return run_project_script(script, project, emit, cancel, workspace=workspace, mode="particles")


def run_project_script(script, project, emit, cancel, *, workspace, mode="geometry"):
    if cancel.is_set():
        raise Cancelled("Script cancelado.")
    with TemporaryDirectory(dir=workspace, prefix=".foamstudio-geometry-") as directory:
        scratch = Path(directory).resolve()
        source, result = scratch / "input.json", scratch / "output.json"
        project.save(source)
        # Embedded Python's ._pth ignores cwd/PYTHONPATH and can point at an
        # older installation. Pin the child to the package running this window.
        package_root = Path(__file__).resolve().parents[1]
        bootstrap = ("import sys; sys.path.insert(0, sys.argv.pop(1)); "
                     "from foamstudio.geometry_script import _main; _main(*sys.argv[1:])")
        command = [sys.executable, "-u", "-X", "utf8", "-c", bootstrap, str(package_root),
                   str(script.resolve()), str(source), str(result)]
        if mode != "geometry":
            command.append(mode)
        logfile = scratch / "python.log"
        with logfile.open("wb") as log, logfile.open("rb") as reader:
            decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

            def forward(final=False):
                text = decoder.decode(reader.read(), final=final)
                if text:
                    emit(text)

            with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                  cwd=package_root,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
                while process.poll() is None:
                    forward()
                    if cancel.wait(.1):
                        process.kill()
                        raise Cancelled("Script cancelado.")
            forward(final=True)
        if process.returncode or not result.is_file():
            raise RuntimeError("O script Python falhou. Consulte o console.")
        return Project.load(result)


def _main(script, source, destination, mode="geometry"):
    sys.path.append(str(Path(script).parent))
    code = runpy.run_path(script)
    project = Project.load(Path(source))
    if mode == "particles":
        schedule = code.get("insertion")
        if callable(schedule):
            from decimal import Decimal, ROUND_CEILING
            dt = Decimal(str(project.flow.delta_t)) / (project.dem or DemSettings()).substeps
            events = []
            for row in schedule(project):
                if ("step" in row) == ("time_s" in row):
                    raise ValueError("Cada evento deve informar step OU time_s.")
                if "step" in row:
                    step = row["step"]
                else:
                    time = Decimal(str(row["time_s"]))
                    if not time.is_finite() or time < 0:
                        raise ValueError("O tempo de inserção deve ser finito e não negativo.")
                    step = int((time / dt).to_integral_value(rounding=ROUND_CEILING))
                events.append((step, tuple(row["position"]), tuple(row.get("velocity", (0., 0., 0.)))))
                if len(events) > 100000:
                    raise ValueError("O script excedeu 100000 eventos. Divida o plano de inserção.")
            dem = replace(project.dem or DemSettings(), insertion_mode="script", insertion_events=tuple(events))
            replace(project, dem=dem).save(Path(destination))
            return
        builder = code.get("particles")
        if not callable(builder):
            raise ValueError("Defina a função particles(project) no script.")
        points = tuple(builder(project))
        if not points:
            raise ValueError("O script deve gerar ao menos uma posição DEM.")
        dem = replace(project.dem or DemSettings(), positions_m=points, use_positions=True,
                      insertion_mode="initial", insertion_pattern="mesh", insertion_events=())
        replace(project, dem=dem).save(Path(destination))
        return
    builder = code.get("build")
    if not callable(builder):
        raise ValueError("Defina a função build(project) no script.")
    result = builder(project)
    if not isinstance(result, Project):
        raise TypeError("O script deve retornar um objeto Project.")
    if result.mesh.method not in mesh_methods(result.geometry.planar):
        raise ValueError("O método de malha do script não aceita a dimensão escolhida.")
    result.save(Path(destination))


if __name__ == "__main__":
    _main(*sys.argv[1:])
