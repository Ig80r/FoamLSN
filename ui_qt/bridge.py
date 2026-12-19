"""Bind a Qt window to the existing project controller in this process."""
import argparse
import os
from pathlib import Path
from .model import ApplicationModel, filedialog, messagebox, simpledialog, colorchooser
from PySide6.QtCore import QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QFileDialog, QMessageBox, QInputDialog, QMenu, QApplication
from . import select_frontend

select_frontend()
from foamstudio.ui import Studio
from foamstudio.backend import OpenFoam, FOAM_VERSIONS
from foamstudio.__main__ import installation
from .shell import Window


def populate(menu, source, window):
    for child in getattr(menu, "theme_menus", ()):
        child.deleteLater()
    menu.theme_menus = []
    menu.clear()
    end = source.index("end")
    for i in range(0 if end is None else end + 1):
        if source.type(i) == "separator":
            menu.addSeparator()
            continue
        name = source.entrycget(i, "label")
        if source is window.s.menus["Exibir"] and name == "Alternar tema claro/escuro":
            s = window.s
            for title, choices, current, callback in (
                (
                    "Tema da interface",
                    (("Claro suave", "light"), ("Escuro", "dark")),
                    "dark" if s.dark else "light",
                    s.choose_theme,
                ),
                (
                    "Fundo da visualização",
                    (
                        ("Seguir tema da interface", "auto"),
                        ("Claro suave", "light"),
                        ("Escuro", "dark"),
                    ),
                    s.view_preference,
                    s.choose_background,
                ),
            ):
                submenu = QMenu(title, menu)
                menu.addMenu(submenu)
                menu.theme_menus.append(submenu)
                for text, value in choices:
                    choice = submenu.addAction(text)
                    choice.setCheckable(True)
                    choice.setChecked(current == value)
                    choice.triggered.connect(lambda checked=False, fn=callback, v=value: fn(v))
            continue
        action = menu.addAction(name)
        action.setEnabled(source.entrycget(i, "state") != "disabled")
        action.triggered.connect(lambda checked=False, i=i: source.invoke(i))


def menus(win):
    from PySide6.QtGui import QShortcut

    s = win.s
    home = win.menu.addMenu("Início")
    home.addAction("CFD", lambda: win.switch("cfd"))
    home.addAction("CFD–DEM", lambda: win.switch("cfdem"))
    home.addAction("Ensaios CFD–DEM", lambda: win.switch("demo"))
    for name, source in s.menus.items():
        menu = win.menu.addMenu(name)
        menu.aboutToShow.connect(lambda m=menu, t=source: populate(m, t, win))
        for i in range(source.index("end") + 1):
            if source.type(i) != "command":
                continue
            key = source.entrycget(i, "accelerator")
            if key:
                shortcut = QShortcut(key, win)
                if key == "Ctrl+Z":
                    shortcut.activated.connect(s.undo_geometry)
                else:
                    shortcut.activated.connect(lambda s=source, i=i: s.invoke(i))
    s.menus["Exibir"].entryconfigure(0, command=win.toggle_log)
    s.menus["Arquivo"].entryconfigure("Sair", command=win.close)

    def popup(source, *args, **kwargs):
        menu = QMenu(win)
        populate(menu, source, win)
        menu.exec(QCursor.pos())
        menu.deleteLater()

    s.root.popup = popup


def dialogs(win):
    # Only the parallel entry point installs these adapters.
    def choose(save=False, **kw):
        path = Path(kw.get("initialdir") or ".") / kw.get("initialfile", "")
        filters = ";;".join(f"{name} ({pattern})" for name, pattern in kw.get("filetypes", []))
        dialog = QFileDialog.getSaveFileName if save else QFileDialog.getOpenFileName
        result = dialog(
            QApplication.activeModalWidget() or win, kw.get("title", ""), str(path), filters
        )[0]
        if result and save and not Path(result).suffix:
            result += kw.get("defaultextension", "")
        return result

    from PySide6.QtWidgets import QColorDialog
    from PySide6.QtGui import QColor

    def color(value, **kw):
        selected = QColorDialog.getColor(QColor(value), QApplication.activeModalWidget() or win)
        return (selected.getRgb()[:3], selected.name()) if selected.isValid() else (None, None)

    colorchooser.askcolor = color
    filedialog.asksaveasfilename = lambda **kw: choose(True, **kw)
    filedialog.askopenfilename = choose
    filedialog.askdirectory = lambda **kw: QFileDialog.getExistingDirectory(
        QApplication.activeModalWidget() or win, kw.get("title", ""), str(kw.get("initialdir", ""))
    )
    for name, method in (
        ("showerror", QMessageBox.critical),
        ("showwarning", QMessageBox.warning),
        ("showinfo", QMessageBox.information),
    ):
        setattr(
            messagebox,
            name,
            lambda title, message, m=method, **kw: m(
                QApplication.activeModalWidget() or win, title, str(message)
            ),
        )

    def ask(title, prompt, number=False, initialvalue=None, **kw):
        if number:
            value, ok = QInputDialog.getDouble(
                win, title, prompt, float(initialvalue or 0), -1e12, 1e12, 9
            )
        else:
            value, ok = QInputDialog.getText(win, title, prompt, text=str(initialvalue or ""))
        return value if ok else None

    simpledialog.askstring = ask
    simpledialog.askfloat = lambda *args, **kw: ask(*args, number=True, **kw)
    messagebox.askyesno = (
        lambda title, message, **kw: QMessageBox.question(win, title, message) == QMessageBox.Yes
    )


class Controller(Studio):
    window = None

    @property
    def view_preference(self):
        value = self.settings.get("qt_view_background", "auto")
        return value if value in ("dark", "light") else "auto"

    @property
    def view_dark(self):
        return self.dark if self.view_preference == "auto" else self.view_preference == "dark"

    def choose_theme(self, value):
        if (value == "dark") != self.dark:
            self.toggle_theme()
            self.window.refresh()

    def choose_background(self, value):
        if value != self.view_preference:
            self.settings["qt_view_background"] = value
            self._persist_settings()
            self.apply_view_theme()

    def _make_worker(self, execute):
        from .jobs import Job

        job = Job(self.window, execute)
        job.finished.connect(job.deleteLater)
        return job

    def _put(self, widget, text, replace=False):
        super()._put(widget, text, replace)
        if self.window and widget in (self.console, self.cfdem_panel.console):
            self.window.append(text, replace)

    def show_console(self):
        if self.window:
            self.window.show_log()
        else:
            super().show_console()


def create(backend, workspace=None, profile=""):
    root = ApplicationModel()
    s = Controller(root, backend, workspace, cfdem_profile=profile)
    s._switch_mode("cfd")
    win = Window(s)
    s.window = win
    from .dialogs import Dialogs

    win.dialogs = Dialogs(win)
    menus(win)
    dialogs(win)
    original_paint = s.loading.paint

    def paint():
        original_paint()
        win.phase.setText(s.loading.text.get())
        win.progress.show()
        win.phase.repaint()
        win.progress.repaint()

    s.loading.paint = paint
    win.timer = QTimer(win)

    def pump():
        if getattr(win, "pumping", False):
            return
        win.pumping = True
        try:
            if getattr(win, "quit_pending", False) and not s.worker:
                win.close()
                return
            win.refresh()
            win.dialogs.sync()
        finally:
            win.pumping = False

    win.timer.timeout.connect(pump)
    win.refresh()
    win.timer.start(32)
    return win


def start():
    config = installation()
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--workspace", type=Path, default=os.getenv("FOAMLSN_WORKSPACE") or config.get("workspace")
    )
    parser.add_argument("--distro", default=config.get("distro", ""))
    parser.add_argument("--bashrc", default=config.get("bashrc", "auto"))
    parser.add_argument("--foam-version", choices=FOAM_VERSIONS, default=config.get("version", "2606"))
    parser.add_argument("--gpu-bashrc", default=os.getenv("FOAMSTUDIO_GPU_BASHRC", ""))
    parser.add_argument("--wsl-executable", default=config.get("wsl_executable", "wsl.exe"))
    args = parser.parse_args()
    return create(
        OpenFoam(args.distro, args.bashrc, args.foam_version, args.gpu_bashrc, args.wsl_executable),
        args.workspace,
        config.get("cfdem_profile", ""),
    )
