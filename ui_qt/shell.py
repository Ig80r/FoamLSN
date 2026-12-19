import sys
from datetime import datetime
from itertools import islice
from pathlib import Path
from .theme import ICONS, apply_theme
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QTextCursor, QPainter, QColor

from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QComboBox,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QMainWindow,
    QMenuBar,
    QSplitter,
    QStackedWidget,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QMenu,
    QSizePolicy,
)


ACTIONS = {
    "Caneta": "pen",
    "Enquadrar": "frame",
    "Domínio": "domain",
    "Operações": "tools",
    "Novo projeto": "file",
    "Abrir projeto": "folder",
    "Salvar": "save",
    "Adicionar": "plus",
    "Remover": "delete",
    "Editar": "edit",
    "Geometria": "cube",
    "Malha": "mesh",
    "Física": "flow",
    "Solver": "play",
    "Resultados": "chart",
}


def decorate(b, text):
    name = ACTIONS.get(text) or ACTIONS.get(text.partition(" ")[0])
    if name:
        b.icon_name = name
        b.setIcon(QIcon(str(ICONS / (name + ".svg"))))


class Grid(QWidget):
    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setPen(
            QColor(255, 255, 255, 12)
            if self.palette().window().color().lightness() < 128
            else QColor(0, 0, 0, 13)
        )
        for x in range(0, self.width(), 32):
            painter.drawLine(x, 0, x, self.height())
        for y in range(0, self.height(), 32):
            painter.drawLine(0, y, self.width(), y)
        painter.end()


class Selector(QComboBox):
    def wheelEvent(self, event):
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()


def panel(vertical=True, name="", margin=0, gap=6):
    w = QWidget()
    w.setObjectName(name)
    box = (QVBoxLayout if vertical else QHBoxLayout)(w)
    box.setContentsMargins(margin, margin, margin, margin)
    box.setSpacing(gap)
    return w


def button(text, action, name=""):
    b = QPushButton(text)
    b.setObjectName(name)
    decorate(b, text)
    b.clicked.connect(lambda: action())
    return b


def label(text, name=""):
    w = QLabel(text)
    w.setObjectName(name)
    w.setTextFormat(Qt.PlainText)
    return w


class Window(QMainWindow):
    def __init__(self, studio):
        super().__init__()
        self.s = studio
        self.setWindowTitle("FoamLSN · Qt")

        self.resize(1410, 890)
        self.theme = None
        self.dark = None
        self.pages = {}
        self.rail_buttons = {}
        self.active = None
        self.busy = False
        self.recent_paths = ()
        root = panel(gap=0)
        self.setCentralWidget(root)
        add = root.layout().addWidget
        head = panel(False, "header", 5)
        head.setFixedHeight(44)
        add(head)
        row = head.layout()
        self.logo = label("")
        row.addWidget(self.logo)
        row.addWidget(label("FoamLSN", "brand"))
        self.menu = QMenuBar()
        self.menu.setNativeMenuBar(False)
        self.menu.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        row.addWidget(self.menu)
        self.project = label("", "project")
        self.project.setAlignment(Qt.AlignCenter)
        self.project.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.project, 1)
        self.save = button("Salvar", studio.save)
        row.addSpacing(260)
        self.theme_button = button("", studio.toggle_theme, "themeToggle")
        self.theme_button.setToolTip("Alternar tema da interface")
        row.addWidget(self.theme_button)
        row.addWidget(self.save)
        self.split = QSplitter(Qt.Vertical)
        self.split.setChildrenCollapsible(False)
        add(self.split, 1)
        top = panel(False, gap=0)
        self.split.addWidget(top)
        rail = panel(True, "rail", 9)
        self.rail = rail
        top.layout().addWidget(rail)
        self.mode = Selector()
        self.mode.setMinimumWidth(128)
        self.mode.addItems(["CFD", "CFD-DEM"])
        self.mode.activated.connect(lambda i: self.switch(("cfd", "cfdem")[i]))
        rail.layout().addWidget(self.mode)
        rail.layout().addSpacing(16)
        for page, text in studio.navigation.items():
            b = button(studio.tabs.tab(page, "text"), lambda p=page: self.select(p))
            b.setCheckable(True)
            rail.layout().addWidget(b)
            self.rail_buttons[page] = b
        rail.layout().addStretch()
        self.stack = QStackedWidget()
        top.layout().addWidget(self.stack, 1)
        self.console = panel(name="console", gap=0)
        self.split.addWidget(self.console)
        self.split.setStretchFactor(0, 1)
        bar = panel(False, "console", 1)
        bar.setFixedHeight(34)
        self.console.layout().addWidget(bar)
        self.toggle = button("", self.toggle_log, "consoleButton")
        self.toggle.setIcon(QIcon(str(ICONS / "terminal.svg")))
        bar.layout().addWidget(self.toggle)
        self.last = label("Aguardando execução", "hint")
        self.last.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        bar.layout().addWidget(self.last, 1)
        self.stop = button("Parar e salvar", studio.stop_simulation)
        self.cancel = button("Cancelar", studio.cancel.set)
        for b in (self.stop, self.cancel):
            bar.layout().addWidget(b)
            b.hide()
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumBlockCount(12000)
        self.console_tabs = []
        self.console_view = QStackedWidget()
        self.console.layout().addWidget(self.console_view)
        self.console_view.addWidget(self.log)
        self.residuals = QPlainTextEdit(readOnly=True)
        self.dictionaries = QPlainTextEdit(readOnly=True)
        self.console_view.addWidget(self.residuals)
        self.console_view.addWidget(self.dictionaries)
        for i, title in enumerate(("Log", "Resíduos", "Dicionários")):
            tab = button(title, lambda i=i: self.select_console(i), "consoleTab")
            tab.setCheckable(True)
            bar.layout().insertWidget(i + 1, tab)
            self.console_tabs.append(tab)
        self.monitor = QTimer(self)
        self.monitor.timeout.connect(self.update_residuals)
        self.last_project = None
        self.last_status = ""
        self.line_start = True
        self.show_log(False)
        foot = bar
        self.status = label("", "hint")
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        foot.layout().addWidget(self.status, 1)
        self.phase = label("")
        self.phase.setMaximumWidth(200)
        foot.layout().addWidget(self.phase)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedSize(112, 8)
        self.progress.setToolTip("Processamento em andamento")
        foot.layout().addWidget(self.progress)
        self.progress.hide()
        self.state = label("", "state")
        foot.layout().addWidget(self.state)

    def empty(self):
        w = Grid()
        box = QVBoxLayout(w)
        box.setSpacing(12)
        box.addStretch()
        symbol = label("")
        symbol.setPixmap(QIcon(str(ICONS / "cube.svg")).pixmap(46, 46))
        box.addWidget(symbol, 0, Qt.AlignCenter)
        box.addWidget(label("Nenhum projeto aberto", "heading"), 0, Qt.AlignCenter)
        box.addWidget(label("Crie um caso ou abra um projeto existente.", "hint"), 0, Qt.AlignCenter)
        box.addSpacing(8)
        actions = panel(False, "emptyActions", gap=12)
        box.addWidget(actions, 0, Qt.AlignCenter)
        for child in [
            button("Novo projeto", self.s.new, "primary"),
            button("Abrir projeto", self.s.open),
        ]:
            child.setMinimumSize(152, 36)
            actions.layout().addWidget(child)
        self.recent = QPushButton("Projetos recentes")
        self.recent.setMinimumWidth(316)
        box.addWidget(self.recent, 0, Qt.AlignCenter)
        box.addStretch()
        return w

    def switch(self, mode):
        self.s._switch_mode(mode)
        self.refresh()

    def select(self, page):
        if self.s.mode == "demo":
            self.s._switch_mode(("cfd", "cfdem")[self.mode.currentIndex()])
        self.s.tabs.select(page)
        self.refresh()

    def toggle_log(self):
        self.show_log(self.console_view.isHidden())

    def show_log(self, show=True):
        self.console_view.setVisible(show)
        if show:
            self.console_view.setCurrentIndex(0)
        self.log.setVisible(show)
        self.monitor.stop()
        for i, tab in enumerate(self.console_tabs):
            tab.setVisible(show)
            tab.setChecked(i == 0)
        self.console.setMaximumHeight(16777215 if show else 34)
        self.toggle.setText(("▾" if show else "▸") + "  Console · OpenFOAM")
        self.split.setSizes([max(250, self.height() - 260), 180 if show else 34])

    def select_console(self, index):
        self.console_view.setCurrentIndex(index)
        for i, tab in enumerate(self.console_tabs):
            tab.setChecked(i == index)
        self.monitor.stop()
        if index == 1:
            self.update_residuals()
            self.monitor.start(500)
        elif index == 2:
            self.show_dictionaries()

    def update_residuals(self):
        rows = self.s.solver_history.rows
        times = list(islice(reversed(rows), 300))
        lines = [
            f"{t:g}    " + "    ".join(f"{k} = {v:.6g}" for k, v in rows[t].items())
            for t in reversed(times)
        ]
        text = (
            "Resíduos iniciais por tempo ou iteração\n" + "\n".join(lines)
            if lines
            else "Ainda não há resíduos do solver."
        )
        if text != self.residuals.toPlainText():
            self.residuals.setPlainText(text)
            self.residuals.moveCursor(QTextCursor.End)

    def show_dictionaries(self):
        case = getattr(self.s, "solution_case", None) or self.s.case
        parts = []
        if case:
            for name in (
                "system/controlDict",
                "system/fvSchemes",
                "system/fvSolution",
                "system/decomposeParDict",
                "constant/transportProperties",
                "constant/momentumTransport",
            ):
                file = case / name
                if file.is_file():
                    try:
                        with file.open(encoding="utf8", errors="replace") as stream:
                            content = stream.read(250001)
                        if len(content) > 250000:
                            content = content[:250000] + "\n… prévia limitada"
                        parts.append(f"── {file} ──\n{content}")
                    except OSError as error:
                        parts.append(str(error))
        self.dictionaries.setPlainText(
            "\n".join(parts) or "Nenhum dicionário disponível para o caso atual."
        )

    def record(self, text):
        self.append(("" if self.line_start else "\n") + text + "\n")

    def append(self, text, replace=False):
        if replace:
            if not self.line_start:
                text = "\n" + text
        if not text:
            return
        stamp = datetime.now().strftime("%H:%M:%S  ")
        raw = text
        text = (stamp if self.line_start else "") + text.replace("\n", "\n" + stamp)
        self.line_start = raw.endswith("\n")
        if self.line_start:
            text = text[: -len(stamp)]
        cursor = self.log.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(text)
        self.log.setTextCursor(cursor)
        if text.strip():
            self.last.setText(text.strip().splitlines()[-1])
            self.last.setToolTip(self.last.text())

    def refresh(self):
        s = self.s
        mode = "cfd_dem" if s.mode in ("cfdem", "demo") else "cfd"
        if self.theme != mode and self.theme:
            self.record(
                "Modo alterado para "
                + ("CFD-DEM (Cobre)." if mode == "cfd_dem" else "CFD (Esmeralda).")
            )
        if self.dark != s.dark:
            self.record("Tema " + ("escuro" if s.dark else "claro suave") + " aplicado.")
        if self.last_project != s.path:
            self.dictionaries.clear()
            self.residuals.clear()
            if self.console_view.currentIndex() == 2:
                self.select_console(0)
            self.last_project = s.path
            if s.path:
                self.record(f"Projeto aberto · {s.path.name}")
        if self.last_status != s.status.get():
            self.last_status = s.status.get()
            if self.last_status:
                self.record(self.last_status)
        if self.theme != mode or self.dark != s.dark:
            apply_theme(self, mode)
        self.mode.setCurrentIndex(int(mode == "cfd_dem"))
        self.status.setText(s.status.get())
        self.status.setToolTip(self.status.text())
        self.project.setText(s.project_title.get() if s.path else "Nenhum projeto aberto")
        self.project.setToolTip(self.project.text())
        busy = s.worker is not None
        status = (
            "Executando"
            if busy
            else "Carregando"
            if s.loading.text.get()
            else "Pronto"
            if s.path or s.mode == "demo"
            else "Aguardando projeto"
        )
        self.state.setText(f"{self.mode.currentText()} · {status}")
        if busy != self.busy:
            self.busy = busy
            self.stop.setVisible(busy and s.operation in ("simulation", "coupled", "cfdem"))
            self.cancel.setVisible(busy)
            if busy:
                self.show_log()
        self.stop.setEnabled(not s.stop.is_set())
        self.progress.setVisible(busy or bool(s.loading.text.get()))
        self.phase.setText(s.loading.text.get() or ("Em execução" if busy else ""))
        self.phase.setToolTip(self.phase.text())
        self.mode.setEnabled(not busy)
        self.save.setEnabled(bool(s.path) and not busy and s.mode != "demo")
        if not self.pages:
            from .geometry import Geometry

            first = Geometry(self)
            self.pages[str(s.geometry)] = first
            self.stack.addWidget(first)
        paths = tuple(s.settings.get("recent", [])) if not s.path else ()
        if paths != self.recent_paths:
            menu = QMenu(self.recent)
            for p in paths:
                menu.addAction(p, lambda checked=False, p=p: s._load(Path(p)))
            old = self.recent.menu()
            self.recent.setMenu(menu)
            if old:
                old.deleteLater()
            self.recent_paths = paths
        self.recent.setVisible(bool(paths))
        key = "demo" if s.mode == "demo" else s.tabs.select()
        for page, b in self.rail_buttons.items():
            b.setChecked(page == key)
            b.setEnabled(bool(s.path) or page == str(s.geometry))
        if key not in self.pages:
            from .stages import make_page

            page = make_page(self, key)
            self.pages[key] = page
            self.stack.addWidget(page)
        self.stack.setCurrentWidget(self.pages[key])
        self.pages[key].sync()
        self.active = key

    def closeEvent(self, event):
        if self.s.worker:
            self.s.cancel.set()
            self.s.status.set("Encerrando a execução. Aguarde…")
            self.quit_pending = True
            event.ignore()
        elif self.s._can_switch():
            self.timer.stop()
            if getattr(self.pages.get(str(self.s.geometry)), "width_changed", False):
                self.s._persist_settings()
            self.s.root.destroy()
            event.accept()
        else:
            self.quit_pending = False
            event.ignore()


def launch():
    from .bridge import start

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = start()
    window.show()
    return app.exec()
