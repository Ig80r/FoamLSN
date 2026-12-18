"""Exercise the shared indicator with the real Tk timer and footer."""
import gc
import threading
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

from foamstudio.loading import Loading, read_data, drawing_objects


class LoadingTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.bar = ttk.Progressbar(self.root, mode="indeterminate")
        self.indicator = Loading(self.root, self.bar)

    def settle(self):
        done = tk.BooleanVar(self.root)
        self.root.after(240, done.set, True)
        self.root.wait_variable(done)
        self.assertEqual(self.indicator.text.get(), "")

    def test_loading_repaints_on_main_thread_and_clears(self):
        main = threading.get_ident()
        def reader():
            time.sleep(.21)
            return threading.get_ident()
        steps = []
        with patch.object(self.bar, "step", side_effect=lambda n: steps.append(threading.get_ident())):
            self.assertNotEqual(main, read_data(self.bar, "Malha", reader))
        self.assertGreaterEqual(len(steps), 3)
        self.assertEqual(set(steps), {main})
        self.assertEqual(self.indicator.text.get(), "Malha…")
        self.settle()

    def test_error_does_not_interrupt_job(self):
        def fail():
            time.sleep(.12)
            raise ValueError("arquivo")
        enabled = gc.isenabled()
        self.indicator.set_job(True)
        try:
            with self.assertRaisesRegex(ValueError, "arquivo"):
                read_data(self.root, "Projeto", fail)
            self.assertEqual(enabled, gc.isenabled())
            self.settle()
            self.assertGreater(self.bar["value"], 0)
        finally:
            self.indicator.set_job(False)

    def test_batch_updates_preserve_rows(self):
        with patch("foamstudio.loading.monotonic", side_effect=[0, .1, .11]):
            self.assertEqual(list(drawing_objects(self.bar, range(17))), list(range(17)))
        self.assertIn("16/17", self.indicator.text.get())
