"""Run an explicitly selected Python geometry script in a separate process."""

import runpy
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .backend import Cancelled
from .project import Project, mesh_methods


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


def run_geometry_script(script, project, emit, cancel, *, workspace):
    if cancel.is_set():
        raise Cancelled("Script cancelado.")
    with TemporaryDirectory(dir=workspace, prefix=".foamstudio-geometry-") as directory:
        scratch = Path(directory)
        source, result = scratch / "input.json", scratch / "output.json"
        project.save(source)
        command = [sys.executable, "-X", "utf8", "-m", "foamstudio.geometry_script",
                   str(script.resolve()), str(source), str(result)]
        logfile = scratch / "python.log"
        with logfile.open("wb") as log:
            with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
                while process.poll() is None:
                    if cancel.wait(.1):
                        process.kill()
                        raise Cancelled("Script cancelado.")
        output = logfile.read_text(encoding="utf-8", errors="replace")
        if output:
            emit(output + "\n")
        if process.returncode or not result.is_file():
            raise RuntimeError("O script Python falhou. Consulte o console.")
        return Project.load(result)


def _main(script, source, destination):
    sys.path.append(str(Path(script).parent))
    builder = runpy.run_path(script).get("build")
    if not callable(builder):
        raise ValueError("Defina a função build(project) no script.")
    result = builder(Project.load(Path(source)))
    if not isinstance(result, Project):
        raise TypeError("O script deve retornar um objeto Project.")
    if result.mesh.method not in mesh_methods(result.geometry.planar):
        raise ValueError("O método de malha do script não aceita a dimensão escolhida.")
    result.save(Path(destination))


if __name__ == "__main__":
    _main(*sys.argv[1:])
