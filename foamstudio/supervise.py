"""Supervise a Linux process group from a Windows or Linux client."""

import os
import re
import selectors
import signal
import subprocess
import sys
import tempfile
from pathlib import Path


def supervise(command, *, cwd):
    with selectors.DefaultSelector() as selector:
        selector.register(sys.stdin, selectors.EVENT_READ)
        # OpenFOAM can inspect either the physical cwd or the logical PWD at startup.
        process = subprocess.Popen(
            command, cwd=cwd, env={**os.environ, "PWD": cwd},
            stdin=subprocess.DEVNULL, start_new_session=True,
        )
        try:
            while (code := process.poll()) is None:
                if selector.select(timeout=0.2):
                    return 130
            return code if code >= 0 else 128 - code
        finally:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                except ProcessLookupError:
                    process.wait()


def main(arguments):
    if arguments[0] == "--command":
        _, cwd, *command = arguments
        return supervise(command, cwd=cwd)
    utility, case_option, case_path, *options = arguments

    def execute(path, cwd):
        if utility == "mpirun":
            flag, ranks, solver, *solver_options = options
            return supervise([utility, flag, ranks, solver, case_option, path, *solver_options], cwd=cwd)
        return supervise([utility, case_option, path, *options], cwd=cwd)

    if re.fullmatch(r"/[A-Za-z0-9_./-]+", case_path):
        return execute(case_path, case_path)

    # OpenFOAM validates and expands -case paths. A private alias lets it
    # read and write the original case without changing the project path.
    with tempfile.TemporaryDirectory(prefix="foamstudio-", dir="/tmp") as directory:
        alias = Path(directory) / "case"
        alias.symlink_to(case_path, target_is_directory=True)
        # Enter the alias's parent so getcwd() cannot resolve back to the original case.
        return execute(str(alias), directory)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except OSError as error:
        print(error, file=sys.stderr, flush=True)
        sys.exit(127)
