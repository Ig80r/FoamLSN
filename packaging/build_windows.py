"""Build a portable Windows folder with the project and a private CPython."""

import argparse
import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def build(target, *, runtime_source=None, commit='working-tree'):
    root = Path(__file__).resolve().parents[1]
    installed = Path(sys.base_prefix)
    runtime = target / "runtime"
    if target.exists():raise FileExistsError('Escolha uma pasta de saída nova para o pacote portátil.')
    if runtime_source is not None:
        shutil.copytree(runtime_source,runtime,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    else:
        if sys.version_info<(3,12):raise RuntimeError('Use CPython >=3.12 ou informe --runtime com um runtime privado compatível.')
        runtime.mkdir(parents=True)
        version = f"{sys.version_info.major}{sys.version_info.minor}"
        for name in ("pythonw.exe", "python3.dll", f"python{version}.dll", "LICENSE.txt",
                     "vcruntime140.dll", "vcruntime140_1.dll"):
            shutil.copy2(installed / name, runtime)
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "test", "tests", "_test*", "*.lib", "nmake")
        for name in ("DLLs", "tcl"):
            shutil.copytree(installed / name, runtime / name, ignore=ignore)
        with ZipFile(runtime / f"python{version}.zip", "w", ZIP_DEFLATED) as archive:
            sources = installed / "Lib"
            omitted = {"__pycache__", "test", "tests", "site-packages", "idlelib", "ensurepip"}
            for file in sources.rglob("*"):
                relative = file.relative_to(sources)
                if not omitted.intersection(relative.parts) and file.suffix == ".py":
                    archive.write(file, relative.as_posix())
        (runtime / f"python{version}._pth").write_text(f"python{version}.zip\n.\nDLLs\n..\n", encoding="ascii")
    for name in ("foamstudio", "examples"):
        shutil.copytree(root / name, target / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.so", "*.dll", "*.pyd", "*-cases", ".renderer-*"))
    shutil.copy2(root / "README.md", target)
    shutil.copy2(root / "CHANGELOG.md", target)
    app_version=tomllib.loads((root/'pyproject.toml').read_text(encoding='utf-8'))['project']['version']
    (target/'BUILDINFO.json').write_text(json.dumps({'version':app_version,'source_commit':commit,
         'architecture':'x86_64','python_dlls':sorted(p.name for p in runtime.glob('python*.dll'))},indent=2)+'\n',encoding='utf-8')
    python=runtime/'pythonw.exe'
    subprocess.run([str(python),'-c','import sys, tkinter; assert sys.version_info >= (3,12)'],cwd=target,check=True)
    subprocess.run(["gcc", "-O3", "-shared", "-std=c11", str(root / "packaging/raster.c"),
                    "-o", str(target / "foamstudio/_raster.dll")], check=True)
    subprocess.run(["gcc", "-O3", "-shared", "-std=c11", str(root / "packaging/cuts.c"),
                    "-o", str(target / "foamstudio/_slicer.dll")], check=True)
    subprocess.run([str(python), "-c", """
from foamstudio.raster import PlanarRaster
renderer = PlanarRaster.build([((0, 0), (1, 0), (1, 1), (0, 1))])
red = bytes((255, 0, 0))
image, labels = renderer.render(2, 2, 2, 2, (0, 2), bytes(3), red, pick=True)
assert list(labels) == [1, 1, 1, 1] and image.endswith(red * 4)
from foamstudio.volume_view import Surface, _draw
import ctypes as ct
face = Surface(((0, 0, 1), (2, 0, 1), (0, 2, 1)), ((0, 1, 2),), (0,))
vertices = (ct.c_double * 9)(*(v for p in face.points for v in p))
triangles, ids = face.native
pixels, picked = ct.create_string_buffer(12), (ct.c_uint32 * 4)()
assert _draw(vertices, triangles, 1, red, ids, pixels, picked, 2, 2, 0)
assert picked[0] == 1 and pixels.raw[:3] == red
"""], cwd=target, check=True)
    subprocess.run(["gcc", "-Os", "-municode", "-mwindows", str(root / "packaging/windows_launcher.c"),
                    "-o", str(target / "FoamStudio.exe")], check=True)
    subprocess.run([str(target / "FoamStudio.exe"), "--smoke-test"], timeout=20, check=True)
    with ZipFile(target.parent / f"{target.name}.zip", "w", ZIP_DEFLATED) as archive:
        for file in target.rglob("*"):
            if file.is_file() and "__pycache__" not in file.parts:
                archive.write(file, file.relative_to(target.parent).as_posix())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path)
    parser.add_argument('--runtime',type=Path,help='Runtime privado CPython >=3.12 com Tkinter, DLLs e arquivo ._pth.')
    parser.add_argument('--source-commit',default='working-tree')
    args=parser.parse_args()
    build(args.target.resolve(),runtime_source=args.runtime,commit=args.source_commit)
