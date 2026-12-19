"""Desktop controls for the CFD–DEM settling case."""

import json
import math
from .frontend import widgets as tk
from pathlib import Path, PurePosixPath
from .frontend import filedialog, messagebox, ttk

from .loading import read_data
from .analysis_views import FieldViewer
from .cfdem import dem_samples, paraview_case, particle_positions, run_profile, run_settling
from .cfdem_case import CoupledBox
from .field_data import field_times
from .case_fields import CaseFields
from .project import Box, Project, Resolution, Gravity
from .frontend import SectionTabs


GEOMETRIES = ("Tutorial de sedimentação", "Coluna retangular (fluxo Y)", "Canal retangular (fluxo X)")
DIMENSIONS = ("3D", "2D no plano XY")
FLOWS = ("Laminar", "Turbulento k-ε (RANS)")


class CfdemPanel(ttk.Frame):
    def __init__(self, parent, studio):
        super().__init__(parent, padding=(28, 20))
        self.studio = studio
        self.case = None
        ttk.Label(self, text="CFD–DEM", style="Page.TLabel").pack(anchor="w", pady=(0, 12))
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        form = ttk.Frame(body, padding=(0, 0, 24, 0))
        form.pack(side="left", anchor="n", fill="y")
        ttk.Label(form, text="Configuração do caso", style="Section.TLabel").pack(anchor="w", pady=(0, 6))
        self.inputs = {}
        self.entries = {}
        self.busy = False
        setup_tabs = SectionTabs(form)
        setup_tabs.pack(fill="x")
        geometry, physics, execution = [ttk.Frame(setup_tabs, padding=8) for _ in range(3)]
        for pane, title in zip((geometry, physics, execution), ("Geometria", "Física", "Execução")):
            setup_tabs.add(pane, text=title)

        self._entry(geometry, "geometry", "Domínio", GEOMETRIES[0], GEOMETRIES)
        self._entry(geometry, "dimension", "Dimensão do fluido", DIMENSIONS[0], DIMENSIONS)
        self._entry(geometry, "size", "Dimensões X × Y × Z (mm)", "10 × 50 × 10")
        self._entry(geometry, "cells", "Células X × Y × Z", "4 × 20 × 4")
        self.import_box = ttk.Button(geometry, text="Usar caixa de um projeto CFD", command=self._import_box)
        self.import_box.pack(fill="x", pady=(8, 2))
        self.geometry_help = ttk.Label(geometry, wraplength=260, justify="left")
        self.geometry_help.pack(anchor="w", pady=(5, 0))

        self._entry(physics, "flow", "Modelo de escoamento transiente", FLOWS[0], FLOWS)
        self._entry(physics, "speed", "Velocidade de entrada (m/s)", "0,05")
        self._entry(physics, "diameter", "Diâmetro da partícula (µm)", "100")
        self._entry(physics, "density", "Densidade da partícula (kg/m³)", "3000")
        self._entry(physics, "gravity", "Gravidade", "Ativada", ("Ativada", "Desativada"))
        self._entry(physics, "gravity_axis", "Eixo e sentido", "-Y", ("-X", "+X", "-Y", "+Y", "-Z", "+Z"))
        self._entry(physics, "gravity_acceleration", "Intensidade g (m/s²)", "9,81")

        self._entry(execution, "exchanges", "Trocas CFD-DEM", "5")
        self._entry(execution, "timeout", "Limite de execução (s)", "60")
        self._entry(execution, "profile", "Perfil CFDEM no Ubuntu", studio.settings.get("cfdem_profile", ""))
        ttk.Label(execution, text="Em branco, detecta o perfil instalado no Ubuntu.",
                  wraplength=260).pack(anchor="w", pady=(4, 0))
        for key in ("geometry", "dimension"):
            self.entries[key].bind("<<ComboboxSelected>>", self._configuration_changed)
        self._configuration_changed()

        self.run = ttk.Button(form, text="Executar CFD-DEM", style="Accent.TButton", command=self._run)
        self.run.pack(fill="x", pady=(13, 5))
        self.probe = ttk.Button(form, text="Verificar ambiente", command=self._probe)
        self.probe.pack(fill="x", pady=3)
        self.stop = ttk.Button(form, text="Parar e salvar resultado", command=studio.stop_simulation, state="disabled")
        self.stop.pack(fill="x", pady=3)
        self.cancel = ttk.Button(form, text="Cancelar execução", command=studio.cancel.set, state="disabled")
        self.cancel.pack(fill="x", pady=3)

        self.tabs = SectionTabs(body)
        self.tabs.pack(side="left", fill="both", expand=True)
        results = ttk.Frame(self.tabs, padding=12)
        self.log_page = ttk.Frame(self.tabs)
        self.tabs.add(results, text="Resultados")
        self.tabs.add(self.log_page, text="Console")
        self.console = studio._text(self.log_page)
        actions = ttk.Frame(results)
        actions.pack(fill="x")
        self.load = ttk.Button(actions, text="Abrir resultado", command=self._open_result)
        self.load.pack(side="left")
        self.folder = ttk.Button(actions, text="Abrir pasta do caso", command=self._open_case, state="disabled")
        self.folder.pack(side="left", padx=6)
        self.paraview = ttk.Button(actions, text="Abrir no ParaView", command=self._open_paraview, state="disabled")
        self.paraview.pack(side="left")
        self.summary = tk.StringVar(master=self, value="Nenhum resultado aberto.")
        ttk.Label(results, textvariable=self.summary, justify="left", wraplength=520).pack(anchor="w", pady=10)
        self.result_tabs = SectionTabs(results)
        self.result_tabs.pack(fill="both", expand=True)
        self.field_viewer = FieldViewer(self.result_tabs)
        table = ttk.Frame(self.result_tabs)
        self.result_tabs.add(self.field_viewer, text="Campos do fluido")
        self.result_tabs.add(table, text="Velocidade da partícula")
        self.samples = ttk.Treeview(table, columns=("t", "vx", "vy", "vz"), show="headings", height=5)
        for column, label in zip(self.samples["columns"], ("Tempo (s)", "Vx (m/s)", "Vy (m/s)", "Vz (m/s)")):
            self.samples.heading(column, text=label)
            self.samples.column(column, width=110, minwidth=70, anchor="e")
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.samples.yview)
        self.samples.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.samples.pack(side="left", fill="both", expand=True)

    def _entry(self, form, key, label, default, choices=None):
        ttk.Label(form, text=label).pack(anchor="w", pady=(4, 1))
        value = self.inputs[key] = tk.StringVar(master=self, value=default)
        if choices:
            entry = ttk.Combobox(form, textvariable=value, width=30, values=choices, state="readonly")
        else:
            entry = ttk.Entry(form, textvariable=value, width=32)
        entry.pack(fill="x")
        self.entries[key] = entry

    def _configuration_changed(self, _event=None):
        tutorial = self.inputs["geometry"].get() == GEOMETRIES[0]
        planar = self.inputs["dimension"].get() == DIMENSIONS[1]
        for key, widget in self.entries.items():
            available = not self.busy and (not tutorial or key not in ("dimension", "size", "cells", "flow", "speed"))
            state = "readonly" if isinstance(widget, ttk.Combobox) else "normal"
            widget.configure(state=state if available else "disabled")
        self.import_box.configure(state="disabled" if self.busy else "normal")
        self.geometry_help.configure(text=(
            "Caso validado em 3D, fluido em repouso e 320 células." if tutorial else
            "Uma camada de fluido em Z. A espessura física confina a partícula esférica." if planar else
            "A partícula começa no centro. Use 0 m/s para iniciar com o fluido em repouso."
        ))

    def _import_box(self):
        filename = filedialog.askopenfilename(parent=self, initialdir=self.studio.workspace,
                                             title="Carregar caixa de projeto CFD",
                                             filetypes=[("Projeto FoamLSN", "*.foamstudio.json")])
        if not filename:
            return
        try:
            project = read_data(self, "Carregando projeto CFD–DEM", Project.load, Path(filename))
            if project.solids or project.profile or project.parts or project.external is not None:
                raise ValueError("Selecione um projeto CFD com domínio retangular simples, sem obstáculos.")
        except (OSError, ValueError) as error:
            messagebox.showerror("Importar caixa", str(error), parent=self)
            return
        box, mesh = project.geometry, project.mesh
        self.inputs["geometry"].set(GEOMETRIES[1] if project.boundaries.faces[2:4] == ("inlet", "outlet") else GEOMETRIES[2])
        self.inputs["dimension"].set(DIMENSIONS[1] if box.planar else DIMENSIONS[0])
        self.inputs["size"].set(" × ".join(f"{value * 1000:.12g}" for value in (box.length, box.height, box.depth)))
        self.inputs["cells"].set(f"{mesh.nx} × {mesh.ny} × {1 if box.planar else mesh.nz}")
        self._configuration_changed()

    def _case_setup(self, diameter):
        geometry = self.inputs["geometry"].get()
        if geometry == GEOMETRIES[0]:
            return None
        planar = self.inputs["dimension"].get() == DIMENSIONS[1]
        size = self.inputs["size"].get().lower().replace("×", " ").replace("x", " ").replace(",", ".").split()
        cells = self.inputs["cells"].get().lower().replace("×", " ").replace("x", " ").split()
        if len(size) != 3 or len(cells) not in ((2, 3) if planar else (3,)):
            raise ValueError("Informe X, Y e Z. Em 2D, a contagem de células em Z é sempre 1.")
        nx, ny = map(int, cells[:2])
        mesh = Resolution(nx, ny, 1 if planar else int(cells[2]))
        box = Box(*(float(value) / 1000 for value in size), planar=planar)
        setup = CoupledBox(box, mesh, 1 if geometry == GEOMETRIES[1] else 0,
                           float(self.inputs["speed"].get().replace(",", ".")), self.inputs["flow"].get() == FLOWS[1])
        setup.validate(diameter)
        return setup

    def _profile(self):
        profile = self.inputs["profile"].get().strip()
        if profile and not PurePosixPath(profile).is_absolute():
            raise ValueError("Use um caminho absoluto do Ubuntu para o perfil CFDEM.")
        self.studio.settings["cfdem_profile"] = profile
        self.studio._persist_settings()
        return profile

    def _probe(self):
        try:
            profile = self._profile()
        except ValueError as error:
            messagebox.showerror("Perfil CFDEM", str(error), parent=self)
            return

        def verify():
            studio = self.studio
            code = run_profile(studio.backend, profile, "probe", studio.workspace, 15,
                               self._emit, studio.cancel)
            if code:
                raise RuntimeError("Ambiente CFDEM indisponível. Consulte o console.")
            return "Ambiente CFD–DEM disponível."

        self.studio._start("cfdem", verify)

    def _run(self):
        try:
            diameter = float(self.inputs["diameter"].get().replace(",", ".")) * 1e-6
            density = float(self.inputs["density"].get().replace(",", "."))
            exchanges = int(self.inputs["exchanges"].get())
            timeout = int(self.inputs["timeout"].get())
            if not all(math.isfinite(value) and value > 0 for value in (diameter, density)):
                raise ValueError("Diâmetro e densidade devem ser positivos e finitos.")
            if min(exchanges, timeout) < 1:
                raise ValueError("Informe pelo menos uma troca e um segundo de limite.")
            setup = self._case_setup(diameter)
            gravity = Gravity(self.inputs["gravity"].get()=="Ativada",self.inputs["gravity_axis"].get(),
                              float(self.inputs["gravity_acceleration"].get().replace(",",".")))
            gravity.validate_dimension(bool(setup and setup.box.planar))
            profile = self._profile()
        except ValueError as error:
            messagebox.showerror("Configuração CFD–DEM", str(error), parent=self)
            return
        target = filedialog.asksaveasfilename(parent=self, title="Nome da nova pasta do caso CFD–DEM",
                                             initialdir=self.studio.workspace, initialfile="cfd-dem")
        if not target:
            return
        case = Path(target).resolve()
        if case.exists():
            messagebox.showerror("Caso CFD–DEM", "Escolha um nome de pasta ainda disponível.", parent=self)
            return

        def solve():
            studio = self.studio
            run_settling(studio.backend, profile, case, exchanges, timeout, self._emit, studio.cancel,
                         diameter=diameter, density=density, setup=setup, stop=studio.stop, gravity=gravity)
            return case

        self.studio._start("cfdem", solve)

    def _emit(self, line):
        self.studio.events.put(("log", line))

    def set_busy(self, busy, *, cancelable=False):
        self.busy = busy
        self._configuration_changed()
        for control in (self.run, self.probe, self.load):
            control.configure(state="disabled" if busy else "normal")
        self.cancel.configure(state="normal" if cancelable else "disabled")
        self.stop.configure(state="normal" if cancelable and not self.studio.stop.is_set() else "disabled")

    def _open_result(self):
        filename = filedialog.askopenfilename(parent=self, initialdir=self.studio.workspace,
                                             title="Abrir resultado CFD–DEM",
                                             filetypes=[("Resultado CFD–DEM", "cfdem-result.json")])
        if filename:
            try:
                self.show_result(Path(filename).parent)
            except (OSError, ValueError, TypeError, KeyError) as error:
                messagebox.showerror("Resultado CFD–DEM", str(error), parent=self)

    def _open_case(self):
        if self.case:
            self.studio._open_case_folder(self.case)

    def _open_paraview(self):
        try:
            viewer = self.field_viewer
            marker, particles = paraview_case(self.case, viewer.frames, viewer.markers,
                                              dem_samples(self.case / "DEM/post/velocity.txt"))
            self.studio._launch_paraview(marker, additional_data=particles)
        except (OSError, ValueError) as error:
            messagebox.showerror("ParaView", str(error), parent=self)

    def show_result(self, case):
        info = json.loads((case / "cfdem-result.json").read_text(encoding="utf-8"))
        rows = dem_samples(case / "DEM/post/velocity.txt")
        end = float(info["end_time_s"])
        if info.get("stopped"):
            rows = [row for row in rows if row[0] <= end + 1e-8]
        if len(rows) != info["dem_samples"] or not rows or not math.isclose(rows[-1][0], end, abs_tol=1e-8):
            raise ValueError("As amostras DEM não correspondem ao instante final do resultado.")
        cfd = case / "CFD"
        positions = read_data(self, "Carregando partículas", lambda path: particle_positions(path, CaseFields(path).times), cfd)
        self.case = case
        self.folder.configure(state="normal")
        self.paraview.configure(state="normal")
        self.summary.set(f"{case.name} · {info['exchanges']} trocas · t = {end:g} s\n"
                         f"Velocidade vertical final: {rows[-1][2]:.6g} m/s")
        self.samples.delete(*self.samples.get_children())
        for row in rows:
            self.samples.insert("", "end", values=tuple(f"{value:.7g}" for value in row))
        planar = bool(info.get("planar"))
        self.field_viewer.set_case(cfd, info["cfd_output"], native_volume=not planar, native_planar=planar,
                                   markers=positions, marker_radius=info.get("diameter_m", 0.0) / 2)
        self.field_viewer.load()
        self.result_tabs.select(self.field_viewer)
        self.tabs.select(0)
