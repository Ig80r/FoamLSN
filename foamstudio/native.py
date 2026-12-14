"""Load the optional renderer; build the local C source when a compiler is available."""
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
from functools import lru_cache
from tempfile import TemporaryDirectory


@lru_cache(maxsize=1)
def renderer():
    package = Path(__file__).resolve().parent
    target = package / ("_raster.dll" if os.name == "nt" else "_raster.so")
    try:
        return ctypes.CDLL(str(target))
    except OSError:
        pass
    source = package.parent / "packaging" / "raster.c"
    compiler = shutil.which("gcc") or shutil.which("clang")
    if not source.is_file() or not compiler:
        return None
    try:
        with TemporaryDirectory(dir=package, prefix=".renderer-") as folder:
            output = Path(folder) / target.name
            command = [compiler, "-O3", "-shared", "-std=c11", str(source), "-o", str(output)]
            if os.name != "nt":
                command += ["-fPIC", "-lm"]
            subprocess.run(command, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=25,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            os.replace(output, target)
        return ctypes.CDLL(str(target))
    except (OSError, subprocess.SubprocessError):
        return None
