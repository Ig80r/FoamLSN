"""Physics workspace for previewing and moving DEM insertion sources."""

import math
from .frontend import widgets as tk
from dataclasses import replace
from itertools import product
from .frontend import messagebox, ttk

from .loading import read_data
from .particle_insertion import insertion_plan
from .project import DemSettings
from .viewport import Viewport
from .volume_view import VolumeMesh, draw_particle
from .frontend import ScrollForm


PATTERNS = {"mesh": "Malha / posições importadas", "line": "Linha", "cloud": "Nuvem"}
MODES = {"initial": "Todas no início", "per_second": "Partículas por segundo",
         "per_steps": "Lote a cada N passos DEM", "script": "Plano Python / manual"}


class InsertionView(Viewport):
    def __init__(self, parent, editor):
        super().__init__(parent, show_grid=False)
        self.editor = editor
        self.events = ()
        self.edges = ()
        self.hits = []
        self.particle_drag = None
        self.bind("<ButtonPress-1>", self._start)
        self.bind("<B1-Motion>", self._move)
        self.bind("<ButtonRelease-1>", self._end)

    def _draw_overlay(self):
        self.hits = []
        if not self.project_point:
            return
        if self.edges and getattr(self, "_active_gpu", None):
            if not self._cached_world:
                self.world_paths[("#6c958a", 1)] = self.edges
        elif self.edges and self.project.geometry.planar and hasattr(self, "create_planar_edges"):
            self.create_planar_edges(self.edges, self.planar_origin, self.projection[0], "#6c958a")
        else:
            for a, b in self.edges:
                self.create_line(*self.project_point(a), *self.project_point(b), fill="#6c958a")
        radius = max(4., self.editor.diameter / 2 * self.projection[0])
        for index, (_, point, _) in enumerate(self.events):
            x, y = self.project_point(point)
            draw_particle(self, x, y, radius)
            self.hits.append((x, y, index))
        origin = self.editor.origin
        if origin:
            extent = getattr(self.editor, "source_extent", (0,0,0))
            pattern = getattr(self.editor, "source_pattern", "mesh")
            if pattern == "cloud":
                bounds = tuple((p-e/2, p+e/2) if axis < 2 or not self.project.geometry.planar else (p,p)
                               for axis,(p,e) in enumerate(zip(origin,extent)))
                for corner in product(*bounds):
                    for axis in range(3):
                        if corner[axis] == bounds[axis][0] and bounds[axis][0] != bounds[axis][1]:
                            end = tuple(bounds[i][1] if i == axis else v for i,v in enumerate(corner))
                            self.create_line(*self.project_point(corner), *self.project_point(end),
                                             fill="#5cd9eb", dash=(4,3))
            elif pattern == "line":
                axis = self.editor.source_axis
                a = tuple(p-extent[i]/2 if i == axis else p for i,p in enumerate(origin))
                b = tuple(p+extent[i]/2 if i == axis else p for i,p in enumerate(origin))
                self.create_line(*self.project_point(a), *self.project_point(b), fill="#5cd9eb", dash=(4,3))
            x, y = self.project_point(origin)
            self.create_line(x - 9, y, x + 9, y, fill="#5cd9eb", width=2)
            self.create_line(x, y - 9, x, y + 9, fill="#5cd9eb", width=2)
            self.hits.append((x, y, None))
        self.tag_raise("hud")

    def _start(self, event):
        self.focus_set()
        self._remember(event)
        hit = min(self.hits, key=lambda p: math.hypot(event.x-p[0], event.y-p[1]), default=None)
        if hit and math.hypot(event.x-hit[0], event.y-hit[1]) <= 14 and not self.editor.studio.worker:
            plane = self.editor.plane.get()
            axes = {"XY": (0, 1), "XZ": (0, 2), "YZ": (1, 2)}[plane]
            point = self.editor.origin if hit[2] is None else self.events[hit[2]][1]
            projected = self.project_point(point)
            vectors = []
            for axis in axes:
                target = tuple(v + (1 if i == axis else 0) for i, v in enumerate(point))
                end = self.project_point(target)
                vectors.append((end[0]-projected[0], end[1]-projected[1]))
            a, b = vectors
            determinant = a[0]*b[1]-a[1]*b[0]
            if abs(determinant) < 1e-8:
                self.editor.status.set("Escolha uma vista em que o plano de arraste fique visível.")
                return
            if not self.events:
                super()._begin(event)
                return
            try:
                snapshot = self.editor.snapshot()
            except ValueError as error:
                self.editor.status.set(str(error))
                return
            self.particle_drag = (event.x, event.y, axes, a, b, determinant, hit[2], snapshot)
        else:
            super()._begin(event)

    def _move(self, event):
        if self.particle_drag is None:
            super()._orbit(event)
            return
        x, y, axes, a, b, det, index, snapshot = self.particle_drag
        dx, dy = event.x-x, event.y-y
        u, v = (dx*b[1]-dy*b[0])/det, (a[0]*dy-a[1]*dx)/det
        delta = tuple(u if i == axes[0] else v if i == axes[1] else 0 for i in range(3))
        self.editor.translate(delta, index, snapshot)

    def _end(self, event):
        self.particle_drag = None
        super()._release(event)


class ParticleEditor(ttk.Frame):
    def __init__(self, parent, studio):
        super().__init__(parent)
        self.studio = studio
        self.project = self.key = self.mesh_key = self.mesh = None
        self.manual = self.script_events = ()
        self.events = ()
        self.origin = ()
        self.diameter = .0001
        self.updating = False
        self.job = None
        self.values, self.field_rows, self.field_widgets = {}, {}, {}
        self.vector_values = {}
        self.vector_sync = False
        self.body = ttk.Frame(self)
        self.body.pack(fill="both", expand=True)
        self.sidebar = sidebar = ttk.Frame(self.body, padding=(0,0,14,0))
        footer = ttk.Frame(sidebar, padding=(0,8,0,0))
        footer.pack(side="bottom", fill="x")
        self.apply_button = ttk.Button(footer, text="Aplicar inserção", command=self.apply, style="Accent.TButton")
        self.apply_button.pack(fill="x", pady=(0,6))
        scripts = ttk.Frame(footer)
        scripts.pack(fill="x")
        scripts.columnconfigure((0,1), weight=1, uniform="scripts")
        ttk.Button(scripts, text="Importar Python…", command=self.import_script).grid(row=0,column=0,sticky="ew",padx=(0,3))
        ttk.Button(scripts, text="Exemplo Python…", command=studio._save_insertion_template).grid(row=0,column=1,sticky="ew",padx=(3,0))
        self.scroll_form = ScrollForm(sidebar, width=302)
        self.scroll_form.pack(fill="both", expand=True)
        controls = self.scroll_form.body

        def section(title):
            group = ttk.Frame(controls)
            group.pack(fill="x", pady=(0,14))
            ttk.Label(group, text=title, style="Section.TLabel").pack(anchor="w", pady=(0,8))
            return group

        def field(parent, key, label, default):
            row = self.field_rows[key] = ttk.Frame(parent)
            row.pack(fill="x", pady=(0,8))
            ttk.Label(row, text=label).pack(anchor="w", pady=(0,3))
            variable = self.values[key] = tk.StringVar(master=self, value=default)
            widget = self.field_widgets[key] = ttk.Entry(row, textvariable=variable, width=10)
            widget.pack(fill="x")
            variable.trace_add("write", self.schedule)
            return row

        def vector(parent, key, label, default):
            row = self.field_rows[key] = ttk.Frame(parent)
            row.pack(fill="x", pady=(0,8))
            ttk.Label(row, text=label).pack(anchor="w", pady=(0,3))
            values = self.vector_values[key] = []
            columns = ttk.Frame(row)
            columns.pack(fill="x")
            for axis,value in zip("XYZ",default.split()):
                index = "XYZ".index(axis)
                columns.columnconfigure(index,weight=1,uniform="coordinate")
                cell = ttk.Frame(columns)
                cell.grid(row=0,column=index,sticky="ew",padx=(0,5 if index<2 else 0))
                ttk.Label(cell,text=axis,style="Muted.TLabel").pack(anchor="w")
                variable = tk.StringVar(master=self,value=value)
                values.append(variable)
                ttk.Entry(cell,textvariable=variable,width=5).pack(fill="x")
                variable.trace_add("write", lambda *_, name=key: self._vector_changed(name))
            aggregate = self.values[key] = tk.StringVar(master=self,value=default)
            aggregate.trace_add("write",lambda *_, name=key: self._vector_changed(name, aggregate=True))
            aggregate.trace_add("write",self.schedule)

        general = section("01  Partículas")
        field(general,"count","Quantidade total","1")
        field(general,"diameter","Diâmetro (µm)","100")
        self.count_hint = ttk.Label(general, style="Muted.TLabel", wraplength=280, justify="left")
        self.count_hint.pack(fill="x")

        distribution = section("02  Onde inserir")
        self.pattern = tk.StringVar(value=PATTERNS["mesh"])
        self.mode = tk.StringVar(value=MODES["initial"])
        self.pattern_selector = ttk.Combobox(distribution,textvariable=self.pattern, values=tuple(PATTERNS.values()),state="readonly",width=20)
        self.pattern_selector.pack(fill="x",pady=(0,6))
        self.pattern_hint = ttk.Label(distribution, style="Muted.TLabel", wraplength=280,justify="left")
        self.pattern_hint.pack(fill="x",pady=(0,8))
        vector(distribution,"origin","Centro da região (m)","0.5 0.1 0.01")
        vector(distribution,"extent","Dimensões da região (m)",".01 .01 .01")
        self.axis = tk.StringVar(value="X")
        axis_row = self.field_rows["axis"] = ttk.Frame(distribution)
        axis_row.pack(fill="x",pady=(0,8))
        ttk.Label(axis_row,text="Direção da linha").pack(anchor="w",pady=(0,3))
        ttk.Combobox(axis_row,textvariable=self.axis,values=("X","Y","Z"),state="readonly",width=6).pack(fill="x")
        field(distribution,"seed","Semente da nuvem","104729")

        timing = section("03  Quando inserir")
        self.mode_selector = ttk.Combobox(timing,textvariable=self.mode,values=tuple(MODES.values()),state="readonly",width=20)
        self.mode_selector.pack(fill="x",pady=(0,6))
        self.timing_hint = ttk.Label(timing,style="Muted.TLabel",wraplength=280,justify="left")
        self.timing_hint.pack(fill="x",pady=(0,8))
        field(timing,"rate","Taxa (partículas por segundo)","10")
        field(timing,"batch","Partículas em cada lote","1")
        field(timing,"every","Intervalo entre lotes (passos DEM)","100")
        field(timing,"start","Primeiro passo DEM","0")
        initial = section("04  Movimento inicial")
        vector(initial,"velocity","Velocidade de inserção (m/s)","0 0 0")
        self.velocity_group = initial
        self.pattern.trace_add("write",self.schedule)
        self.mode.trace_add("write",self.schedule)
        self.axis.trace_add("write", self.schedule)

        self.display = display = ttk.Frame(self.body)
        title = ttk.Frame(display)
        title.pack(fill="x",pady=(0,6))
        ttk.Label(title,text="Prévia da inserção",style="Section.TLabel").pack(side="left")
        self.status = tk.StringVar(value="Abra um projeto para visualizar a inserção.")
        self.status_label = ttk.Label(display,textvariable=self.status,wraplength=650,justify="left",style="Muted.TLabel")
        self.status_label.pack(fill="x",pady=(0,8))
        self.tools = tools = ttk.Frame(display)
        tools.pack(fill="x",pady=(0,5))
        tools.columnconfigure(0,weight=1)
        move_tools = ttk.Frame(tools)
        move_tools.grid(row=0,column=0,sticky="w",pady=(0,4))
        self.plane = tk.StringVar(value="XY")
        self.move_mode = tk.StringVar(value="Região inteira")
        ttk.Label(move_tools, text="Mover").pack(side="left")
        ttk.Combobox(move_tools,textvariable=self.move_mode,values=("Região inteira","Uma partícula"),state="readonly",width=14).pack(side="left",padx=4)
        ttk.Label(move_tools,text="no plano").pack(side="left",padx=(4,3))
        ttk.Combobox(move_tools,textvariable=self.plane,values=("XY","XZ","YZ"),state="readonly",width=4).pack(side="left")
        views = ttk.Frame(tools)
        views.grid(row=1,column=0,sticky="w",pady=(0,4))
        ttk.Label(views,text="Vista").pack(side="left",padx=(0,5))
        self.view = InsertionView(display, self)
        for name in ("XY", "XZ", "YZ", "Iso"):
            ttk.Button(views,text=name,width=3,command=lambda v=name:self.view.orient(v)).pack(side="left",padx=(0,3))
        ttk.Button(title, text="Ver domínio", command=self.view.fit).pack(side="right")
        ttk.Button(title, text="Ver partículas", command=self.focus_particles).pack(side="right", padx=4)
        timeline = ttk.Frame(display)
        timeline.pack(side="bottom",fill="x",pady=(5,0))
        self.event_index = tk.IntVar(value=0)
        self.event_scale = ttk.Scale(timeline, variable=self.event_index, from_=0, to=0, orient="horizontal",
                                    command=self._select_event)
        self.event_scale.pack(fill="x")
        self.event_label = tk.StringVar()
        ttk.Label(timeline, textvariable=self.event_label).pack(anchor="w")
        self.view_hint = ttk.Label(timeline,text="Arraste uma partícula ou a cruz azul. Roda: zoom · Botão direito: mover vista.",
                                   style="Muted.TLabel",justify="left",wraplength=650)
        self.view_hint.pack(fill="x",pady=4)
        self.view.pack(fill="both", expand=True)
        self.compact = None
        self.body.bind("<Configure>",self._reflow)
        display.bind("<Configure>",lambda event: (self.status_label.configure(wraplength=max(180,event.width)),
                                                   self.view_hint.configure(wraplength=max(180,event.width))))
        self._sync_visibility()

    def _reflow(self,event):
        compact = event.width < 740
        if compact == self.compact:
            return
        self.compact = compact
        self.sidebar.grid_forget()
        self.display.grid_forget()
        self.body.columnconfigure(0,weight=1 if compact else 0)
        self.body.columnconfigure(1,weight=0 if compact else 1)
        self.body.rowconfigure(0,weight=1)
        self.body.rowconfigure(1,weight=1 if compact else 0)
        if compact:
            self.display.grid(row=0,column=0,sticky="nsew",pady=(0,10))
            self.sidebar.grid(row=1,column=0,sticky="nsew")
        else:
            self.sidebar.grid(row=0,column=0,sticky="nsew")
            self.display.grid(row=0,column=1,sticky="nsew")

    def set_theme(self,dark):
        self.scroll_form.canvas.configure(background="#151B1A" if dark else "#F5F5EF")
        self.view.dark = dark
        self.view.schedule()

    def _vector_changed(self,key,aggregate=False):
        if self.vector_sync:
            return
        self.vector_sync = True
        try:
            if aggregate:
                values = self.values[key].get().split()
                if len(values)==3:
                    for variable,value in zip(self.vector_values[key],values):
                        variable.set(value)
            else:
                self.values[key].set(" ".join(variable.get() for variable in self.vector_values[key]))
        finally:
            self.vector_sync = False

    def _sync_visibility(self):
        mode = next(key for key,label in MODES.items() if label==self.mode.get())
        pattern = next(key for key,label in PATTERNS.items() if label==self.pattern.get())
        key = (mode,pattern,bool(self.manual),getattr(self,"use_positions",False))
        if getattr(self,"visibility_key",None)==key:
            return
        self.visibility_key = key
        self.mode_selector.configure(values=tuple(label for key,label in MODES.items() if key!="script" or self.script_events))
        visible = dict(rate=mode=="per_second",batch=mode=="per_steps",every=mode=="per_steps",start=mode!="script",
                       origin=pattern in ("line","cloud") and mode!="script",
                       extent=pattern in ("line","cloud") and mode!="script",
                       axis=pattern=="line" and mode!="script", seed=pattern=="cloud" and mode!="script")
        # Repack in a stable order whenever the selection changes.
        for key in visible:
            self.field_rows[key].pack_forget()
        for key in ("origin","extent","axis","seed","rate","batch","every","start"):
            if visible[key]:
                self.field_rows[key].pack(fill="x",pady=(0,8))
        fixed_count = mode=="script" or pattern=="mesh" and bool(self.manual) and getattr(self,"use_positions",False)
        self.field_widgets["count"].configure(state="readonly" if fixed_count else "normal")
        if fixed_count:
            self.values["count"].set(str(len(self.script_events) if mode=="script" else len(self.manual)))
        self.count_hint.configure(text="A quantidade acompanha as posições do plano importado." if fixed_count else
                                  "O total limita a quantidade solicitada na simulação.")
        self.pattern_selector.configure(state="disabled" if mode=="script" else "readonly")
        self.pattern_hint.configure(text="As posições e velocidades seguem o plano importado ou editado com o mouse." if mode=="script" else {
            "mesh":"Usa as posições importadas ou os centros disponíveis na malha.",
            "line":"Distribui cada lote ao longo de uma linha centrada na região.",
            "cloud":"Distribui cada lote dentro da região. A semente permite repetir o padrão."}[pattern])
        self.timing_hint.configure(text={"initial":"Todas as partículas entram no primeiro passo configurado.",
            "per_second":"Define a quantidade por segundo de tempo físico.",
            "per_steps":"Insere um lote a cada N subpassos DEM. O intervalo não usa passos CFD.",
            "script":"Cada evento tem seu próprio instante. Importe Python para substituir o plano."}[mode])
        if mode=="script":
            self.velocity_group.pack_forget()
        elif not self.velocity_group.winfo_manager():
            self.velocity_group.pack(fill="x",pady=(0,14))

    def _select_event(self,value):
        self.event_index.set(round(float(value)))
        self.display_event()

    def set_project(self, project, mesh_case=None):
        key = (project, mesh_case)
        if self.key == key:
            return
        self.key, self.project = key, project
        if project is None:
            self.view.project = None
            self.view.redraw()
            return
        self.updating = True
        dem = project.dem or DemSettings()
        self.manual, self.script_events = dem.positions_m, dem.insertion_events
        self.use_positions = dem.use_positions
        self.pattern.set(PATTERNS[dem.insertion_pattern])
        self.mode.set(MODES[dem.insertion_mode])
        self.axis.set("XYZ"[dem.insertion_axis])
        mesh_path = mesh_case / "constant/polyMesh" if mesh_case else None
        if mesh_path != self.mesh_key:
            self.mesh_key = mesh_path
            try:
                self.mesh = read_data(self, "Carregando malha de inserção", VolumeMesh, mesh_path) if mesh_path else None
            except (OSError, ValueError):
                self.mesh = None
        g = project.geometry
        self.low = self.mesh.low if self.mesh else (0., 0., 0.)
        self.high = self.mesh.high if self.mesh else (g.length, g.height, g.depth)
        origin = dem.insertion_origin_m or tuple((a+b)/2 for a,b in zip(self.low,self.high))
        data = dict(count=dem.particles, diameter=dem.diameter_um, rate=dem.insertion_rate,
                    batch=dem.insertion_batch, every=dem.insertion_every, start=dem.insertion_start,
                    origin=origin, extent=dem.insertion_extent_m, velocity=dem.insertion_velocity, seed=dem.insertion_seed)
        for name, value in data.items():
            self.values[name].set(" ".join(f"{v:.12g}" for v in value) if isinstance(value, tuple) else str(value))
        self.view.project = project
        self.view.scene_bounds = (self.low[0], self.low[1], self.high[0], self.high[1]) if g.planar else (self.low, self.high)
        edges = set()
        if self.mesh:
            for span in self.mesh.patches.values():
                for index in span:
                    face = self.mesh.faces[index]
                    if g.planar:
                        zs = [self.mesh.points[i][2] for i in face]
                        if max(zs)-min(zs) <= max(1e-12, (self.high[2]-self.low[2])*1e-8):
                            continue
                        # Front and back project to the same edge in XY.
                        points = tuple(dict.fromkeys(self.mesh.points[i][:2] for i in face))
                        if len(points)==2:
                            edges.add(tuple(sorted((x,y,self.low[2]) for x,y in points)))
                            continue
                    for a, b in zip(face, face[1:]+face[:1]):
                        edges.add(tuple(sorted((self.mesh.points[a], self.mesh.points[b]))))
        self.view.edges = tuple(edges)
        self.view._world_layers_key = None
        self.updating = False
        self.preview()

    def read(self):
        def number(name):
            return self.values[name].get().strip().replace(",", ".")
        def vector(name):
            return tuple(float(v) for v in number(name).split())
        def saved_vector(name,fallback):
            try:
                value = vector(name)
                if len(value)==3 and all(math.isfinite(v) for v in value):
                    return value
            except ValueError:
                pass
            return fallback
        current = self.studio.dem_settings or DemSettings()
        pattern = next(key for key, label in PATTERNS.items() if label == self.pattern.get())
        mode = next(key for key, label in MODES.items() if label == self.mode.get())
        spatial = pattern in ("line","cloud") and mode!="script"
        return replace(current, particles=int(number("count")), diameter_um=float(number("diameter")),
                       positions_m=self.manual, use_positions=self.use_positions,
                       insertion_pattern=pattern,
                       insertion_mode=mode,
                       insertion_rate=float(number("rate")) if mode=="per_second" else current.insertion_rate,
                       insertion_batch=int(number("batch")) if mode=="per_steps" else current.insertion_batch,
                       insertion_every=int(number("every")) if mode=="per_steps" else current.insertion_every,
                       insertion_start=int(number("start")) if mode!="script" else current.insertion_start,
                       insertion_origin_m=vector("origin") if spatial else saved_vector("origin",current.insertion_origin_m or
                           tuple((a+b)/2 for a,b in zip(self.low,self.high))),
                       insertion_extent_m=vector("extent") if spatial else current.insertion_extent_m,
                       insertion_velocity=vector("velocity") if mode!="script" else current.insertion_velocity,
                       insertion_axis="XYZ".index(self.axis.get()) if pattern=="line" else current.insertion_axis,
                       insertion_seed=int(number("seed")) if pattern=="cloud" and mode!="script" else current.insertion_seed,
                       insertion_events=self.script_events)

    def schedule(self, *_):
        if not self.updating:
            self._sync_visibility()
            if self.job is None:
                self.job = self.after(120, self.preview)

    def preview(self):
        self.job = None
        if not self.project:
            return
        self._sync_visibility()
        try:
            dem = self.read()
            self.origin = dem.insertion_origin_m
            if self.project.geometry.planar and dem.coupling in ("auto", "resolved"):
                self.origin = (*self.origin[:2], (self.low[2]+self.high[2])/2)
            self.source_pattern, self.source_extent, self.source_axis = dem.insertion_pattern, dem.insertion_extent_m, dem.insertion_axis
            self.diameter = dem.diameter_um * 1e-6
            points = ()
            if dem.insertion_pattern == "mesh" and not dem.positions_for_insertion and dem.insertion_mode != "script":
                if self.mesh:
                    points = self._automatic_points(dem)
            self.events = insertion_plan(dem, self.low, self.high, self.project.geometry.planar,
                                         self.project.flow.delta_t/dem.substeps, points)
            self.steps = tuple(dict.fromkeys(event[0] for event in self.events))
            self.event_scale.configure(to=max(0, len(self.steps)-1))
            self.event_index.set(min(self.event_index.get(), max(0, len(self.steps)-1)))
            last = self.events[-1][0]
            end = self.project.flow.iterations * dem.substeps
            note = " · Há eventos após o fim da simulação; ajuste o Solver." if last >= end else ""
            self.status.set(f"Partículas previstas: {len(self.events)} · Instantes de inserção: {len(self.steps)}.{note}\n"
                            "As posições serão verificadas contra o fluido e as paredes antes da execução.")
            self.display_event()
        except (ValueError, OSError, KeyError, ArithmeticError) as error:
            self.events = self.view.events = ()
            self.status.set(str(error))
            self.view.redraw()

    def _automatic_points(self,dem):
        key = (self.mesh_key,self.project,dem.diameter_um,dem.particles,dem.coupling,dem.exit_patches)
        if getattr(self,"automatic_key",None)==key:
            return self.automatic_points
        from threading import Event
        from .cfdem_project import insertion_points, minimum_cell_volume
        from .cfdem_periodic import periodic_axes
        from .cfdem_sizing import coupling_regime
        from .simulation import simulation_boundary_specs
        specs = dict((name,role) for name,role,_ in simulation_boundary_specs(self.mesh_key.parent.parent,self.project))
        periodic = periodic_axes(self.mesh,specs)
        walls = {name for name,role in specs.items() if role in ("wall","slip") or
                 role in ("inlet","outlet") and dem.exit_patches is not None and name not in dem.exit_patches}
        thickness = self.high[2]-self.low[2] if self.project.geometry.planar else None
        regime = coupling_regime(dem,self.project.flow.density,
                                 minimum_cell_volume(self.mesh,self.mesh_key.parent.parent),thickness=thickness)[0]
        points = insertion_points(self.mesh,self.project.geometry.planar,self.diameter,dem.particles,Event(),
                                  spanning_walls=walls if regime=="resolved" or any(periodic) else None,
                                  cylinder=bool(thickness and regime=="resolved"),periodic=periodic)
        self.automatic_key, self.automatic_points = key, points
        return points

    def display_event(self):
        if not self.events:
            return
        step = self.steps[min(self.event_index.get(), len(self.steps)-1)]
        self.view.events = tuple(event for event in self.events if event[0] == step)
        try:
            dt = self.project.flow.delta_t / self.read().substeps
        except ValueError:
            return
        self.event_label.set(f"Passo DEM {step} · t = {step*dt:.7g} s · {len(self.view.events)} partículas neste evento")
        self.view.schedule()

    def snapshot(self):
        return self.origin, self.events, self.view.events, self.read().insertion_pattern

    def focus_particles(self):
        if not self.view.events or not self.view.project_point:
            return
        points = [point for _,point,_ in self.view.events]
        screen = [self.view.project_point(point) for point in points]
        xs, ys = zip(*screen)
        size = max(self.diameter*self.view.projection[0], 1.)
        factor = min(self.view.winfo_width()*.65/max(max(xs)-min(xs)+2*size,1),
                     self.view.winfo_height()*.65/max(max(ys)-min(ys)+2*size,1))
        self.view.camera.scale *= factor
        self.view.redraw()
        point = tuple(sum(axis)/len(points) for axis in zip(*points))
        x,y = self.view.project_point(point)
        self.view.camera.pan(self.view.winfo_width()/2-x, self.view.winfo_height()/2-y)
        self.view.redraw()

    def translate(self, delta, index, snapshot):
        origin, events, shown, pattern = snapshot
        self.updating = True
        def shift(point):
            return tuple(p+d for p,d in zip(point,delta))
        if self.move_mode.get() == "Região inteira" and pattern in ("line", "cloud") and self.mode.get() != MODES["script"]:
            self.values["origin"].set(" ".join(f"{v:.12g}" for v in shift(origin)))
            self.events = tuple((step,shift(point),velocity) for step,point,velocity in events)
        else:
            target = shown[index] if index is not None else None
            self.script_events = tuple((step, shift(point) if self.move_mode.get() == "Região inteira" or
                                        event == target else point, velocity) for event in events
                                       for step,point,velocity in (event,))
            self.mode.set(MODES["script"])
            self.events = self.script_events
            self.values["count"].set(str(len(self.script_events)))
            if self.move_mode.get() == "Região inteira":
                self.values["origin"].set(" ".join(f"{v:.12g}" for v in shift(origin)))
        self.updating = False
        self.origin = shift(origin) if self.move_mode.get()=="Região inteira" else origin
        self._sync_visibility()
        self.display_event()

    def apply(self):
        if not self.project or self.studio.worker:
            return False
        try:
            dem = self.read()
        except ValueError as error:
            messagebox.showerror("Inserção de partículas", str(error), parent=self)
            return False
        self.studio.dem_settings = dem
        self.studio._schedule_preview()
        self.status.set("Inserção aplicada. Salve o projeto para gravar.")
        return True

    def import_script(self):
        if self.apply():
            self.studio._apply_particle_script()
