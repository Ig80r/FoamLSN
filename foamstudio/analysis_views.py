"""Tk views for convergence and native OpenFOAM fields."""

import math
from .frontend import LIGHT_CANVAS, widgets as tk
from bisect import bisect_right
from .frontend import ttk

from .loading import read_data
from .field_data import FittedMesh, Grid, PlanarMesh, field_data, field_times
from .case_fields import CaseFields
from .glyph_sampling import planar_samples, spatial_samples, glyph_values, vertex_colors, VOLUME, AREA, BOUNDS
from .result_style import (DEFAULT_COLORMAP, PRESSURE, Style, arrows, default_vector_style,
                           legend, mapped_fields, palette_index, settings)
from .result_png import export_png
from .navigation import Camera, wheel_steps
from .project import BODY_FITTED_ADAPTIVE_METHODS, Project
from .raster import PlanarRaster
from .gpu_view import try_gpu
from .planar_view import field_surface
from .solution_results import FIELD_ORDER, internal_values
from .stream_periodic import cyclic_planes
from .streamlines import cell_locator, grid_seeds, trace, velocity_sampler, visible_runs
from .volume_view import VolumeMesh, VolumeView, draw_particle


THEMES = {
    True: ("#151B1A", "#DCE5DD", "#33463c"),
    False: (LIGHT_CANVAS, "#293B30", "#bfd2c1"),
}
SERIES = {"Ux": "#82bd91", "Uy": "#5289ef", "Uz": "#b17ae8", "p": "#eda56b", "k": "#f06d8d",
          "omega": "#aab83c", "epsilon": "#c9b663"}
SOLVER_GRAPHS = {
    "Resíduos iniciais": ("rows", FIELD_ORDER, "Resíduo", True),
    "Resíduos finais": ("final", FIELD_ORDER, "Resíduo da última correção", True),
    "Courant": ("courant", ("Médio", "Máximo"), "Courant antes do ajuste do passo", False),
    "Continuidade": ("continuity", ("Local", "Global", "Acumulado"), "Erro de continuidade", False),
    "Queda de pressão": ("pressure", ("Δp",), "Entrada − saída (Pa)", False),
    "Vazão": ("flux", ("Entrada", "Saída"), "Vazão volumétrica (m³/s)", False),
    "Desequilíbrio de vazão": ("imbalance", ("Desequilíbrio",), "|Qsaída − Qentrada| / max(|Q|) (%)", False),
}
COLORMAPS = {
    "Clássico": ((20, 43, 34), (61, 128, 80), (130, 189, 145), (237, 165, 107), (255, 230, 194)),
    "Azul–verde": ((21, 26, 67), (39, 71, 135), (27, 130, 154), (63, 181, 134), (233, 222, 93)),
    "Quente–frio": ((31, 72, 138), (101, 155, 214), (238, 239, 232), (225, 125, 96), (138, 28, 41)),
    "Espectral": ((51, 24, 70), (37, 90, 225), (37, 219, 151), (248, 223, 48), (205, 45, 22)),
    "Azul–âmbar": ((9,8,79),(26,43,114),(48,88,157),(78,151,189),(147,197,189),
                   (195,190,135),(215,157,72),(219,106,37),(181,57,22)),
    "Cinza": ((18, 18, 18), (244, 244, 244)),
}
QUANTITIES = {
    "Módulo da velocidade |U|": ("|U|", "m/s"),
    "Velocidade Ux": ("Ux", "m/s"),
    "Velocidade Uy": ("Uy", "m/s"),
    "Velocidade Uz": ("Uz", "m/s"),
    "Pressão cinemática p": ("p", "m²/s²"),
    "Fração volumétrica de fluido": ("voidfraction", "adimensional"),
    "Energia turbulenta k": ("k", "m²/s²"),
    "Dissipação ε": ("epsilon", "m²/s³"),
    "Frequência ω": ("omega", "1/s"),
    "Viscosidade turbulenta": ("nut", "m²/s"),
    'Viscosidade modificada SA':('nuTilda','m²/s'),
    'Energia turbulenta kt':('kt','m²/s²'),
    'Energia laminar kl':('kl','m²/s²'),
    'Intermitência γ':('gammaInt','adimensional'),
    'Reynolds de transição Reθ':('ReThetat','adimensional'),
    'Razão de tensões φ':('phit','adimensional'),
    'Flutuação normal v²':('v2','m²/s²'),
}


def color(index, colors):
    fraction = index / 255 * (len(colors) - 1)
    segment = min(int(fraction), len(colors) - 2)
    a, b = colors[segment:segment + 2]
    return bytes(round(start + (end - start) * (fraction - segment)) for start, end in zip(a, b))


PALETTES = {name: tuple(color(value, colors) for value in range(256)) for name, colors in COLORMAPS.items()}


class ResidualPlot(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, highlightthickness=0)
        self.dark = True
        self.rows = {}
        self.tolerance = None
        self.transient = False
        self.graph = "Resíduos iniciais"
        self._pending_redraw = None
        self.bind("<Configure>", self.redraw)

    def update_data(self, rows, tolerance):
        self.rows = rows
        self.tolerance = tolerance
        if self._pending_redraw is None:
            self._pending_redraw = self.after(120, self.redraw)

    def redraw(self, _event=None):
        if self._pending_redraw is not None:
            self.after_cancel(self._pending_redraw)
            self._pending_redraw = None
        background, text, grid = THEMES[self.dark]
        self.configure(background=background)
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        self.create_text(18, 18, text=self.graph, anchor="nw", fill=text, font=("Segoe UI", 13, "bold"))
        if width < 260 or height < 170:
            return
        _, fields, unit, logarithmic = SOLVER_GRAPHS[self.graph]
        ordered = sorted(self.rows.items())
        series = {
            field: [(step, math.log10(value) if logarithmic else value) for step, row in ordered
                    if (value := row.get(field)) is not None and math.isfinite(value)
                    and (not logarithmic or value > 0)]
            for field in fields
        }
        plotted = [point for points in series.values() for point in points]
        if not plotted:
            self.create_text(width / 2, height / 2, text="Sem dados para este gráfico.", fill=text)
            return

        begin, end = min(point[0] for point in plotted), max(point[0] for point in plotted)
        floor = min(point[1] for point in plotted)
        ceil = max(point[1] for point in plotted)
        tolerance = (math.log10(self.tolerance) if logarithmic else self.tolerance) if self.tolerance else None
        if tolerance is not None:
            floor, ceil = min(floor, tolerance), max(ceil, tolerance)
        if logarithmic:
            lower, upper = math.floor(floor), max(math.ceil(ceil), math.floor(floor) + 1)
        else:
            pad = (ceil - floor) * .06 or abs(floor) * .06 or .01
            lower, upper = floor - pad, ceil + pad
        data_end = end if end > begin else begin + 1
        legend_x,legend_y=23,53
        legend={}
        for field,points in series.items():
            if not points:continue
            span=35+max(28,len(field)*8)
            if legend_x+span>width-20 and legend_x>23:
                legend_x=23;legend_y+=18
            legend[field]=(legend_x,legend_y)
            legend_x+=span
        left, top, right, bottom = 70, max(77,legend_y+24), width - 32, height - 64
        if bottom<=top+20:return

        def draw_point(step, exponent):
            return (left + (step - begin) / (data_end - begin) * (right - left),
                    bottom - (exponent - lower) / (upper - lower) * (bottom - top))

        ticks = (range(lower, upper + 1, max(1, math.ceil((upper - lower) / 9))) if logarithmic
                 else [lower + (upper - lower) * i / 5 for i in range(6)])
        for level in ticks:
            _, y = draw_point(begin, level)
            self.create_line(left, y, right, y, fill=grid)
            self.create_text(left - 9, y, text=f"1e{level}" if logarithmic else f"{level:.3g}", anchor="e", fill=text)
        tick_values = [begin + (end - begin) * i / 5 for i in range(6)]
        iteration_ticks = sorted(set(tick_values) if self.transient else {round(value) for value in tick_values})
        for step in iteration_ticks:
            x, _ = draw_point(step, lower)
            self.create_line(x, top, x, bottom, fill=grid)
            self.create_text(x, bottom + 13, text=f"{step:.4g}" if self.transient else str(step), fill=text)
        self.create_rectangle(left, top, right, bottom, outline=grid)
        self.create_text((left + right) / 2, height - 21,
                         text="Tempo (s)" if self.transient else "Iteração SIMPLE", fill=text)
        self.create_text(16, (top + bottom) / 2, text=f"{unit} · escala log" if logarithmic else unit, angle=90, fill=text)
        if tolerance is not None:
            _, y = draw_point(begin, tolerance)
            self.create_line(left, y, right, y, fill=text, dash=(4, 4))
            self.create_text(right - 6, y - 5 if y > top + 12 else y + 17, anchor="se",
                             text=f"{'Tolerância' if logarithmic else 'Alvo'} {self.tolerance:.2g}", fill=text)
        for index, (field, points) in enumerate(series.items()):
            if not points:
                continue
            shade = SERIES.get(field, tuple(SERIES.values())[index%len(SERIES)])
            pixels = [draw_point(*point) for point in points]
            if len(pixels) > 1:
                self.create_line(*(coordinate for point in pixels for coordinate in point), fill=shade, width=2)
            else:
                x, y = pixels[0]
                self.create_oval(x - 3, y - 3, x + 3, y + 3, fill=shade, outline="")
            legend_x,legend_y=legend[field]
            self.create_line(legend_x, legend_y, legend_x + 19, legend_y, fill=shade, width=3)
            self.create_text(legend_x + 25, legend_y, text=field, anchor="w", fill=text)


class FieldViewer(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.dark = True
        self.case = None
        self.fields = None
        self.latest = None
        self.native_volume = False
        self.native_planar = False
        self.skip_initial = False
        self.markers = {}
        self.transient = False
        self.grid = None
        self.cache = None
        self.values = None
        self.image = None
        self.bounds = None
        self.visible = None
        self.raster = None
        self.raster_grid = None
        self.labels = None
        self.color_cache = None
        self.stream_grid = None
        self.stream_locator = None
        self.stream_key = None
        self.stream_paths = ()
        self.stream_error = ""
        self.periodic_planes = ()
        self.wrap_streams = True
        self.stream_options = ("grade", "both", 35, 0., True, False)
        self.seed_positions = ()
        self.seed_pick = 0
        self.stream_colors = ()
        self.stream_color_scale = 0.
        self.show_field = True
        self.camera = Camera()
        self.drag = None
        self.error = ""
        self.frames = []
        self.meshes = {}
        self.mesh_path = None
        self.timer = None
        self.frame_index = tk.DoubleVar()
        controls = ttk.Frame(self, padding=(0, 0, 0, 8))
        controls.pack(fill="x")
        self.quantity = tk.StringVar(value=next(iter(QUANTITIES)))
        self.time = tk.StringVar()
        self.layer = tk.StringVar(value="1")
        self.edges = tk.BooleanVar(value=False)
        self.streamlines = tk.BooleanVar(value=False)
        self.quantities = ttk.Combobox(controls, textvariable=self.quantity, values=list(QUANTITIES),
                                        state="disabled", width=27)
        self.quantities.pack(side="left", padx=(0, 12))
        self.time_label = ttk.Label(controls, text="Instante")
        self.time_label.pack(side="left", padx=(0, 5))
        self.times = ttk.Combobox(controls, textvariable=self.time, state="disabled", width=10)
        self.times.pack(side="left", padx=(0, 12))
        ttk.Label(controls, text="Camada Z").pack(side="left", padx=(0, 5))
        self.layers = ttk.Spinbox(controls, from_=1, to=1, state="disabled", textvariable=self.layer,
                                  width=5, command=self.refresh)
        self.layers.pack(side="left", padx=(0, 10))
        appearance = ttk.Frame(self, padding=(0, 0, 0, 8))
        appearance.pack(fill="x")
        self.colormap = tk.StringVar(value=DEFAULT_COLORMAP)
        ttk.Label(appearance, text="Colormap").pack(side="left", padx=(0, 5))
        palette = ttk.Combobox(appearance, textvariable=self.colormap, values=list(COLORMAPS),
                               state="readonly", width=15)
        palette.pack(side="left", padx=(0, 10))
        palette.bind("<<ComboboxSelected>>", lambda _: self.redraw())
        ttk.Checkbutton(appearance, text="Malha", variable=self.edges, command=self.redraw).pack(side="left")
        self.stream_toggle = ttk.Checkbutton(appearance, text="Linhas de corrente", variable=self.streamlines,
                                             state="disabled", command=self.refresh)
        self.stream_toggle.pack(side="left", padx=(8, 0))
        self.stream_settings = ttk.Button(appearance, text="Traçado…", command=self._edit_streamlines)
        self.stream_settings.pack(side="left", padx=(5, 0))
        ttk.Button(appearance, text="Enquadrar", command=self.fit).pack(side="left", padx=(10, 0))
        self.style_options = default_vector_style(Style(smooth=True))
        self.glyphs = tk.BooleanVar(self, False)
        self.glyph_data = ()
        self.glyph_peak = 0.
        self.vector_key = None
        presentation = ttk.Frame(self, padding=(0,0,0,6))
        presentation.pack(fill="x")
        ttk.Checkbutton(presentation, text="Vetores de velocidade", variable=self.glyphs,
                        command=self.refresh).pack(side="left")
        ttk.Button(presentation, text="Aparência…", command=lambda: settings(self)).pack(side="left", padx=8)
        ttk.Button(presentation, text="Exportar PNG…", command=lambda: export_png(self)).pack(side="right")
        self.volume_bar = ttk.Frame(self, padding=(0, 0, 0, 5))
        for axis in ("Iso", "XY", "XZ", "YZ"):
            ttk.Button(self.volume_bar, text=axis, width=4,
                       command=lambda direction=axis: self.volume.orient(direction)).pack(side="left", padx=(0, 3))
        self.section_kind = tk.StringVar(value="Superfície")
        self.section_modes = ttk.Combobox(self.volume_bar, textvariable=self.section_kind, width=10,
                                          state="readonly", values=("Superfície", "Corte X", "Corte Y", "Corte Z"))
        self.section_modes.pack(side="left", padx=5)
        self.section_modes.bind("<<ComboboxSelected>>", self._volume_section_mode)
        self.cut = ttk.Scale(self.volume_bar, from_=.01, to=.99, length=100, command=self._cut_drag)
        self.cut.set(.5)
        self.cut.pack(side="left")
        self.cut.bind("<ButtonRelease-1>", lambda _: self.redraw())
        self.cut.bind("<KeyRelease>", lambda _: self.redraw())
        self.volume_light = tk.BooleanVar(value=True)
        ttk.Checkbutton(self.volume_bar, text="Luz", variable=self.volume_light, command=self.redraw).pack(side="left")
        self.volume_probe = tk.StringVar()
        ttk.Label(self.volume_bar, textvariable=self.volume_probe).pack(side="left", padx=5)
        transport = ttk.Frame(self, padding=(0, 0, 0, 7))
        transport.pack(fill="x")
        self.previous = ttk.Button(transport, text="‹", width=3, command=lambda: self.step(-1))
        self.play = ttk.Button(transport, text="▶ Reproduzir", width=14, command=self.toggle_play)
        self.following = ttk.Button(transport, text="›", width=3, command=lambda: self.step(1))
        for button in (self.previous, self.play, self.following):
            button.pack(side="left", padx=(0, 4))
        self.speed = tk.StringVar(value="1×")
        self.speed_picker = ttk.Combobox(transport, textvariable=self.speed, width=5, state="disabled",
                                         values=("0.25×", "0.5×", "1×", "2×", "4×"))
        self.speed_picker.pack(side="left", padx=(5, 0))
        self.speed_picker.bind("<<ComboboxSelected>>", self._reschedule_play)
        self.timeline = ttk.Scale(transport, from_=0, to=1, variable=self.frame_index, command=self.scrub)
        self.timeline.pack(side="left", fill="x", expand=True, padx=7)
        self.frame_status = ttk.Label(transport, width=12, anchor="e")
        self.frame_status.pack(side="right")
        self._transport_state()
        self.canvas = tk.Canvas(self, highlightthickness=0)
        self.canvas.schedule=self._schedule_redraw
        self.canvas.pack(fill="both", expand=True)
        self.volume = VolumeView(self, moved=self._probe_volume)
        self.volume_mode = False
        self.volume_mesh_key = None
        self.volume_surface = None
        self.volume_trace_key = None
        self.canvas.bind("<Configure>", self.redraw)
        self.canvas.bind("<Map>", self.redraw)
        self.canvas.bind("<Motion>", self.read_cursor)
        self.canvas.bind("<Leave>", self._leave_cursor)
        self.pan_pending = False
        self.redraw_job = None
        for button in (1, 2, 3):
            self.canvas.bind(f"<ButtonPress-{button}>", self._begin)
            self.canvas.bind(f"<B{button}-Motion>", self._pan)
            self.canvas.bind(f"<ButtonRelease-{button}>", self._end_pan)
        for action in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.canvas.bind(action, self._zoom)
        self.canvas.bind("<Double-Button-1>", self.fit)
        self.quantities.bind("<<ComboboxSelected>>", lambda _: self.refresh())
        self.times.bind("<<ComboboxSelected>>", lambda _: self.step(0))
        self.bind("<Unmap>", lambda _: self.pause())

    def set_case(self, case, latest=None, *, native_volume=False, native_planar=False, markers=None,
                 marker_radius=0.0, skip_initial=False):
        markers = markers or {}
        if (case, latest, native_volume, native_planar, markers, marker_radius, skip_initial) == (
                self.case, self.latest, self.native_volume, self.native_planar, self.markers,
                self.volume.marker_radius, self.skip_initial):
            return
        self.pause()
        self.case, self.latest = case, latest
        self.fields = None
        self.native_volume, self.markers = native_volume, markers
        self.native_planar = native_planar
        self.skip_initial = skip_initial
        self._probe_text=None
        self._sampler = None
        self.vector_key = self.vector_values = None
        self._pressure_cache = None
        self.glyph_data = ()
        self._cut_surface = self._cut_glyph_key = self._cut_rows = None
        self.periodic_planes = ()
        self.wrap_streams = True
        self._smooth_cache = self._vertex_rgb = None
        self._sample_grid = self._sample_sites = None
        self.vector_grid = None
        self.grid = self.cache = self.values = None
        self.volume_surface = self.volume.surface = None
        self.volume.polylines = ()
        self.volume.markers = ()
        self.volume.markers_only = False
        self.volume.marker_radius = marker_radius
        self._set_volume_mode(False)
        self.raster = self.raster_grid = self.color_cache = None
        self.stream_key = self.stream_grid = self.stream_locator = None
        self.stream_paths = ()
        self.stream_error = ""
        self.seed_positions = ()
        self.seed_pick = 0
        self.canvas.configure(cursor="")
        self.frames = []
        self.meshes.clear()
        self.mesh_path = None
        self.frame_index.set(0)
        self._transport_state()
        self.camera.reset()
        self.error = ""
        self.quantities.configure(state="disabled")
        self.times.configure(state="disabled", values=())
        self.layers.configure(state="disabled")
        self.time.set("")
        self.redraw()

    def _transport_state(self):
        count = len(self.frames)
        index = self.frames.index(self.time.get()) if self.time.get() in self.frames else 0
        self.previous.configure(state="normal" if count and index else "disabled")
        self.play.configure(state="normal" if count > 1 else "disabled")
        self.following.configure(state="normal" if index < count - 1 else "disabled")
        self.timeline.configure(state="normal" if count > 1 else "disabled")
        self.speed_picker.configure(state="readonly" if count > 1 and self.transient else "disabled")
        state = "normal" if count and not getattr(self, "volume_mode", False) else "disabled"
        self.stream_toggle.configure(state=state)
        self.stream_settings.configure(state=state)
        self.frame_status.configure(text=f"{index + 1} / {count}" if count else "")

    def pause(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        self.play.configure(text="▶ Reproduzir")

    def toggle_play(self):
        if self.timer is not None:
            self.pause()
            return
        if len(self.frames) < 2:
            return
        if self.time.get() == self.frames[-1]:
            self._frame(0)
        self.play.configure(text="Ⅱ Pausar")
        self._schedule_play()

    def _schedule_play(self):
        self.timer = self.after(round(170 / float(self.speed.get().removesuffix("×"))), self._play_next)

    def _reschedule_play(self, _event):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self._schedule_play()

    def _play_next(self):
        self.timer = None
        index = int(self.frame_index.get()) + 1
        self._frame(index)
        if index < len(self.frames) - 1 and not self.error:
            self._schedule_play()
        else:
            self.pause()

    def step(self, offset):
        self.pause()
        if self.frames:
            self._frame(self.frames.index(self.time.get()) + offset)

    def scrub(self, index):
        self.pause()
        if self.frames:
            self._frame(round(float(index)))

    def _frame(self, index):
        index = max(0, min(index, len(self.frames) - 1))
        self.frame_index.set(index)
        self.time.set(self.frames[index])
        self._transport_state()
        self.refresh()

    def fit(self, _event=None):
        if self.volume_mode:
            self.volume.fit()
            return
        self.camera.reset()
        self.redraw()

    def _begin(self, event):
        if self.seed_pick and self.visible:
            self.drag = None
            x0, y0, _ = self.grid.low
            x1, y1, _ = self.grid.high
            left, top, right, bottom = self.bounds
            sx0, sy0, sx1, sy1 = self.visible
            if sx0 <= event.x < sx1 and sy0 <= event.y < sy1:
                point = (x0 + (x1 - x0) * (event.x - left) / (right - left),
                         y0 + (y1 - y0) * (bottom - event.y) / (bottom - top))
                self.seed_positions = (*self.seed_positions, point)
                self.seed_pick -= 1
                self.canvas.configure(cursor="crosshair" if self.seed_pick else "")
                if self.seed_pick == 0:
                    self.refresh()
            return
        self.drag = event.x, event.y

    def _pan(self, event):
        if self.drag and self.values:
            dx, dy = event.x - self.drag[0], event.y - self.drag[1]
            self.camera.pan(dx, dy)
            self._begin(event)
            self.canvas.move("field", dx, dy)
            self.canvas.delete("cursor")
            self.visible = None
            self.pan_pending = True
            if self.raster or getattr(self.canvas,"gpu",None):
                self._schedule_redraw()

    def _end_pan(self, _event):
        self.drag = None
        if self.pan_pending:
            self.redraw()

    def _zoom(self, event):
        if self.values:
            centre = getattr(self, "plot_center", (self.canvas.winfo_width()/2, self.canvas.winfo_height()/2))
            self.camera.zoom(event.x, event.y, centre, wheel_steps(event))
            self._schedule_redraw()

    def _schedule_redraw(self):
        if self.redraw_job is None:
            self.redraw_job = self.after(16, self.redraw)

    def load(self):
        if self.case is None or self.frames or self.error:
            return
        try:
            native = self.native_volume or self.native_planar
            project = None if native else read_data(self, "Carregando projeto", Project.load, self.case / "input.json")
            self.transient = native or project.flow.transient
            self.fields=read_data(self, "Buscando instantes", CaseFields, self.case,decomposed=True if project and project.flow.decomposed_results else None)
            times = self.fields.times
            if self.skip_initial or (project and project.flow.selected_reconstruction):
                times = [time for time in times if float(time) > 0]
            if not times:
                raise ValueError("Nenhum instante contém campos U e p.")
            available = [label for label, (field, _) in QUANTITIES.items()
                         if field in ("|U|", "Ux", "Uy", "Uz", "p") or self.fields.has_field(times[-1],field)]
            self.quantities.configure(values=available)
            if self.quantity.get() not in available:
                self.quantity.set(available[0])
            if self.native_planar:
                self.grid = read_data(self, "Carregando malha 2D", FittedMesh.load, self.case / "constant/polyMesh")
                depth = 1
            elif self.native_volume or not project.geometry.planar:
                self.grid = read_data(self, "Carregando malha 3D", VolumeMesh, self.case / "constant/polyMesh")
                self.volume_surface = read_data(self, "Preparando superfície", self.grid.surface)
                self.volume.bounds = self.grid.low, self.grid.high
                self.volume_mesh_key = None
                self.section_kind.set("Superfície")
                modes = ("Superfície", "Corte X", "Corte Y", "Corte Z")
                if not project or project.mesh.method != "snappy":
                    modes += ("Linhas 3D",)
                if self.markers:
                    modes += ("Partículas",)
                self.section_modes.configure(values=modes)
                self.volume_trace_key = None
                self.cut.state(["disabled"])
                self._set_volume_mode(True)
                depth = 1
            elif project.flow.adaptive:
                self.adaptive_mesh_type = (
                    FittedMesh if project.mesh.method in BODY_FITTED_ADAPTIVE_METHODS or project.refinement_regions or project.mesh.refine_outer_walls else PlanarMesh
                )
                mesh = self.case / "constant/polyMesh"
                for time in times:
                    candidate = self.case / time / "polyMesh"
                    if (candidate / "faces").is_file():
                        mesh = candidate
                    self.meshes[time] = mesh
                depth = 1
            elif project.mesh.method in ("ogrid", "local", "snappy2d", "gmsh") or project.refinement_regions or project.mesh.refine_outer_walls:
                self.grid = read_data(self, "Carregando malha 2D", FittedMesh.load, self.case / "constant/polyMesh")
                depth = 1
            else:
                self.grid = read_data(self, "Carregando grade", Grid.load, self.case, project)
                depth = self.grid.shape[2]
            self._stream_project = project
            if self.grid is not None:
                self.periodic_planes = cyclic_planes(self.case/"constant/polyMesh", self.grid, project,
                                                     not self.volume_mode)
            self.frames = times
            self.quantities.configure(state="readonly")
            self.times.configure(state="readonly", values=times)
            self.time_label.configure(text="Tempo (s)" if self.transient else "Iteração")
            self.timeline.configure(to=max(1, len(times) - 1))
            self.layers.configure(to=depth, state="readonly" if depth > 1 else "disabled")
            self.layer.set(str((depth + 1) // 2))
            first = self.latest if self.latest in times else times[-1]
            self._frame(0 if self.transient and not native else times.index(first))
        except (OSError, ValueError) as error:
            self.error = str(error)
            self.redraw()

    def refresh(self):
        if not self.frames:
            return
        key = (self.time.get(), QUANTITIES[self.quantity.get()][0])
        try:
            if key[0] in self.meshes and self.meshes[key[0]] != self.mesh_path:
                self.grid = read_data(self, "Carregando malha adaptativa", self.adaptive_mesh_type.load, self.meshes[key[0]])
                self.periodic_planes = cyclic_planes(self.meshes[key[0]], self.grid, self._stream_project, True)
                self.mesh_path = self.meshes[key[0]]
            if self.cache is None or self.cache[0] != key:
                self.cache = key, read_data(self, f"Carregando {key[1]} · {key[0]}", field_data, self.case, key[0], self.grid, key[1],reader=self.fields)
            values = self.cache[1]
            self.values = self.grid.slice(values, int(self.layer.get()) - 1) if isinstance(self.grid, Grid) else values
            self.color_cache = None
            self.glyph_data = ()
            self._cut_glyph_key = None
            self.glyph_error = ""
            if self.glyphs.get() and not self.volume_mode:
                try:
                    self._planar_vectors()
                except (OSError, ValueError) as error:
                    self.glyph_error = f"Vetores indisponíveis: {error}"
            if self.volume_mode:
                self.error = ""
                self.redraw()
                return
            if self.grid is not self.raster_grid:
                self.raster_grid = self.grid
                self.raster = None
                if isinstance(self.grid, FittedMesh):
                    self.raster = read_data(self, "Preparando visualização 2D", PlanarRaster.build, self.grid.polygons)
                elif isinstance(self.grid, PlanarMesh):
                    rectangles = (((a, b), (c, b), (c, d), (a, d)) for a, b, c, d in self.grid.rectangles)
                    self.raster = read_data(self, "Preparando visualização 2D", PlanarRaster.build, rectangles)
            self.error = ""
        except (OSError, ValueError) as error:
            self.values = None
            self.error = str(error)
        self.stream_error = ""
        if self.values and self.streamlines.get():
            try:
                self._refresh_streamlines()
            except (OSError, ValueError) as error:
                self.stream_paths = ()
                self.stream_colors = ()
                self.stream_key = None
                self.stream_error = f"Linhas de corrente indisponíveis: {error}"
        self.redraw()

    def _edit_streamlines(self):
        self.pause()
        dialog = tk.Toplevel(self)
        dialog.configure(background=ttk.Style(self).lookup("TFrame", "background"))
        panel = ttk.Frame(dialog, padding=(18, 15))
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(1, weight=1)
        dialog.title("Traçado de linhas de corrente")
        dialog.transient(self.winfo_toplevel())
        seed_modes = {"Grade": "grade", "Linha": "line", "Ponto": "point"}
        directions = {"Ambos os sentidos": "both", "A favor do fluxo": "forward", "Contra o fluxo": "backward"}
        mode, direction, count, length, arrows, colored = self.stream_options
        seed = tk.StringVar(value=next(label for label, key in seed_modes.items() if key == mode))
        traversal = tk.StringVar(value=next(label for label, key in directions.items() if key == direction))
        resolution, limit = tk.StringVar(value=str(count)), tk.StringVar(value=str(length))
        arrow = tk.BooleanVar(value=arrows)
        color = tk.BooleanVar(value=colored)
        background = tk.BooleanVar(value=self.show_field)
        for row, (label, var, choices) in enumerate(
            (("Sementes", seed, tuple(seed_modes)), ("Sentido", traversal, tuple(directions)),
             ("Número de sementes", resolution, ()), ("Comprimento máximo, m (0 = auto)", limit, ()))
        ):
            ttk.Label(panel, text=label).grid(row=row, column=0, sticky="w", pady=4, padx=(0, 10))
            widget = (ttk.Combobox(panel, textvariable=var, values=choices, state="readonly", width=19)
                      if choices else ttk.Entry(panel, textvariable=var, width=21))
            widget.grid(row=row, column=1, sticky="ew")
        ttk.Checkbutton(panel, text="Setas indicando o fluxo", variable=arrow).grid(row=4, columnspan=2, sticky="w")
        ttk.Checkbutton(panel, text="Cor da linha por velocidade no plano XY", variable=color).grid(row=5, columnspan=2, sticky="w")
        ttk.Checkbutton(panel, text="Mostrar campo de fundo", variable=background).grid(row=6, columnspan=2, sticky="w")
        periodic = tk.BooleanVar(dialog, self.wrap_streams and bool(self.periodic_planes))
        ttk.Checkbutton(panel, text="Continuar nas faces periódicas do caso", variable=periodic,
                        state="normal" if self.periodic_planes else "disabled").grid(row=7,columnspan=2,sticky="w")
        note = tk.StringVar()
        ttk.Label(panel, textvariable=note, wraplength=370).grid(row=8, columnspan=2, sticky="w", pady=4)

        def apply(place):
            try:
                n, maximum = int(resolution.get()), float(limit.get().replace(",", "."))
                if not 1 <= n <= 120 or not math.isfinite(maximum) or maximum < 0:
                    raise ValueError
            except ValueError:
                note.set("Use entre 1 e 120 sementes e um comprimento finito não negativo.")
                return
            selected = seed_modes[seed.get()]
            if place and selected == "grade":
                note.set("Escolha Linha ou Ponto para posicionar na vista.")
                return
            self.stream_options = (selected, directions[traversal.get()], n, maximum, arrow.get(), color.get())
            if self.periodic_planes:
                self.wrap_streams = periodic.get()
            self.show_field = background.get()
            if place or selected != mode:
                self.seed_positions = ()
            self.seed_pick = (2 if selected == "line" else 1) if place else 0
            if place:
                self.pause()
            self.canvas.configure(cursor="crosshair" if place else "")
            self.streamlines.set(True)
            dialog.destroy()
            self.refresh()

        ttk.Button(panel, text="Posicionar na vista", command=lambda: apply(True)).grid(row=9, column=0, sticky="w")
        ttk.Button(panel, text="Aplicar", style="Accent.TButton", command=lambda: apply(False)).grid(row=9, column=1, sticky="e")
        dialog.grab_set()
        dialog.bind("<Escape>", lambda _: dialog.destroy())

    def _vectors(self):
        key = self.time.get(), self.layer.get()
        if self.vector_key != key or getattr(self, "vector_grid", None) is not self.grid:
            values = read_data(self, "Lendo velocidade", self.fields.read, key[0], "U", "vector", self.grid.count, vectors=True)
            if isinstance(self.grid, Grid):
                values = self.grid.slice(values, int(key[1])-1)
            self._sampler = None
            self.vector_values = values
            self.vector_grid = self.grid
            self.vector_key = key
        return self.vector_values

    def _glyph_samples(self, vectors):
        style = self.style_options
        pressure = None
        if PRESSURE in (style.color_by,style.length_by):
            if QUANTITIES[self.quantity.get()][0] == "p":
                pressure = self.values
            else:
                key = self.time.get(),self.layer.get()
                cached = getattr(self, "_pressure_cache", None)
                if cached is None or cached[0] is not self.grid or cached[1] != key:
                    pressure = read_data(self, "Lendo pressão", self.fields.read, key[0],"p","scalar",self.grid.count)
                    if isinstance(self.grid,Grid):
                        pressure = self.grid.slice(pressure,int(key[1])-1)
                    self._pressure_cache = self.grid,key,pressure
                pressure = self._pressure_cache[2]
        rows = list(glyph_values(self._sample_sites,vectors,self.values))
        return rows, mapped_fields(style,rows,self._sample_sites,pressure)

    def _planar_vectors(self):
        if self.style_options.sampling == BOUNDS and self.stream_grid is not self.grid:
            self.stream_grid = self.grid
            self.stream_locator = read_data(self, "Indexando células", cell_locator, self.grid)
            self.stream_key = None
        vectors = self._vectors()
        style = self.style_options
        key = (style.sampling,style.stride,style.count,style.seed,self.layer.get())
        if getattr(self,"_sample_grid",None) is not self.grid or self._sample_key != key:
            self._sample_sites = read_data(self, "Preparando vetores", lambda *a: tuple(planar_samples(*a)), self.grid,self.stream_locator,vectors,style)
            self._sample_grid = self.grid
            self._sample_key = key
        samples,self.glyph_mapping = self._glyph_samples(vectors)
        rows = [(x,y,*vector[:2],speed,value) for (x,y),vector,speed,value in samples]
        self.glyph_peak = max((row[4] for row in rows),default=0.)
        self.glyph_data = rows

    def _refresh_streamlines(self):
        if self.stream_grid is not self.grid:
            self.stream_grid = self.grid
            self.stream_locator = read_data(self, "Indexando células", cell_locator, self.grid)
            self.stream_key = None
        time, layer = self.time.get(), self.layer.get()
        key = time, layer, self.stream_options, self.seed_positions, self.wrap_streams
        if self.stream_key == key:
            return
        vectors = self._vectors()
        x0, y0, _ = self.grid.low
        x1, y1, _ = self.grid.high
        mode, direction, count, length, _, colored = self.stream_options
        if mode == "point":
            seeds = self.seed_positions or (((x0 + x1) / 2, (y0 + y1) / 2),)
        elif mode == "line":
            x = x0 + .08 * (x1 - x0)
            a, b = self.seed_positions if len(self.seed_positions) == 2 else (
                (x, y0 + .05 * (y1 - y0)), (x, y1 - .05 * (y1 - y0)))
            seeds = [tuple(p + (q - p) * (i + .5) / count for p, q in zip(a, b)) for i in range(count)]
        else:
            seeds = grid_seeds((x0, y0, x1, y1), count)
        planes = self.periodic_planes if self.wrap_streams else ()
        axes = {i for plane in planes for i,n in enumerate(plane.outward) if abs(n)==1}
        if getattr(self,"_sampler",None) is None or self._sampler_axes != axes:
            self._sampler = read_data(self, "Preparando velocidades", velocity_sampler, self.grid, self.stream_locator, vectors, axes)
            self._sampler_axes = axes
        sample = self._sampler
        maximum = length or max(x1 - x0, y1 - y0) * 1.1
        self.stream_paths = read_data(self, "Traçando linhas de corrente", trace, (x0, y0, x1, y1), self.stream_locator, vectors, seeds=seeds,
                                  direction=direction, max_length=maximum, sample=sample, planes=planes)
        self.stream_colors = ()
        if colored:
            scale = max((math.hypot(*v[:2]) for v in vectors if v is not None), default=0.) or 1.
            self.stream_color_scale = scale
            palette = PALETTES[next(iter(PALETTES))]
            self.stream_colors = tuple("#" + palette[round(255 * min(1., math.hypot(
                *(sample(*path[len(path) // 2]) or (0., 0.))) / scale))].hex() for path in self.stream_paths)
        self.stream_key = key

    def redraw(self, _event=None):
        if self.redraw_job is not None:
            self.after_cancel(self.redraw_job)
            self.redraw_job=None
        if self.volume_mode:
            self._render_volume()
            return
        canvas = self.canvas
        active_gpu=None
        if not canvas.winfo_ismapped():return
        self.pan_pending = False
        style = self.style_options
        background, text, grid_color = style.theme(*THEMES[self.dark])
        canvas.configure(background=background)
        canvas.delete("all")
        self.bounds = None
        self.visible = None
        self.labels = None
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if not self.values:
            if getattr(canvas,"gpu",None):canvas.gpu.hide()
            message = self.error or ("Carregando os campos do caso." if self.case else "Execute a simulação para visualizar os campos.")
            canvas.create_text(width / 2, height / 2, text=message, fill=text, width=max(40, width - 40))
            return
        if width < 210 or height < 150:
            if getattr(canvas,"gpu",None):canvas.gpu.hide()
            return

        adaptive = isinstance(self.grid, PlanarMesh)
        fitted = isinstance(self.grid, FittedMesh)
        nx, ny, nz = (0, 0, 1) if adaptive or fitted else self.grid.shape
        x0, y0, z0 = self.grid.low
        x1, y1, z1 = self.grid.high
        margin_left = 146 if style.position == "Esquerda" else 46
        margin_right = 112 if style.position == "Direita" else 34
        margin_bottom = 114 if style.position == "Inferior" else 46
        margin_top = 42
        if not style.axes and not style.title and style.position == "Oculta":
            margin_top = margin_bottom = margin_left = margin_right = 0
        self.plot_center = (width+margin_left-margin_right)/2, (height+margin_top-margin_bottom)/2
        scale = self.camera.scale * min(max(1,width-margin_left-margin_right-16)/(x1-x0),
                                        max(1,height-margin_bottom-margin_top-18)/(y1-y0))
        image_width = max(1, round((x1 - x0) * scale))
        image_height = max(1, round((y1 - y0) * scale))
        offset_x, offset_y = self.camera.offset
        left = round((width + margin_left - margin_right - image_width) / 2 + offset_x)
        top = round((height + margin_top - margin_bottom - image_height) / 2 + offset_y)
        right, bottom = left + image_width, top + image_height
        self.bounds = left, top, right, bottom
        visible = max(margin_left, left), max(margin_top, top), min(width-margin_right, right), min(height-margin_bottom, bottom)
        start_x, start_y, end_x, end_y = visible
        palette_name = self.colormap.get()
        palette = PALETTES[palette_name]
        key = background, palette_name, style.minimum, style.maximum
        if self.color_cache is None or self.color_cache[0] != key:
            valid = [value for value in self.values if value is not None]
            if valid:
                lo, hi = style.limits(valid)
                solid = bytes.fromhex(background[1:])
                colors = [solid if value is None else palette[palette_index(value, lo, hi)]
                          for value in self.values]
                self.color_cache = key, lo, hi, b"".join(colors) if self.raster else colors
            else:
                self.color_cache = key, 0, 0, None
        _, lo, hi, colors = self.color_cache
        if colors is None:
            canvas.create_text(width / 2, height / 2, text="Esta camada não possui células de fluido.", fill=text)
            return
        field_visible = self.show_field or not self.streamlines.get()
        active_gpu=try_gpu(canvas)
        if active_gpu:
            if getattr(self,"_planar_grid",None) is not self.grid:
                self._planar_grid=self.grid
                self._planar_surface=read_data(self, "Preparando superfície", field_surface, self.grid)
            packed=colors if isinstance(colors,bytes) else b"".join(colors)
            if not field_visible:packed=bytes.fromhex(background[1:])*len(self.values)
            vertex_rgb = None
            if field_visible and style.smooth:
                if getattr(self, "_smooth_cache", None) is not self.color_cache:
                    self._vertex_rgb = read_data(self, "Preparando cores", vertex_colors, self.grid, self.values,
                        lambda value: palette[palette_index(value,lo,hi)], bytes.fromhex(background[1:]))
                    self._smooth_cache = self.color_cache
                vertex_rgb = self._vertex_rgb
            else:
                self._smooth_cache = self._vertex_rgb = None
            active_gpu.render(self._planar_surface,packed,width,height,((x0,y0,0),(x1,y1,0)),0,math.pi/2,
                              image_width/(x1-x0),((left+right)/2,(top+bottom)/2),bytes.fromhex(background[1:]),
                              shaded=False,vertex_rgb=vertex_rgb,clip=visible if end_x>start_x and end_y>start_y else (0,0,0,0))
            active_gpu.world_lines(((self._planar_surface.outlines if self.edges.get() and field_visible else (),grid_color,1),))
        if end_x > start_x and end_y > start_y:
            self.visible = visible
            solid = bytes.fromhex(background[1:])
            if active_gpu:
                pass
            elif self.raster:
                ppm, self.labels = self.raster.render(
                    end_x - start_x, end_y - start_y, image_width / (x1 - x0), image_height / (y1 - y0),
                    (left - start_x - x0 * image_width / (x1 - x0),
                     bottom - start_y + y0 * image_height / (y1 - y0)),
                    solid, colors, bytes.fromhex(grid_color[1:]) if self.edges.get() else None, pick=True,
                )
            elif fitted:
                self._draw_fitted(colors, grid_color)
            elif adaptive:
                pixels, outlines = self._adaptive_pixels(colors, solid)
            else:
                x_edges, y_edges, _ = self.grid.edges
                xs = [self._cell(x, left, image_width, x_edges) for x in range(start_x, end_x)]
                rows = {}
                pixels = []
                for y in range(start_y, end_y):
                    offset = self._cell(bottom - 1 - y, 0, image_height, y_edges) * nx
                    if offset not in rows:
                        rows[offset] = b"".join(colors[offset + x] for x in xs)
                    pixels.append(rows[offset])
                pixels = b"".join(pixels)
            if not active_gpu and (self.raster or not fitted):
                if not self.raster:
                    ppm = f"P6\n{end_x - start_x} {end_y - start_y}\n255\n".encode("ascii") + pixels
                self.image = tk.PhotoImage(data=ppm, format="PPM", master=canvas)
                canvas.create_image(start_x, start_y, image=self.image, anchor="nw", tags="field")
            if not active_gpu and adaptive and not self.raster:
                for outline in outlines:
                    canvas.create_line(*outline, fill=grid_color, tags="field")
            elif not active_gpu and not (fitted or adaptive) and self.edges.get() and image_width >= nx * 3 and image_height >= ny * 3:
                for x in x_edges[1:-1]:
                    px = left + image_width * (x - x0) / (x1 - x0)
                    if start_x < px < end_x:
                        canvas.create_line(px, start_y, px, end_y, fill=grid_color, tags="field")
                for y in y_edges[1:-1]:
                    py = bottom - image_height * (y - y0) / (y1 - y0)
                    if start_y < py < end_y:
                        canvas.create_line(start_x, py, end_x, py, fill=grid_color, tags="field")
            if self.streamlines.get():
                if not field_visible:
                    canvas.itemconfigure("field", state="hidden")
                sx, sy = image_width / (x1 - x0), image_height / (y1 - y0)
                for index, path in enumerate(self.stream_paths):
                    projected = [(left + (x - x0) * sx, bottom - (y - y0) * sy) for x, y in path]
                    for line in visible_runs(projected, visible):
                        coordinates = [coordinate for point in line for coordinate in point]
                        canvas.create_line(*coordinates, width=style.thickness+1, fill="#17251f", tags="field")
                        color = self.stream_colors[index] if self.stream_colors else style.line
                        canvas.create_line(*coordinates, width=style.thickness, fill=color, tags=("field", "streamline"))
                        if style.dots:
                            for px,py in line[::max(1,len(line)//10)]:
                                canvas.create_oval(px-3,py-3,px+3,py+3,fill=color,outline="#17251f",tags="field")
                        if self.stream_options[4]:
                            a, b = line[(len(line) - 1) // 2:][:2]
                            dx, dy = b[0] - a[0], b[1] - a[1]
                            extent = math.hypot(dx, dy)
                            if extent > 2:
                                x, y = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
                                canvas.create_line(x - dx / extent * 7, y - dy / extent * 7, x, y,
                                                   fill=color, arrow="last", arrowshape=(6, 7, 3), tags="field")
                if self.seed_pick:
                    canvas.create_text(18, height - 29, anchor="sw", fill=text,
                                       text=f"Clique para posicionar · faltam {self.seed_pick}", tags="field")
            if self.glyphs.get() and self.glyph_data:
                rows = ((left+(x-x0)*image_width/(x1-x0), bottom-(y-y0)*image_height/(y1-y0), u, -v, speed, value)
                        for x,y,u,v,speed,value in self.glyph_data)
                arrows(canvas, rows, style, visible, (palette, lo, hi, self.glyph_peak), active_gpu, text, self.glyph_mapping)
            positions = self.markers.get(self.time.get(), ())
            radius = max(3.5, self.volume.marker_radius * scale)
            for x, y, _ in positions:
                px = left + (x - x0) * image_width / (x1 - x0)
                py = bottom - (y - y0) * image_height / (y1 - y0)
                if start_x <= px < end_x and start_y <= py < end_y:
                    draw_particle(canvas, px, py, radius, style.particle)
            if style.axes:
                canvas.create_rectangle(*visible, outline=grid_color)
                canvas.create_text(start_x, end_y + 11, text=f"{x0 + (start_x - left) * (x1 - x0) / image_width:.4g}",
                                   anchor="n", fill=text)
                canvas.create_text(end_x, end_y + 11, text=f"{x0 + (end_x - left) * (x1 - x0) / image_width:.4g}",
                                   anchor="n", fill=text)
                canvas.create_text((start_x + end_x) / 2, end_y + 22, text="X (m)", fill=text)
                canvas.create_text(start_x - 4, start_y, text=f"{y1 - (start_y - top) * (y1 - y0) / image_height:.4g}",
                                   anchor="e", fill=text)
                canvas.create_text(start_x - 4, end_y, text=f"{y1 - (end_y - top) * (y1 - y0) / image_height:.4g}",
                                   anchor="e", fill=text)
                canvas.create_text(margin_left-34, (start_y + end_y) / 2, text="Y (m)", angle=90, fill=text)
        units = QUANTITIES[self.quantity.get()][1]
        field_scale = field_visible or (self.glyphs.get() and style.color_by == "Campo exibido")
        if field_scale or (self.streamlines.get() and self.stream_colors):
            if not field_scale:
                units, lo, hi = "Uxy (m/s)", 0., self.stream_color_scale
                palette = PALETTES[next(iter(PALETTES))]
            legend(canvas, style, palette, lo, hi, units, text)
        if field_scale and self.streamlines.get() and self.stream_colors and style.position != "Oculta":
            canvas.create_text(width-12, height-22, text=f"Linhas: Uxy 0–{self.stream_color_scale:.3g} m/s",
                               anchor="ne", fill=text)
        stamp = f"t = {self.time.get()} s" if self.transient else f"iteração {self.time.get()}"
        title = f"{self.quantity.get()} · {stamp}"
        if adaptive or fitted:
            title += f" · {self.grid.count} células"
        elif nz > 1:
            layer = int(self.layer.get()) - 1
            z = sum(self.grid.edges[2][layer:layer + 2]) / 2
            title += f" · corte XY em Z = {z:.5g} m"
        if style.title:
            canvas.create_text(18, 18, text=title, anchor="nw", fill=text, font=("Segoe UI", 11, "bold"))
        if self.stream_error or getattr(self, "glyph_error", ""):
            canvas.create_text(18, height - 10, text=self.stream_error or self.glyph_error, anchor="sw", fill=text, width=width - 36)

        if getattr(self,"_probe_text",None) and not getattr(canvas,"exporting",False):
            canvas.create_text(18,height-13,anchor="sw",fill=text,tags="cursor",text=self._probe_text)
        if active_gpu:active_gpu.present()

    def _set_volume_mode(self, enabled):
        self.volume_mode = enabled
        if not enabled and self.style_options.sampling == VOLUME:
            from dataclasses import replace
            self.style_options = replace(self.style_options,sampling=AREA)
        if enabled:
            if getattr(self.canvas,"gpu",None):self.canvas.gpu.hide()
            self.canvas.pack_forget()
            self.volume_bar.pack(fill="x")
            self.volume.pack(fill="both", expand=True)
            self.volume.orient("Iso")
        else:
            self.volume_bar.pack_forget()
            self.volume.pack_forget()
            self.canvas.pack(fill="both", expand=True)
        self._transport_state()

    def _cut_drag(self, value):
        if getattr(self, "volume_mode", False) and self.section_kind.get() != "Superfície":
            axis = "X" if self.section_kind.get() == "Linhas 3D" else self.section_kind.get()[-1]
            index = "XYZ".index(axis)
            low, high = self.grid.low[index], self.grid.high[index]
            self.volume_probe.set(f"{axis} = {low + (high-low) * float(value):.4g} m")

    def _volume_section_mode(self, _event=None):
        section = self.section_kind.get()
        self.cut.state(["disabled"] if section in ("Superfície", "Partículas") else ["!disabled"])
        if section.startswith("Corte"):
            if self.style_options.sampling == VOLUME:
                from dataclasses import replace
                self.style_options = replace(self.style_options,sampling=AREA)
            self.volume.orient({"X": "YZ", "Y": "XZ", "Z": "XY"}[section[-1]])
        self.redraw()

    def _render_volume(self):
        self.volume.dark = self.dark
        self.volume.style_options = self.style_options
        self.volume.glyph_data = ()
        self.volume.volume_cloud = False
        self.volume.glyph_notice = ""
        self.volume.markers = self.markers.get(self.time.get(), ()) if self.values else ()
        self.volume.markers_only = self.section_kind.get() == "Partículas" and bool(self.values)
        if not self.values:
            self.volume.surface = self.volume.legend = None
            self.volume.polylines = ()
            self.volume.caption = self.error
            self.volume.schedule()
            return
        mode = self.section_kind.get()
        key = mode, round(self.cut.get(), 4)
        if self.volume.markers_only:
            self.volume.surface = self.volume.legend = None
            self.volume.polylines = ()
            self.volume_mesh_key = None
            self.volume_trace_key = None
            self.volume.caption = f"{len(self.volume.markers)} partículas · t = {self.time.get()} s · símbolos ampliados"
            self.volume.schedule()
            return
        if mode == "Linhas 3D":
            trace_key = self.time.get(), key[1]
            if self.volume_trace_key != trace_key:
                vectors = read_data(self, "Lendo velocidade", self.fields.read, trace_key[0],'U','vector',self.grid.count,vectors=True)
                self.volume.polylines = read_data(self, "Traçando linhas 3D", self.grid.streamlines, vectors, key[1], self.periodic_planes)
                self.volume_trace_key = trace_key
            self.volume.surface = self.volume.legend = None
            self.volume_mesh_key = None
            self.volume.caption = (f"Linhas 3D · {self.time.get()} · sementes em um plano X"
                                   if self.volume.polylines else "Sem linhas nesta posição ou instante")
            self.volume.schedule()
            return
        self.volume.polylines = ()
        self.volume_trace_key = None
        if self.volume_mesh_key != key:
            self.volume.surface = (self.volume_surface if mode == "Superfície" else
                                   read_data(self, "Preparando corte", self.grid.slice, "XYZ".index(mode[-1]), key[1]))
            self.volume_mesh_key = key
        palette = PALETTES[self.colormap.get()]
        if self.color_cache is None or self.color_cache[0] != self.colormap.get():
            lo, hi = self.style_options.limits(self.values)
            colors = b"".join(palette[palette_index(value, lo, hi)]
                              for value in self.values)
            self.color_cache = self.colormap.get(), lo, hi, colors
        _, lo, hi, self.volume.colors = self.color_cache
        if self.glyphs.get():
            cloud = mode == "Superfície" and self.style_options.sampling == VOLUME
            if mode.startswith("Corte") or cloud:
                try:
                    vectors = self._vectors()
                    surface = self.volume.surface
                    style = self.style_options
                    sample_key = (style.sampling,style.stride,style.count,style.seed)
                    key = (id(surface), id(vectors), id(self.values), sample_key,style.color_by,style.length_by)
                    if getattr(self, "_cut_glyph_key", None) != key or self._cut_surface is not surface:
                        if getattr(self,"_sample_grid",None) is not surface or self._sample_key != sample_key:
                            self._sample_sites = read_data(self, "Preparando vetores", lambda *a: tuple(spatial_samples(*a)), self.grid,surface,style)
                            self._sample_key = sample_key
                            self._sample_grid = surface
                        rows,self.volume.glyph_mapping = self._glyph_samples(vectors)
                        self._cut_surface = surface
                        self._cut_rows = rows
                        self._cut_glyph_key = key
                        self.volume.glyph_peak = max((r[2] for r in rows), default=0.)
                    self.volume.glyph_data = self._cut_rows
                    self.volume.volume_cloud = cloud
                    if not self._cut_rows:
                        self.volume.glyph_notice = "Nenhum vetor encontrado nesta região."
                except (OSError, ValueError) as error:
                    self.volume.glyph_notice = f"Vetores indisponíveis: {error}"
            else:
                self.volume.glyph_notice = "Selecione um corte para ver os vetores."
        self.volume.wire = self.edges.get()
        self.volume.shaded = mode == "Superfície" and self.volume_light.get()
        self.volume.legend = palette, lo, hi, QUANTITIES[self.quantity.get()][1]
        if self.volume.volume_cloud:
            mode = f"Volume · {len(self.volume.glyph_data)} amostras"
        self.volume.caption = f"{self.quantity.get()} · {self.time.get()} · {mode}"
        if self.volume.markers:
            self.volume.caption += f"\n{len(self.volume.markers)} partículas · símbolos ampliados quando necessário"
        self.volume.schedule()

    def _probe_volume(self, index):
        if self.values and 0 <= index < len(self.values):
            self.volume_probe.set(f"Célula {index + 1} · {self.values[index]:.5g}")

    def _draw_fitted(self, colors, grid_color):
        left, top, right, bottom = self.bounds
        x0, y0, _ = self.grid.low
        x1, y1, _ = self.grid.high
        sx, sy = (right - left) / (x1 - x0), (bottom - top) / (y1 - y0)
        outline = grid_color if self.edges.get() else ""
        for index, (polygon, shade) in enumerate(zip(self.grid.polygons, colors)):
            projected = [(left + sx * (x - x0), bottom - sy * (y - y0)) for x, y in polygon]
            visible = clip_polygon(projected, self.visible)
            if len(visible) >= 3:
                self.canvas.create_polygon(*(coordinate for vertex in visible for coordinate in vertex),
                                           fill="#" + shade.hex(), outline=outline, tags=(f"cell-{index}", "field"))

    def _adaptive_pixels(self, colors, background):
        left, top, right, bottom = self.bounds
        xa, ya, xb, yb = self.visible
        x0, y0, _ = self.grid.low
        x1, y1, _ = self.grid.high
        sx, sy = (right - left) / (x1 - x0), (bottom - top) / (y1 - y0)
        width = xb - xa
        raster = bytearray(background * (width * (yb - ya)))
        outlines = []
        edges = self.edges.get()
        for (a, b, c, d), shade in zip(self.grid.rectangles, colors):
            l, r = round(left + sx * (a - x0)), round(left + sx * (c - x0))
            t, e = round(bottom - sy * (d - y0)), round(bottom - sy * (b - y0))
            i, j, k, m = max(l, xa), max(t, ya), min(r, xb), min(e, yb)
            if i >= k or j >= m:
                continue
            band = shade * (k - i)
            for row in range(j - ya, m - ya):
                start = (row * width + i - xa) * 3
                raster[start:start + len(band)] = band
            if edges and r - l >= 3 and e - t >= 3:
                if xa <= l < xb:
                    outlines.append((l, j, l, m))
                if ya <= t < yb:
                    outlines.append((i, t, k, t))
                if xa <= r < xb:
                    outlines.append((r, j, r, m))
                if ya <= e < yb:
                    outlines.append((i, e, k, e))
        return raster, outlines

    def _leave_cursor(self,_event=None):
        self._probe_text=None
        self.canvas.delete("cursor")
        if getattr(self.canvas,"gpu",None):self._schedule_redraw()

    def read_cursor(self, event):
        canvas = self.canvas
        self._probe_text=None
        canvas.delete("cursor")
        if getattr(canvas,"gpu",None):self._schedule_redraw()
        if not self.visible:
            return
        start_x, start_y, end_x, end_y = self.visible
        if not (start_x <= event.x < end_x and start_y <= event.y < end_y):
            return
        left, top, right, bottom = self.bounds
        if not (left <= event.x < right and top <= event.y < bottom):
            return
        if isinstance(self.grid, (PlanarMesh, FittedMesh)):
            x0, y0, _ = self.grid.low
            x1, y1, _ = self.grid.high
            point_x = x0 + (event.x - left) * (x1 - x0) / (right - left)
            point_y = y1 - (event.y - top) * (y1 - y0) / (bottom - top)
            gpu=getattr(canvas,"gpu",None)
            if gpu and gpu.visible:
                label=gpu.pick(event.x,event.y)
                index=label if 0<=label<len(self.values) else None
            elif self.labels is not None:
                label = self.labels[(event.y - start_y) * (end_x - start_x) + event.x - start_x]
                index = label - 1 if label else None
            elif isinstance(self.grid, FittedMesh):
                hits = canvas.find_overlapping(event.x, event.y, event.x + 1, event.y + 1)
                index = next((int(tag[5:]) for item in reversed(hits) for tag in canvas.gettags(item)
                              if tag.startswith("cell-")), None)
            else:
                index = next((i for i, (a, b, c, d) in enumerate(self.grid.rectangles)
                              if a <= point_x < c and b <= point_y <= d), None)
            cell = f"Célula {index + 1}" if index is not None else ""
            value = self.values[index] if index is not None else None
        else:
            nx, _, _ = self.grid.shape
            x_edges, y_edges, _ = self.grid.edges
            x = self._cell(event.x, left, right - left, x_edges)
            y = self._cell(bottom - 1 - event.y, 0, bottom - top, y_edges)
            point_x = sum(x_edges[x:x+2]) / 2
            point_y = sum(y_edges[y:y+2]) / 2
            cell = f"Célula ({x + 1}, {y + 1})"
            value = self.values[y * nx + x]
        quantity, unit = QUANTITIES[self.quantity.get()]
        description = "Sólido interno" if value is None else f"{quantity} {value:.6g} {unit}"
        self._probe_text=f"{cell}   X {point_x:.4g} m   Y {point_y:.4g} m   {description}"
        canvas.create_text(18, canvas.winfo_height() - 13, anchor="sw", fill=THEMES[self.dark][1], tags="cursor",
                           text=self._probe_text)
        if getattr(canvas,"gpu",None):self._schedule_redraw()

    @staticmethod
    def _cell(pixel, origin, extent, edges):
        coordinate = edges[0] + (pixel - origin) * (edges[-1] - edges[0]) / extent
        return max(0, min(len(edges) - 2, bisect_right(edges, coordinate) - 1))


def clip_polygon(polygon, bounds):
    for axis, wall, sign in ((0, bounds[0], 1), (1, bounds[1], 1), (0, bounds[2], -1), (1, bounds[3], -1)):
        if not polygon:
            break
        clipped = []
        for a, b in zip(polygon[-1:] + polygon[:-1], polygon):
            a_inside = sign * (a[axis] - wall) >= 0
            b_inside = sign * (b[axis] - wall) >= 0
            if a_inside != b_inside:
                fraction = (wall - a[axis]) / (b[axis] - a[axis])
                clipped.append(tuple(x + fraction * (y - x) for x, y in zip(a, b)))
            if b_inside:
                clipped.append(b)
        polygon = clipped
    return polygon
