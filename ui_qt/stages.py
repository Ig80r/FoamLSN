from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSplitter
from .forms import Controls
from .shell import panel, label, button


class Stage(QSplitter):
    def __init__(self, win, key):
        super().__init__(Qt.Horizontal)
        self.setChildrenCollapsible(False)
        s = win.s
        self.s = s
        self.controls = c = Controls(win, [s.generate_button, s.simulate_button, s.export_button])
        self.roots = []

        def attach(parent, t, stretch=0):
            self.roots.append(t)
            parent.layout().addWidget(c.node(t), stretch)

        def inspector(title):
            side = panel(margin=10)
            side.layout().addWidget(label(title, "heading"))
            self.addWidget(side)
            return side

        def footer(parent, t):
            attach(parent, t)

        main = panel(margin=9)
        if key == str(s.quality):
            side = inspector("Malha")
            attach(side, s.mesh_form, 1)
            footer(side, s.generate_button)
            attach(main, s.mesh_viewport.master, 1)
        elif key == str(s.physics):
            attach(main, s.physics_tabs, 1)
            main.layout().addWidget(
                button("Avançar para Solver", lambda: win.select(str(s.simulation)), "primary"),
                0,
                Qt.AlignRight,
            )
        elif key == str(s.simulation):
            side = inspector("Solver")
            attach(side, s.solver_form, 1)
            footer(side, s.simulate_button)
            attach(side, s.stop_button.master)
            attach(main, s.model_help.master)
            attach(main, s.residual_plot.master, 1)
        elif key == str(s.results):
            side = inspector("Resultados")
            attach(side, s.export_button.master, 1)
            footer(side, s.export_button)
            attach(main, s.field_viewer, 1)
        else:
            attach(main, s.cfdem_panel, 1)
        self.addWidget(main)
        if self.count() == 2:
            self.setStretchFactor(1, 1)
            self.setSizes([345, 930])

    def sync(self):
        for t in self.roots:
            self.controls.sync(t)


def make_page(win, key):
    return Stage(win, key)
