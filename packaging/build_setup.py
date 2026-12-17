"""Embed the portable Windows build in a standalone installer."""

import argparse
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile


def build(portable, target):
    packaging = Path(__file__).resolve().parent
    setup_module = packaging.parent / "foamstudio/windows_setup.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as directory:
        staging = Path(directory)
        skip = {"__pycache__", "workspace", "installation.json"}
        replaced = {"foamstudio/windows_setup.py", "install_openfoam.sh", "install_cfdem.sh",
                    "cfdem-profile.sh", "uninstall.ps1"}
        with ZipFile(staging / "payload.zip", "w", ZIP_DEFLATED) as archive:
            for file in sorted(portable.rglob("*")):
                relative = file.relative_to(portable)
                if file.is_file() and not skip.intersection(relative.parts) and relative.as_posix() not in replaced:
                    archive.write(file, relative.as_posix())
            archive.write(setup_module, "foamstudio/windows_setup.py")
            for name in ("install_openfoam.sh", "install_cfdem.sh", "cfdem-profile.sh"):
                archive.writestr(name, (packaging / name).read_text(encoding="utf-8"))
            uninstall = (packaging / "uninstall.ps1").read_text(encoding="utf-8")
            archive.writestr("uninstall.ps1", uninstall.encode("utf-8-sig"))
        (staging / "setup.rc").write_text('101 RCDATA "payload.zip"\n', encoding="ascii")
        subprocess.run(["windres", "setup.rc", "-O", "coff", "-o", "setup.res"], cwd=staging, check=True)
        subprocess.run(["gcc", "-Wall", "-Wextra", "-Wno-unused-parameter", "-Os", "-municode", "-mwindows",
                        "-finput-charset=UTF-8", str(packaging / "windows_setup.c"),
                        str(staging / "setup.res"), "-lshell32", "-o", str(target)], check=True)
    subprocess.run([str(target), "--smoke-test"], timeout=45, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("portable", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    build(args.portable.resolve(), args.target.resolve())
