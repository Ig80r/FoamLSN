from PySide6.QtWidgets import QSplitter, QStackedWidget
from PySide6.QtCore import Qt
from .forms import Controls, scroll
from .shell import panel, label, button


class Geometry(QSplitter):
    def __init__(self, win):
        super().__init__(Qt.Horizontal)
        self.setChildrenCollapsible(False)
        self.s = s = win.s
        self.controls = c = Controls(win)
        side = panel(name="inspector", margin=8, gap=8)
        side.layout().setContentsMargins(12, 10, 3, 8)
        self.setHandleWidth(1)
        side.setMinimumWidth(285)
        self.addWidget(side)
        side.layout().addWidget(label("Geometria", "heading"))
        self.form = c.node(s.geometry_form.body)
        side.layout().addWidget(scroll(self.form), 1)
        self.next = button("Avançar para Malha", lambda: win.select(str(s.quality)), "primary")
        footer = panel(name="actionBar")
        footer.layout().setContentsMargins(0, 7, 8, 0)
        footer.layout().addWidget(self.next)
        side.layout().addWidget(footer)
        self.stack = QStackedWidget()
        self.addWidget(self.stack)
        self.stack.addWidget(win.empty())
        self.setStretchFactor(1, 1)
        width = s.settings.get("qt_geometry_width", s.settings.get("geometry_panel_width", 350))
        self.setSizes([width if isinstance(width, int) and 280 <= width <= 4096 else 350, 910])
        self.splitterMoved.connect(self.remember_width)
        visual = panel(margin=9)
        self.stack.addWidget(visual)
        graphics = s.viewport.master
        bar = graphics.pack_slaves()[0]
        toolbar = bar.pack_slaves()
        display = next(t for t in toolbar if t.winfo_class() == "TCombobox")
        remaining = [t for t in toolbar if t is not display]
        fit, export, boundary = remaining
        self.tools = [
            s.assembly_button,
            *s.cad_tools,
            display,
            *s.geometry_views,
            fit,
            export,
            boundary,
        ]
        for name, items in (
            ("Modelagem", [s.assembly_button, *s.cad_tools]),
            ("Visualização", [display, *s.geometry_views, fit]),
            ("Ações", [export, boundary]),
        ):
            row = panel(False)
            title = label(name, "hint")
            title.setFixedWidth(90)
            row.layout().addWidget(title)
            for item in items:
                control = c.node(item)
                if item in s.geometry_views:
                    control.setFixedWidth(43)
                row.layout().addWidget(control)
            row.layout().addStretch()
            visual.layout().addWidget(row)
        for t in (s.draw_controls, s.viewport, s.import_geometry_view, s.solid_help):
            visual.layout().addWidget(c.node(t), int(t in (s.viewport, s.import_geometry_view)))

    def remember_width(self, position, index):
        self.s.settings["qt_geometry_width"] = self.sizes()[0]
        self.width_changed = True

    def sync(self):
        s, c = self.s, self.controls
        active = bool(s.path)
        c.sync(s.geometry_form.body)
        self.form.setEnabled(active)
        self.next.setEnabled(active and not s.worker)
        self.stack.setCurrentIndex(int(active))

        if not active:
            return
        for t in self.tools:
            c.sync(t)
        for t in (s.draw_controls, s.viewport, s.import_geometry_view, s.solid_help):
            shown = bool(t.winfo_manager())
            c.node(t).setVisible(shown)
            if shown:
                c.sync(t)
