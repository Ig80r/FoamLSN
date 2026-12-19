"""Parallel desktop entry point. Keep the private runtime isolated from Tk installs."""
from pathlib import Path
import sys

if sys.platform == "win32" and getattr(sys, "frozen", False) is False:
    private = Path(__file__).resolve().parent / "build" / "qt-deps"
    if private.is_dir() and Path(sys.executable).name.lower() == "pythonw.exe":
        sys.path.insert(0, str(private))

from ui_qt.shell import launch

if __name__ == "__main__":
    raise SystemExit(launch())
