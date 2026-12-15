"""Command transport for OpenCFD OpenFOAM on WSL or native Linux."""

import codecs
import io
import os
import re
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath


DEFAULT_FOAM_RC = "auto"
FOAM_VERSIONS = ("2606", "2512")
BRIDGE = Path(__file__).with_name("bridge.sh").resolve()


def wsl_path(path: Path | PureWindowsPath) -> str:
    windows_path = PureWindowsPath(path)
    if not re.fullmatch(r"[A-Za-z]:", windows_path.drive) or not windows_path.is_absolute():
        raise ValueError("O WSL precisa de um caminho absoluto de uma unidade local.")
    drive = windows_path.drive[0].lower()
    return "/mnt/" + drive + "/" + "/".join(windows_path.parts[1:])


def decode_output(data: bytes) -> str:
    if data.startswith(codecs.BOM_UTF16_LE):
        return data.decode("utf-16", errors="replace")
    if b"\0" in data[:80]:
        return data.decode("utf-16-le", errors="replace")
    return data.decode("utf-8", errors="replace")


class Cancelled(RuntimeError):
    pass


@dataclass(frozen=True)
class OpenFoam:
    distro: str = ""
    bashrc: str = DEFAULT_FOAM_RC
    version: str = FOAM_VERSIONS[0]
    gpu_bashrc: str = ""
    wsl_executable: str = "wsl.exe"

    def __post_init__(self):
        if self.version not in FOAM_VERSIONS:
            raise ValueError(f"Versão do OpenFOAM sem adaptador: {self.version}.")

    def _shell(self) -> list[str]:
        if sys.platform == "linux":
            return ["bash"]
        if sys.platform == "win32":
            prefix = [self.wsl_executable, "--distribution", self.distro] if self.distro else [self.wsl_executable]
            return [*prefix, "--exec", "bash"]
        raise OSError("Plataforma sem transporte OpenFOAM configurado.")

    def _path(self, path: Path) -> str:
        absolute = path.resolve()
        return wsl_path(absolute) if sys.platform == "win32" else absolute.as_posix()

    def _command(self, mode: str, *args: str) -> list[str]:
        return [*self._shell(), self._path(BRIDGE), mode, self.version, self.bashrc, *args]

    @staticmethod
    def _options():
        return {
            "stderr": subprocess.STDOUT,
            "stdout": subprocess.PIPE,
            "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
            "env": {**os.environ, "WSL_UTF8": "1"},
        }

    def probe(self) -> tuple[int, str]:
        sections = []
        if sys.platform == "win32":
            for flag in ("--version", "--list"):
                command = [self.wsl_executable, flag, *(["--verbose"] if flag == "--list" else [])]
                result = subprocess.run(command, timeout=20, **self._options())
                sections.append(decode_output(result.stdout).strip())
        result = subprocess.run(self._command("probe"), timeout=45, **self._options())
        sections.append(decode_output(result.stdout).strip())
        return result.returncode, "\n\n".join(sections)

    def run(self, args: list[str], case: Path, log, cancel: threading.Event) -> int:
        if cancel.is_set():
            raise Cancelled("Execução cancelada.")
        if args[0] == "gpu":
            command = [*self._shell(), self._path(BRIDGE), "gpu", self.version, self.gpu_bashrc,
                       args[1], "-case", self._path(case)]
        else:
            command = self._command("run", args[0], "-case", self._path(case), *args[1:])
        return self.run_command(command, log, cancel)

    def run_command(self, command, log, cancel):
        if cancel.is_set():
            raise Cancelled("Execução cancelada.")
        with subprocess.Popen(command, stdin=subprocess.PIPE, **self._options()) as process:
            finished = threading.Event()

            def relay_cancel():
                while not finished.wait(0.1):
                    if cancel.is_set():
                        try:
                            process.stdin.write(b"cancel\n")
                            process.stdin.flush()
                        except (OSError, ValueError):
                            pass
                        return

            relay = threading.Thread(target=relay_cancel, daemon=True)
            relay.start()
            try:
                sample = process.stdout.peek(80)[:80]
                encoding = "utf-16-le" if b"\0" in sample else "utf-8"
                with io.TextIOWrapper(process.stdout, encoding=encoding, errors="replace") as stdout:
                    for line in stdout:
                        log(line.lstrip("\ufeff"))
                code = process.wait()
            finally:
                finished.set()
                relay.join()
                try:
                    process.stdin.close()
                except OSError:
                    pass
            if cancel.is_set() or code == 130:
                raise Cancelled("Execução cancelada.")
            return code
