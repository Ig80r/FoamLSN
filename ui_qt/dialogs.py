"""Project secondary forms in Qt while retaining the original dialog callbacks."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout
from .forms import Controls, scroll


class Dialogs:
    def __init__(self, window):
        self.window = window
        self.opened = window.s.root.dialogs

    def sync(self):
        for t, pair in list(self.opened.items()):
            if not t.winfo_exists():
                if pair:
                    pair[0].accept()
                    pair[0].deleteLater()
                del self.opened[t]
                continue
            if pair is None:
                if not t.winfo_ismapped():
                    continue
                parent = self.window
                if t.master:
                    owner = self.opened.get(t.master.winfo_toplevel())
                    if owner:
                        parent = owner[0]
                dialog = QDialog(parent)
                dialog.setWindowTitle(t.title())
                dialog.setWindowModality(Qt.WindowModal)
                if t.bind("<Control-z>"):
                    from PySide6.QtGui import QShortcut

                    QShortcut("Ctrl+Z", dialog, activated=lambda t=t: t.event_generate("<Control-z>"))
                c = Controls(self.window)
                box = QVBoxLayout(dialog)
                box.addWidget(scroll(c.node(t)))
                dialog.rejected.connect(lambda t=t: t.destroy() if t.winfo_exists() else None)
                self.opened[t] = pair = dialog, c
                c.sync(t)
                area = dialog.screen().availableGeometry()
                dialog.resize(
                    min(area.width() - 60, max(460, t.winfo_width() + 95)),
                    min(area.height() - 70, max(365, t.winfo_height() + 125)),
                )
                dialog.show()
            pair[1].sync(t)
