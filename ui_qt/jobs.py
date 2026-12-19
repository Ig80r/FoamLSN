"""Qt worker factory, preserving Studio's queue, stop and cancel contracts."""
from PySide6.QtCore import QThread


class Job(QThread):
    def __init__(self, parent, target):
        super().__init__(parent)
        self.target = target

    def run(self):
        try:
            self.target()
        finally:
            self.target = None
