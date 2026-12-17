"""Request an OpenFOAM checkpoint without interrupting its process group."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import tempfile
import threading
import time


def set_control(path, **values):
    """Replace the dictionary atomically so MPI ranks never read half a file."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    for name, value in values.items():
        pattern = rf"(?m)^([ \t]*{re.escape(name)}[ \t]+)[^;\n]+;"
        text, count = re.subn(pattern, lambda match: match[1] + str(value) + ";", text)
        if not count:
            text += f"\n{name} {value};\n"
    previous = path.stat().st_mtime
    descriptor, temporary = tempfile.mkstemp(prefix=".foamlsn-control-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        # OpenFOAM timeStampMaster ignores changes within its default 10 s skew.
        # Also cross FAT's two-second timestamp granularity.
        stamp = max(time.time(), previous + 12)
        os.utime(temporary, (stamp, stamp))
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


@contextmanager
def solver_stop(case, stop, emit):
    """Watch only the solver; reconstruction remains cancellable separately."""
    if stop is None:
        yield
        return
    control = case / "system/controlDict"
    set_control(control, runTimeModifiable="true")
    finished = threading.Event()
    errors = []

    def watch():
        while not finished.wait(.05):
            if stop.is_set():
                try:
                    set_control(control, stopAt="writeNow")
                    emit("\nParada solicitada: aguardando concluir e gravar o passo atual.\n")
                except OSError as error:
                    errors.append(error)
                return

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    try:
        yield
    finally:
        finished.set()
        thread.join()
    if errors:
        raise OSError(f"Não foi possível solicitar a parada: {errors[0]}")


def stopping(stop):
    return stop is not None and stop.is_set()
