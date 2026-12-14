"""Launch the desktop app or invoke meshing without a GUI."""

import argparse
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from . import __version__
from .backend import DEFAULT_FOAM_RC, FOAM_VERSIONS, Cancelled, OpenFoam
from .mesh import run_mesh
from .project import Box, Project, Resolution
from .simulation import run_simulation


def installation():
    path = Path(__file__).resolve().parents[1] / "installation.json"
    if sys.platform == "win32" and path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def main():
    installed = installation()
    parser = argparse.ArgumentParser(prog="foamstudio")
    parser.add_argument("--version", action="version", version=f"FoamLSN {__version__}")
    parser.add_argument("--smoke-test", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--distro", default=installed.get("distro", ""), help="Distribuição WSL.")
    parser.add_argument("--bashrc", default=installed.get("bashrc", DEFAULT_FOAM_RC),
                        help="Arquivo de ambiente no Linux. Padrão: automático.")
    parser.add_argument("--wsl-executable", default=installed.get("wsl_executable", "wsl.exe"),
                        help="Caminho do wsl.exe no Windows.")
    parser.add_argument("--foam-version", choices=FOAM_VERSIONS, default=installed.get("version", FOAM_VERSIONS[0]),
                        help="Versão OpenCFD selecionada. Padrão: %(default)s.")
    parser.add_argument("--gpu-bashrc", default=os.environ.get("FOAMSTUDIO_GPU_BASHRC", ""),
                        help="Arquivo bashrc de uma instalação OpenFOAM v2606 compilada para GPU.")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("diagnose", help="Verificar a integração com o OpenFOAM e listar utilitários.")
    create = commands.add_parser("new", help="Criar um projeto de caixa ou canal.")
    create.add_argument("project", type=Path)
    create.add_argument("--name", default="Canal retangular")
    create.add_argument("--size", nargs=3, type=float, default=(1, 0.2, 0.02), metavar=("X", "Y", "Z"))
    create.add_argument("--cells", nargs=3, type=int, default=(60, 20, 1), metavar=("NX", "NY", "NZ"))
    create.add_argument("--three-dimensional", action="store_true")
    mesh = commands.add_parser("mesh", help="Gerar e verificar a malha selecionada.")
    mesh.add_argument("project", type=Path)
    solve = commands.add_parser("simulate", help="Executar o solver selecionado sobre uma malha aprovada.")
    solve.add_argument("project", type=Path)
    args = parser.parse_args()
    backend = OpenFoam(args.distro.strip(), args.bashrc.strip(), args.foam_version,
                       args.gpu_bashrc.strip(), args.wsl_executable.strip())

    try:
        if args.command == "diagnose":
            code, message = backend.probe()
            print(message)
            return code
        if args.command == "new":
            if args.project.exists():
                raise FileExistsError(f"Já existe um projeto em {args.project}.")
            project = Project(args.name, Box(*args.size, not args.three_dimensional), Resolution(*args.cells))
            project.save(args.project)
            print(args.project.resolve())
            return 0
        if args.command == "mesh":
            path = args.project.resolve()
            project = Project.load(path)
            case = run_mesh(path, project, backend, lambda line: print(line, end="", flush=True), threading.Event())
            report = json.loads((case / "quality.json").read_text(encoding="utf-8"))
            print(report["status"])
            return 0 if report["status"].startswith("Aprovada") else 2
        if args.command == "simulate":
            path = args.project.resolve()
            case, result = run_simulation(path, Project.load(path), backend,
                                          lambda line: print(line, end="", flush=True), threading.Event())
            stamp = f"t = {result['time']} s" if result["transient"] else f"iteração {result['time']}"
            print(f"Resultado em {stamp}: {case / 'result.json'}")
            return 0 if result["converged"] or result["transient"] else 2
        from .ui import launch

        workspace = Path(installed["workspace"]) if "workspace" in installed else None
        return launch(backend, workspace=workspace, smoke_test=args.smoke_test)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        return 130 if isinstance(error, Cancelled) else 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
