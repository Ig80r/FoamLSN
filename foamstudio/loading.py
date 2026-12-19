"""Shared footer for synchronous data loads and long-running solver jobs."""

from concurrent.futures import ThreadPoolExecutor, wait
import gc
from time import monotonic
from .frontend import widgets as tk, QT
from .frontend import ttk


# Reads are sequential. Reuse the thread during playback and repeated previews.
_reader = ThreadPoolExecutor(max_workers=1, thread_name_prefix="foam-reader")


class Loading:
    def __init__(self, footer, bar):
        self.root = footer._root()
        self.root.loading = self
        self.bar = bar
        self.text = tk.StringVar(footer)
        ttk.Label(footer, textvariable=self.text, style="Status.TLabel").pack(side="right", padx=8)
        self.job = False
        footer.bind('<Destroy>', self._destroy, add='+')
        self.hide_timer = None

    def _destroy(self, event):
        if self.hide_timer is not None:
            self.root.after_cancel(self.hide_timer)

    def set_job(self, active):
        self.job = active
        if active:
            self.bar.start(12)
        else:
            self.bar.stop()

    def show(self, label):
        if self.hide_timer is not None:
            self.root.after_cancel(self.hide_timer)
        self.text.set(label + "…")
        self.paint()
        # Bridge the deferred geometry preview and subsequent redraws.
        self.hide_timer = self.root.after(180, self.hide)

    def paint(self):
        # Timer events cannot run inside a synchronous load. Repaint without
        # dispatching input, solver callbacks or another project open.
        self.bar.step(3)
        if not QT:
            self.root.update_idletasks()

    def hide(self):
        self.hide_timer = None
        self.text.set("")
        if not self.job:
            self.bar.configure(value=0)


def read_data(widget, label, function, /, *args, **kwargs):
    """Run data-only work off Tk's thread, preserving return values and errors."""
    root = widget._root() if isinstance(widget, tk.Misc) else widget
    indicator = getattr(root, "loading", None)
    if indicator is None:
        return function(*args, **kwargs)
    # A collection in the reader could finalize old Tk widgets on that
    # thread. Defer cyclic GC only while the UI waits for this data.
    collect = gc.isenabled()
    if collect:
        gc.disable()
    try:
        future = _reader.submit(function, *args, **kwargs)
        # Keep fast operations and cache hits invisible.
        if not wait([future], timeout=0.075).done:
            indicator.show(label)
            while not wait([future], timeout=0.04).done:
                indicator.paint()
            indicator.show(label)
        return future.result()
    finally:
        if collect:
            gc.enable()


def drawing_objects(widget, rows):
    """Report actual progress for large batches drawn on the Tk thread."""
    indicator = getattr(widget._root(), "loading", None)
    if indicator is None:
        yield from rows
        return
    deadline = monotonic() + 0.075
    for done, row in enumerate(rows, 1):
        yield row
        if done % 16 == 0 and monotonic() >= deadline:
            indicator.show(f"Desenhando geometria · {done}/{len(rows)}")
            deadline = monotonic() + 0.05
