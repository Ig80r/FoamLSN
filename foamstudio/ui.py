"""Desktop shell for creating, meshing, and simulating projects."""

import json
import base64
import math
import os
import queue
import shutil
import subprocess
import sys
import threading
from .frontend import widgets as tk, QT
from .loading import read_data, Loading
from .flow_models import FLOW_CATALOG, availability
from .flow_model_ui import FlowModelPicker,show_model_help
from .case_fields import CaseFields
from copy import copy, deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from .frontend import filedialog, messagebox, simpledialog, ttk

from . import __version__
from .analysis_views import FieldViewer, ResidualPlot, SOLVER_GRAPHS
from .assembly_ui import AssemblyEditor
from .backend import Cancelled
from .boundary_view import COLORS as BOUNDARY_COLORS, BoundaryView
from .cfdem import dem_samples, paraview_case, particle_positions, particle_trajectory
from .cfdem_project import latest_coupled_result, run_coupled_project, validate_coupled_project
from .cfdem_sizing import COUPLING_LABELS, coupling_regime, dem_sizing
from .cfdem_ui import CfdemPanel
from .particle_editor import ParticleEditor
from .frontend import ScrollForm, SectionTabs
from .gravity_ui import GravityPanel
from .domain_edit import apply_profile, combine_domain, domain_profile, with_boundaries
from .exchange import export_geometry, export_mesh_stl
from .exports import EXPORT_FORMATS, export_coupled_result, export_result, restore_bundle, save_bundle
from .field_data import field_times, processor_results
from .fluid_tools import panel_for, select_fluid, select_rheology, suggest_mesh
from .fluids import RHEOLOGY
from .gmsh_import import is_msh22, load_project
from .geometry import (
    LINEAR_KINDS, PLANAR_KINDS, PRIMITIVES, ROLE_LABELS, VOLUME_KINDS, BoundaryRoles, Profile, Solid,
)
from .history import GEOMETRY_FIELDS, GeometryUndo, undoable
from .geometry_script import INSERTION_TEMPLATE, PARTICLE_TEMPLATE, TEMPLATE, run_geometry_script, run_particle_script
from .mesh import latest_report, run_mesh
from .mesh_inspection import obstacle_boundaries, outer_patches
from .periodic import translated_pair
from .periodic_geometry import box_axes, canonical_solid, validate_solid
from .paths import PathDraft, flatten
from .project import (ADAPTIVE_METHODS, BODY_FITTED_ADAPTIVE_METHODS, FLOW_MODELS, GMSH_ALGORITHMS, MESH_METHODS,
                      RECONSTRUCTION_MODES, Box, DemSettings, Flow, Project, Resolution, RefinementRegion,
                      MESH_PRESETS, mesh_backend, mesh_choice, mesh_methods, write_json)
from .simulation import latest_simulation, run_simulation, simulation_boundary_specs
from .snappy import snappy_case_project
from .solution_results import SolverHistory, load_solver_history
from .viewport import Viewport
from .volume_view import VolumeMesh, VolumeView
from .planar import boolean
from .surfaces import section


def set_windows_window_icon(root, path):
    import ctypes

    user = ctypes.windll.user32
    load_icon = user.LoadImageW
    load_icon.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint,
                          ctypes.c_int, ctypes.c_int, ctypes.c_uint)
    load_icon.restype = ctypes.c_void_p
    send = user.SendMessageW
    send.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)
    send.restype = ctypes.c_ssize_t
    destroy = user.DestroyIcon
    destroy.argtypes = (ctypes.c_void_p,)
    destroy.restype = ctypes.c_int
    icons = {}

    def apply(event):
        if event.widget is not root:
            return
        window = int(str(root.wm_frame()), 0)
        for kind, width, height in ((0, 49, 50), (1, 11, 12)):
            if kind not in icons:
                icon = load_icon(None, str(path), 1, user.GetSystemMetrics(width),
                                 user.GetSystemMetrics(height), 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
                if icon:
                    icons[kind] = icon
            if kind in icons:
                send(window, 0x0080, kind, icons[kind])  # WM_SETICON

    def release(event):
        if event.widget is root:
            for icon in icons.values():
                destroy(icon)
            icons.clear()

    root.bind("<Map>", apply, add="+")
    root.bind("<Destroy>", release, add="+")


def _geometry_context(asset, workspace, cad_mesh):
    data=base64.b64decode(asset['data'])
    if is_msh22(data):
        from collections import Counter
        from .gmsh_import import read_msh,mesh_parts
        with TemporaryDirectory(dir=workspace,prefix='.foamstudio-contour-') as folder:
            path=Path(folder)/'source.msh';path.write_bytes(data)
            points,cells,_=mesh_parts(read_msh(path,asset['scale']),2)
        counts=Counter(tuple(sorted((a,b))) for _,vertices in cells for a,b in zip(vertices,vertices[1:]+vertices[:1]))
        edges=tuple(((*points[a][:2],0),(*points[b][:2],0)) for (a,b),count in counts.items() if count==1)
        bounds=(min(p[0] for p in points),min(p[1] for p in points),max(p[0] for p in points),max(p[1] for p in points))
        return edges, bounds
    elif cad_mesh:
        mesh=cad_mesh;edges=set()
        for span in mesh.patches.values():
            for face in (mesh.faces[i] for i in span):
                if max(mesh.points[i][2] for i in face)-min(mesh.points[i][2] for i in face)<1e-10:continue
                for a,b in zip(face,face[1:]+face[:1]):edges.add(tuple(sorted((mesh.points[a],mesh.points[b]))))
        edges=tuple(edges)
        bounds=(*mesh.low[:2],*mesh.high[:2])
        return edges, bounds


class Studio(GeometryUndo):
    def __init__(self, root, backend, workspace=None, *, cfdem_profile=""):
        self.root = root
        self._init_undo()
        self._drag_before=None
        self._field_before=None
        self.backend = backend
        self.workspace = workspace or Path(__file__).resolve().parents[1] / "workspace"
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.preferences = self.workspace / "preferences.json"
        self.settings = {}
        if self.preferences.exists():
            try:
                settings = json.loads(self.preferences.read_text(encoding="utf-8"))
                if isinstance(settings, dict):
                    self.settings = settings
            except (OSError, ValueError):
                pass
        if cfdem_profile and not self.settings.get("cfdem_profile"):
            self.settings["cfdem_profile"] = cfdem_profile
        self.dark = self.settings.get("theme", "dark") == "dark"
        self.path = None
        self.dem_settings = None
        self.coupled_result = None
        self.dem_trajectory = {}
        self.case = None
        self.worker = None
        self.cancel = threading.Event()
        self.stop = threading.Event()
        self.events = queue.Queue()
        self.status = tk.StringVar(value="Abra ou crie um projeto")
        self.form = {}
        self.field_rows = {}
        self.solids = ()
        self.refinement_regions = ()
        self.parts = ()
        self.volume_roles = ()
        self.patch_pairs = ()
        self.external = None
        self.rheology, self.rheology_coeffs = "Newtonian", ()
        self.profile = None
        self.draw_mode = None
        self.boundary_roles = BoundaryRoles()
        self.solver_history = SolverHistory()
        self.run_tolerance = None
        self.run_courant = None
        self.root.title(f"FoamLSN {__version__}")
        assets = Path(__file__).with_name("assets")
        self.brand_icon = tk.PhotoImage(master=root, file=assets / "mark.png")
        if not QT:
            self.root.iconphoto(True, self.brand_icon)
        if sys.platform == "win32" and not QT:
            set_windows_window_icon(self.root, assets / "icon.ico")
        self.root.geometry("1320x860")
        self.root.minsize(1000, 735)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self._build()
        self.set_theme()
        self._refresh_recent()
        self._set_project_controls()
        self.root.after(70, self._poll)

    def _capture_undo(self):
        attrs={key:deepcopy(getattr(self,key,None)) for key in
               ("solids","refinement_regions","parts","profile","volume_roles","patch_pairs","external","boundary_roles","_legacy_mesh_method")}
        fields={key:var.get() for key,(var,_) in getattr(self,"form",{}).items() if key in GEOMETRY_FIELDS}
        quads=self.gmsh_quads.get() if hasattr(self,"gmsh_quads") else False
        return attrs,fields,quads

    def _restore_undo(self,state):
        attrs,fields,quads=state
        for key,value in attrs.items():setattr(self,key,deepcopy(value))
        self.viewport.transform=None
        self._cancel_periodic_pick()
        for key,value in fields.items():self.form[key][0].set(value)
        self.gmsh_quads.set(quads)
        self._show_solids(0 if self.solids else None)
        self._schedule_preview()

    def _undo_changed(self):
        if hasattr(self,"menus") and "Editar" in self.menus:
            self.menus["Editar"].entryconfigure("Desfazer geometria",
                state="normal" if self.undo_history.states and self.path and not self.worker else "disabled")

    def _begin_geometry_field(self,_event=None):
        if self.path and not self._undo_restoring and self._field_before is None:
            self._field_before=self._capture_undo()

    def _finish_geometry_field(self,_event=None):
        if self._field_before is not None and not self._undo_restoring:
            self.undo_history.record(self._field_before,self._capture_undo())
            self._field_before=None
            self._undo_changed()

    def undo_geometry(self,_event=None):
        if self.mode not in ("cfd", "cfdem") or self.worker or not self.path:return "break"
        if self.draw_mode:
            self.viewport._draft_command("undo")
            return "break"
        focused=self.root.focus_get()
        if isinstance(focused,tk.Text):return None
        if self._drag_before is not None:self._finish_solid_drag()
        self._finish_geometry_field()
        if self._undo_last():self.status.set("Alteração de geometria desfeita · Ctrl+Z")
        else:self.status.set("Nada para desfazer.")
        return "break"

    def _build(self):
        header = ttk.Frame(self.root, padding=(16, 7), style="Header.TFrame")
        header.pack(fill="x")
        self.brand_mark = self.brand_icon.subsample(2, 2)
        ttk.Label(header, image=self.brand_mark, style="Status.TLabel").pack(side="left", padx=(0, 5))
        ttk.Label(header, text="FoamLSN", style="Brand.TLabel").pack(side="left", padx=(0, 19))
        self.home_button = ttk.Button(header, text="Início", command=lambda: self._switch_mode("home"))
        self.home_button.pack(side="left", padx=(0, 9))
        self.cfd_menu_bar = ttk.Frame(header, style="Header.TFrame")
        self._build_menus(self.cfd_menu_bar)
        self.project_title = tk.StringVar(value="Nenhum projeto aberto")
        self.project_header = ttk.Label(header, textvariable=self.project_title, style="Status.TLabel", anchor="e")

        self.mode_pages = ttk.Frame(self.root)
        self.mode_pages.pack(fill="both", expand=True)
        self.work_area = ttk.Panedwindow(self.mode_pages, orient="vertical", style="Console.TPanedwindow")
        main = ttk.Frame(self.work_area)
        self.work_area.add(main, weight=6)
        rail = ttk.Frame(main, padding=(14, 19), style="Header.TFrame")
        rail.pack(side="left", fill="y")
        ttk.Label(rail, text="ETAPAS DO CASO", style="RailCaption.TLabel").pack(anchor="w", pady=(0, 14))
        workspace = ttk.Frame(main, padding=(22, 12, 20, 8))
        workspace.pack(fill="both", expand=True)
        self.stage_title = tk.StringVar(value="Geometria")
        ttk.Label(workspace, textvariable=self.stage_title, style="Page.TLabel").pack(anchor="w", pady=(0, 10))
        self.style.layout("Workspace.TNotebook.Tab", [])
        self.tabs = ttk.Notebook(workspace, style="Workspace.TNotebook")
        self.tabs.pack(fill="both", expand=True)
        self.geometry = self._stage("Geometria")
        self.quality = self._stage("Malha")
        self.physics = self._stage("Física")
        self.simulation = self._stage("Solver")
        self.results = self._stage("Resultados")
        self.navigation = {}
        for pane, icon in zip((self.geometry, self.quality, self.physics, self.simulation, self.results),
                              ("◇", "▦", "⇄", "▷", "▥")):
            label = self.tabs.tab(pane, "text")
            button = ttk.Button(rail, text=f"{icon}   {label}", style="Rail.TButton", width=14,
                                command=lambda target=pane: self.tabs.select(target))
            button.pack(fill="x", pady=(0, 6))
            self.navigation[str(pane)] = button
        self.console_panel = ttk.Frame(self.work_area)
        self.console_handle = tk.Canvas(self.console_panel, height=23, highlightthickness=0,
                                        borderwidth=0, cursor="sb_v_double_arrow", takefocus=True)
        self.console_handle.pack(fill="x")
        self.console_handle.bind("<Configure>", self._paint_console_handle)
        self.console_handle.bind("<ButtonPress-1>", self._begin_console_resize)
        self.console_handle.bind("<B1-Motion>", self._resize_console)
        self.console_handle.bind("<Up>", lambda _: self._place_console(self.work_area.sashpos(0) - 24))
        self.console_handle.bind("<Down>", lambda _: self._place_console(self.work_area.sashpos(0) + 24))
        self.console_height = 154
        self.work_area.add(self.console_panel, weight=0)
        self.root.after_idle(lambda: self._place_console(self.work_area.winfo_height() - self.console_height))
        self.console = self._text(self.console_panel)
        self._build_geometry()
        self._build_mesh()
        self._build_physics()
        self._build_solver()
        self._build_results()
        self.tabs.bind("<<NotebookTabChanged>>", self._stage_changed)
        self.home = self._build_home()
        self.cfdem_panel = CfdemPanel(self.mode_pages, self)
        self.mode = None

        footer = ttk.Frame(self.root, padding=(20, 6), style="Header.TFrame")
        footer.pack(fill="x", side="bottom", before=self.mode_pages)
        self.progress = ttk.Progressbar(footer, mode="indeterminate", length=120)
        self.progress.pack(side="right")
        self.loading = Loading(footer, self.progress)
        ttk.Label(footer, textvariable=self.status, style="Status.TLabel").pack(side="left")
        self._show_report(None)
        self._show_solution(None)
        self._switch_mode("home")

    def _build_home(self):
        home = ttk.Frame(self.mode_pages, padding=(36, 32))
        ttk.Label(home, text="Tipo de simulação", style="Page.TLabel").pack(anchor="w", pady=(0, 22))
        choices = ttk.Frame(home)
        choices.pack(fill="x")
        choices.columnconfigure((0, 1), weight=1, uniform="simulation-type")
        for column, (mode, title, detail) in enumerate((
            ("cfd", "CFD", "Escoamento em 2D ou 3D com OpenFOAM."),
            ("cfdem", "CFD–DEM", "Escoamento acoplado a partículas com CFDEM e LIGGGHTS."),
        )):
            card = ttk.Frame(choices, style="Metric.TFrame", padding=20)
            card.grid(row=0, column=column, sticky="nsew", padx=(0, 12) if column == 0 else (12, 0))
            ttk.Label(card, text=title, style="MetricValue.TLabel").pack(anchor="w")
            ttk.Label(card, text=detail, style="MetricCaption.TLabel", wraplength=360).pack(anchor="w", pady=(5, 18))
            ttk.Button(card, text=f"Entrar em {title}", style="Accent.TButton",
                       command=lambda target=mode: self._switch_mode(target)).pack(anchor="w")
        return home

    def _switch_mode(self, mode):
        if self.worker or self.mode == mode:
            return
        pages = {"home": self.home, "cfd": self.work_area, "cfdem": self.work_area, "demo": self.cfdem_panel}
        if self.mode is not None:
            pages[self.mode].pack_forget()
        self.mode = mode
        pages[mode].pack(fill="both", expand=True)
        if mode in ("cfd", "cfdem"):
            self.cfd_menu_bar.pack(side="left")
            self.project_header.pack(side="right")
            self.root.after_idle(lambda: self._place_console(self.work_area.winfo_height() - self.console_height))
            self.root.title(f"{self.project_title.get()} — FoamLSN {__version__}" if self.path else f"FoamLSN {__version__}")
            label = "CFD–DEM" if mode == "cfdem" else "CFD"
            self.status.set(f"{label} · {self.path.name}" if self.path else f"Abra ou crie um projeto {label}")
            self._set_project_controls()
            self._schedule_preview()
        else:
            self.cfd_menu_bar.pack_forget()
            self.project_header.pack_forget()
            self.root.title(f"FoamLSN {__version__}")
            self.status.set("Escolha o tipo de simulação" if mode == "home" else "CFD–DEM · OpenFOAM 6 e LIGGGHTS")
        self.home_button.configure(state="disabled" if mode == "home" else "normal")

    def _build_menus(self, header):
        self.menus = {}
        for label in ("Arquivo", "Editar", "Scripts", "Exibir", "Ajuda"):
            button = ttk.Menubutton(header, text=label, style="Menu.TMenubutton", takefocus=True)
            menu = tk.Menu(button, tearoff=False)
            button.configure(menu=menu)
            button.pack(side="left", padx=(0, 4))
            self.menus[label] = menu
        files = self.menus["Arquivo"]
        for label, command, key in (("Novo projeto…", self.new, "n"), ("Abrir…", self.open, "o"),
                                    ("Salvar", self.save, "s")):
            files.add_command(label=label, command=command, accelerator=f"Ctrl+{key.upper()}")
            self.root.bind(f"<Control-{key}>", lambda _, action=command: self._file_shortcut(action))
        files.add_command(label="Salvar projeto ZIP…", command=self.bundle_project)
        files.add_command(label="Importar Gmsh / CAD / STL…", command=self.import_gmsh)
        files.add_command(label="Exportar geometria / malha…", command=self.export_geometry_dialog)
        files.add_command(label="Exportar resultados…", command=self._result_export_dialog)
        files.add_separator()
        files.add_command(label="Sair", command=self.close)
        edit = self.menus["Editar"]
        edit.add_command(label="Desfazer geometria",command=self.undo_geometry,accelerator="Ctrl+Z",state="disabled")
        self.root.bind("<Control-z>",self.undo_geometry)
        edit.add_command(label="Editar sólido selecionado…", command=self.edit_solid)
        edit.add_command(label="Girar objeto 2D…", command=self.rotate_solid, accelerator="Ctrl+R")
        self.root.bind("<Control-r>", lambda _: self._file_shortcut(self.rotate_solid))
        edit.add_command(label="Remover sólido selecionado", command=self.remove_solid)
        edit.add_command(label="Condições de contorno…", command=self.edit_faces)
        scripts = self.menus["Scripts"]
        scripts.add_command(label="Salvar modelo Python…", command=self.save_script_template)
        scripts.add_command(label="Executar script de geometria…", command=self.apply_geometry_script)
        scripts.add_command(label="Salvar exemplo de posições DEM", command=self._save_particle_template)
        scripts.add_command(label="Executar script de partículas", command=self._apply_particle_script)
        view = self.menus["Exibir"]
        view.add_command(label="Mostrar ou ocultar console", command=self.toggle_console)
        view.add_command(label="Alternar tema claro/escuro", command=self.toggle_theme)
        self.menus["Ajuda"].add_command(label="Guia dos modelos", command=self._model_guide)
        self.menus["Ajuda"].add_command(label="Diagnóstico do OpenFOAM", command=self.diagnose)
        self.menus["Ajuda"].add_command(label="Diagnóstico da visualização", command=self.visualization_diagnostic)
        self.menus["Ajuda"].add_command(label="Ensaios CFD–DEM", command=lambda: self._switch_mode("demo"))

    def _file_shortcut(self, action):
        if self.mode in ("cfd", "cfdem") and self.worker is None and (action != self.save or self.path is not None):
            action()
        return "break"

    def _stage(self, title):
        page = ttk.Frame(self.tabs)
        self.tabs.add(page, text=title)
        return page

    def _settings(self, stage):
        side = ttk.Frame(stage, padding=(0, 0, 16, 0))
        side.pack(side="left", fill="y")
        return side

    def show_console(self):
        if str(self.console_panel) not in self.work_area.panes():
            self.work_area.add(self.console_panel, weight=0)
            if not QT:
                self.work_area.update_idletasks()
            self._place_console(self.work_area.winfo_height() - self.console_height)

    def toggle_console(self):
        if str(self.console_panel) in self.work_area.panes():
            self.console_height = self.work_area.winfo_height() - self.work_area.sashpos(0)
            self.work_area.forget(self.console_panel)
        else:
            self.show_console()

    def _paint_console_handle(self, _event=None):
        bar = self.console_handle
        bar.delete("all")
        width = bar.winfo_width()
        color = "#82BD91" if self.dark else "#3D8050"
        bar.create_text(15, 12, text="Console · OpenFOAM", anchor="w", fill=color, font=("Segoe UI", 9))
        for y in (9, 14):
            bar.create_line(width / 2 - 15, y, width / 2 + 15, y, fill=color, width=2)

    def _begin_console_resize(self, event):
        self.console_handle.focus_set()
        self.console_drag = self.work_area.sashpos(0) - event.y_root

    def _resize_console(self, event):
        self._place_console(event.y_root + self.console_drag)

    def _place_console(self, position):
        height = self.work_area.winfo_height()
        if height >= 275 and len(self.work_area.panes()) == 2:
            self.work_area.sashpos(0, max(190, min(height - 85, position)))

    def _size_geometry_panel(self, width):
        # Keep space for the drawing and its toolbar on smaller windows.
        limit = max(280, self.geometry.winfo_width() - 470)
        width = max(280, min(width, limit))
        canvas = self.geometry_form.canvas
        if int(canvas["width"]) != width:
            canvas.configure(width=width)
        return width

    def _drag_geometry_panel(self, event):
        width = event.x_root - self._geometry_drag_offset
        self._geometry_width = self._size_geometry_panel(width)

    def _save_geometry_width(self, _event):
        if self.settings.get("geometry_panel_width") != self._geometry_width:
            self.settings["geometry_panel_width"] = self._geometry_width
            self._persist_settings()

    def _begin_geometry_resize(self, event):
        self._geometry_drag_offset = event.x_root - self.geometry_form.canvas.winfo_width()

    def _build_geometry(self):
        host = ttk.Frame(self.geometry)
        host.pack(side="left", fill="y")
        saved = self.settings.get("geometry_panel_width")
        self._geometry_width = saved if isinstance(saved, int) and saved >= 280 else 300
        self.geometry_form = ScrollForm(host, width=300)
        self.geometry.bind("<Configure>", lambda _: self._size_geometry_panel(self._geometry_width), add="+")
        handle = self.geometry_handle = ttk.Label(self.geometry, text="↔", anchor="center",
                                                 width=2, cursor="sb_h_double_arrow", style="Muted.TLabel")
        handle.pack(side="left", fill="y", padx=3)
        handle.bind("<ButtonPress-1>", self._begin_geometry_resize)
        handle.bind("<B1-Motion>", self._drag_geometry_panel)
        handle.bind("<ButtonRelease-1>", self._save_geometry_width)
        self.geometry_form.pack(fill='both',expand=True)
        side=self.geometry_form.body
        ttk.Label(side, text="PROJETO", style="Section.TLabel").pack(anchor="w", pady=(0, 9))
        self.recent = ttk.Combobox(side, state="readonly", width=29)
        self.recent.pack(fill="x", pady=(0, 17))
        self.recent.bind("<<ComboboxSelected>>", self._open_recent)
        self._field(side, "name", "Nome")
        self._field(side, "mode", "Dimensão", ("2D", "3D"))
        ttk.Label(side, text="GEOMETRIA  ·  METROS", style="Section.TLabel").pack(anchor="w", pady=(16, 7))
        for key, label in (("length", "Comprimento X"), ("height", "Altura Y"), ("depth", "Espessura Z")):
            self._field(side, key, label)
        ttk.Label(side, text="OBSTÁCULOS SÓLIDOS", style="Section.TLabel").pack(anchor="w", pady=(9, 5))
        self.solid_list = tk.Listbox(side, height=4, exportselection=False, activestyle="none",
                                     borderwidth=0, highlightthickness=0, selectmode="extended")
        self.solid_list.pack(fill="x", pady=(0, 6))
        self.solid_list.bind("<<ListboxSelect>>", self._select_solid)
        self.solid_list.bind("<Double-Button-1>", lambda _: self.edit_solid())
        primitives = ttk.Frame(side)
        primitives.pack(fill="x")
        self.primitive = tk.StringVar(value="Círculo")
        self.primitive_picker = ttk.Combobox(primitives, width=15, textvariable=self.primitive, state="readonly")
        self.primitive_picker.pack(side="left", fill="x", expand=True)
        self.add_solid_button = ttk.Button(primitives, text="Adicionar", command=self.add_solid)
        self.add_solid_button.pack(side="left", padx=(5, 0))
        actions = ttk.Frame(side)
        actions.pack(fill="x", pady=(5, 0))
        self.edit_solid_button = ttk.Button(actions, text="Editar", command=self.edit_solid)
        self.edit_solid_button.pack(side="left", fill="x", expand=True)
        self.remove_solid_button = ttk.Button(actions, text="Remover", command=self.remove_solid)
        self.remove_solid_button.pack(side="left", fill="x", expand=True, padx=(5, 0))
        ttk.Label(side,text="REGIÕES DE REFINAMENTO",style="Section.TLabel").pack(anchor="w",pady=(14,5))
        self.region_list=tk.Listbox(side,height=3,exportselection=False,borderwidth=0,highlightthickness=0)
        self.region_list.pack(fill="x",pady=(0,5))
        self.region_list.bind('<<ListboxSelect>>',self._select_region)
        self.region_list.bind('<Double-Button-1>',lambda _:self.edit_region())
        tools=ttk.Frame(side);tools.pack(fill="x")
        self.region_kind=tk.StringVar(value='Retângulo')
        self.region_picker=ttk.Combobox(tools,textvariable=self.region_kind,values=('Retângulo','Círculo','Elipse'),state='readonly',width=13)
        self.region_picker.pack(side='left',fill='x',expand=True)
        self.add_region_button=ttk.Button(tools,text='Adicionar refino',command=self.add_region)
        self.add_region_button.pack(side='left',padx=(5,0))
        region_actions=ttk.Frame(side);region_actions.pack(fill='x',pady=5)
        self.edit_region_button=ttk.Button(region_actions,text='Editar região',command=self.edit_region)
        self.edit_region_button.pack(side='left',fill='x',expand=True)
        self.remove_region_button=ttk.Button(region_actions,text='Remover região',command=self.remove_region)
        self.remove_region_button.pack(side='left',fill='x',expand=True,padx=(5,0))
        ttk.Label(side,text='Vermelho: refina o fluido, sem criar um obstáculo.',wraplength=270,style='Muted.TLabel').pack(anchor='w')
        self.geometry_error = tk.StringVar()
        ttk.Label(side, textvariable=self.geometry_error, wraplength=230).pack(anchor="w", pady=(7, 0))
        graphics = ttk.Frame(self.geometry)
        graphics.pack(fill="both", expand=True)
        self.viewport = Viewport(graphics, show_grid=False, on_select=self._pick_solid,
                                 on_transform=self._transform_solid, on_release=self._finish_solid_drag)
        bar = ttk.Frame(graphics)
        bar.pack(fill="x", pady=(0, 7))
        ttk.Button(bar, text="Enquadrar", command=self.viewport.fit).pack(side="right")
        ttk.Button(bar, text="Exportar GEO / MSH / STL", command=self.export_geometry_dialog).pack(side="left")
        display_mode = tk.StringVar(value="Sombreado")
        display_modes = {"Sombreado": "shaded", "Com arestas": "edges", "Aramado": "wire"}
        display = ttk.Combobox(bar, textvariable=display_mode, values=tuple(display_modes),
                                state="readonly", width=13)
        display.pack(side="left", padx=6)
        def change_display(_=None):
            self.viewport.display_mode = display_modes[display_mode.get()]
            self.viewport.redraw()
        display.bind("<<ComboboxSelected>>", change_display)
        ttk.Button(bar, text="Condições de contorno", command=lambda: self.tabs.select(self.physics)).pack(side="right", padx=6)
        cad = ttk.Frame(graphics)
        cad.pack(fill="x", pady=(0, 7))
        self.cad_tools = []
        self.assembly_button = ttk.Button(cad, text="Montar com formas", style="Accent.TButton", command=self.open_assembly)
        self.assembly_button.pack(side="left", padx=(0, 6))
        self.geometry_views = []
        for axis in ("Iso", "XY", "XZ", "YZ"):
            button = ttk.Button(cad, text=axis, width=4, command=lambda v=axis: self.viewport.orient(v))
            button.pack(side="right")
            self.geometry_views.append(button)
        pen = ttk.Button(cad, text="Caneta · sólido", command=lambda: self.start_drawing("solid"))
        pen.pack(side="left", padx=(0, 4))
        self.cad_tools.append(pen)
        self.cad_menus = []
        for label, commands in (
            ("Domínio", (("Editar nós e curvas", lambda: self.start_drawing("domain")),
                         ("Desenhar novo contorno", lambda: self.start_drawing("domain_new")),
                         ("Retornar ao retângulo", self.reset_profile))),
            ("Operações", (("Unir ao domínio", lambda: self.start_domain_operand("union")),
                           ("Subtrair do domínio", lambda: self.start_domain_operand("difference")),
                           ("Intersectar com o domínio", lambda: self.start_domain_operand("intersection")),
                           ("Unir dois sólidos selecionados", lambda: self.combine_solids("union")),
                           ("Subtrair sólido B de A", lambda: self.combine_solids("difference")),
                           ("Intersectar dois sólidos", lambda: self.combine_solids("intersection")))),
        ):
            tool = ttk.Menubutton(cad, text=label, style="Menu.TMenubutton")
            menu = tk.Menu(tool, tearoff=False)
            for text, action in commands:
                menu.add_command(label=text, command=action)
            tool.configure(menu=menu)
            tool.pack(side="left", padx=(0, 4))
            self.cad_menus.append(menu)
            self.cad_tools.append(tool)
        self.draw_controls = ttk.Frame(graphics)
        tools = ttk.Frame(self.draw_controls)
        tools.pack(fill="x", pady=(0, 4))
        self.path_tool = tk.StringVar(value="pen")
        for value, text in (("pen", "Caneta"), ("node", "Nós"), ("curve", "Bézier"), ("move", "Mover")):
            button = ttk.Radiobutton(tools, text=text, value=value, variable=self.path_tool, command=self._set_path_tool)
            button.pack(side="left", padx=(0, 6))
        ttk.Button(tools, text="Reta", command=self._straighten_edge).pack(side="left", padx=(0, 4))
        ttk.Button(tools, text="Excluir nó", command=lambda: self.viewport._draft_command("remove_node")).pack(side="left")
        ttk.Button(self.draw_controls, text="Aplicar", style="Accent.TButton", command=self.finish_drawing).pack(side="left")
        ttk.Button(self.draw_controls, text="Desfazer", command=self.undo_vertex).pack(side="left", padx=5)
        ttk.Button(self.draw_controls, text="Cancelar", command=self.cancel_drawing).pack(side="left")
        self.viewport.pack(fill="both", expand=True)
        self.import_geometry_view = VolumeView(graphics)
        self.solid_help = ttk.Label(graphics, wraplength=510)
        self.solid_help.pack(anchor="w", pady=(6, 0))

    def _build_mesh(self):
        sidebar=self._settings(self.quality)
        self.mesh_form=ScrollForm(sidebar,width=325)
        self.mesh_form.pack(fill='both',expand=True)
        side=self.mesh_form.body
        side._stack_fields=True
        ttk.Label(side, text="Configuração", style="Section.TLabel").pack(anchor="w", pady=(0, 7))
        self._field(side, "method", "Método", tuple(mesh_methods(True).values()), choice_width=32)
        self.form['method'][1].bind('<<ComboboxSelected>>',self._mesh_method_selected)
        self._field(side, "gmsh_algorithm", "Algoritmo", tuple(name for name, _ in GMSH_ALGORITHMS.values()),
                    choice_width=30)
        self.form['gmsh_algorithm'][1].bind('<<ComboboxSelected>>',self._gmsh_options_changed)
        self._field(side, "gmsh_size", "Malha geral (m)")
        self._field(side, "gmsh_wall_size", "Junto ao sólido (m)")
        self.refine_obstacles=tk.BooleanVar(value=True)
        self.refine_outer_walls=tk.BooleanVar(value=False)
        self.obstacle_refine_toggle=ttk.Checkbutton(side,text='Refinar junto aos obstáculos',variable=self.refine_obstacles,command=self._schedule_preview)
        self.obstacle_refine_toggle.pack(anchor='w',pady=(8,3))
        self.outer_refine_toggle=ttk.Checkbutton(side,text='Refinar paredes externas',variable=self.refine_outer_walls,command=self._outer_refinement_changed)
        self.outer_refine_toggle.pack(anchor='w',pady=(0,6))
        self._field(side,'outer_wall_size','Tamanho nas paredes externas (m; 0 = auto)')
        self._field(side,'outer_wall_band','Faixa junto às paredes externas (m)')
        for key, label in (("nx", "Células X"), ("ny", "Células Y"), ("nz", "Células Z")):
            self._field(side, key, label)
        for key, label in (("gx", "Graduação X"), ("gy", "Graduação Y"), ("gz", "Graduação Z"),
                           ("refinement", "Níveis de refino"), ("refine_band", "Faixa de refino (m)"), ("radial_cells", "Camadas radiais"),
                           ("radial_grading", "Concentração")):
            self._field(side, key, label)
        self.mesh_help = ttk.Label(side, wraplength=270)
        self.mesh_help.pack(anchor="w", pady=(4, 0))
        gmsh_tools = ttk.Frame(side)
        self.field_rows["gmsh_tools"] = gmsh_tools
        self.gmsh_quads = tk.BooleanVar()
        self.gmsh_quads.trace_add("write", self._schedule_preview)
        self.gmsh_quad_check = ttk.Checkbutton(gmsh_tools, text="Recombinar em quadrângulos", variable=self.gmsh_quads,
                                              command=self._gmsh_options_changed)
        self.gmsh_quad_check.pack(anchor="w", pady=(2, 5))
        self.gmsh_picker = ttk.Button(gmsh_tools, text="Selecionar Gmsh", command=self.choose_gmsh)
        self.gmsh_picker.pack(side="left")
        self.mesh_periodic = ttk.Button(gmsh_tools, command=lambda: self.toggle_periodic(2))
        self.mesh_periodic.pack(side="right")
        self.generate_button = ttk.Button(side, text="Gerar e verificar malha", style="Accent.TButton",
                                          command=self.generate)
        self.generate_button.pack(fill="x", pady=(7, 5))
        self.mesh_suggestion = ttk.Button(side, text="Sugerir resolução pelo escoamento…", command=lambda: suggest_mesh(self))
        self.mesh_suggestion.pack(fill="x", pady=(0, 6))
        actions = ttk.Frame(side)
        actions.pack(fill="x")
        self.mesh_cancel_button = ttk.Button(actions, text="Cancelar", command=self.cancel.set)
        self.mesh_cancel_button.pack(side="left")
        self.case_button = ttk.Button(actions, text="Abrir pasta da malha", command=self.open_case)
        self.case_button.pack(side="right")
        self.dem_mesh_button = ttk.Button(side, text="Verificar malha para partículas", command=self._edit_dem_settings)
        checks = ttk.Frame(side, padding=(0, 9, 0, 0))
        checks.pack(fill="both", expand=True)
        self.quality_title = tk.StringVar(value="Qualidade da malha")
        ttk.Label(checks, textvariable=self.quality_title, style="Section.TLabel").pack(anchor="w", pady=(0, 5))
        self.report = self._text(checks, width=31, height=4)
        visual = ttk.Frame(self.quality)
        visual.pack(fill="both", expand=True)
        summary = ttk.Frame(visual)
        summary.pack(fill="x", pady=(0, 9))
        self.mesh_metrics = {}
        for column, (key, label) in enumerate((("Células", "Células"), ("Faces", "Faces"),
                                                ("Skewness máxima", "Skewness máx."))):
            card = ttk.Frame(summary, style="Metric.TFrame", padding=(12, 7))
            card.grid(row=0, column=column, sticky="ew", padx=(0, 7 if column < 2 else 0))
            summary.columnconfigure(column, weight=1, uniform="mesh")
            value = tk.StringVar(value="—")
            ttk.Label(card, text=label, style="MetricCaption.TLabel").pack(anchor="w")
            ttk.Label(card, textvariable=value, style="MetricValue.TLabel").pack(anchor="w")
            self.mesh_metrics[key] = value
        self.mesh_viewport = Viewport(visual)
        toolbar = ttk.Frame(visual, style="Metric.TFrame", padding=(8, 5))
        toolbar.pack(fill="x")
        ttk.Label(toolbar, text="Vista da malha", style="MetricCaption.TLabel").pack(side="left", padx=3)
        for label, action in (("Enquadrar", lambda: self._mesh_view().fit()),
                              ("+", lambda: self._mesh_view().zoom_center(1)),
                              ("-", lambda: self._mesh_view().zoom_center(-1))):
            ttk.Button(toolbar, text=label, command=action).pack(side="right", padx=(3, 0))
        self.mesh_viewport.pack(fill="both", expand=True)
        self.mesh_volume = VolumeView(visual)
        self.mesh_surface_path = None
        self.mesh_volume_data = None
        self.mesh_obstacles = ()
        self.mesh_sections = ttk.Frame(visual, padding=(0, 3))
        self.mesh_section_mode = tk.StringVar(value="Superfície")
        options = ("Superfície", "Só obstáculos", "Corte X", "Corte Y", "Corte Z")
        mode = ttk.Combobox(self.mesh_sections, values=options, textvariable=self.mesh_section_mode,
                            state="readonly", width=15)
        mode.pack(side="left", padx=(0, 4))
        mode.bind("<<ComboboxSelected>>", self._select_mesh_section)
        self.mesh_cut = ttk.Scale(self.mesh_sections, from_=.01, to=.99, length=116, command=self._mesh_cut_label)
        self.mesh_cut.set(.5)
        self.mesh_cut.pack(side="left")
        self.mesh_cut.bind("<ButtonRelease-1>", lambda _: self._draw_mesh_section())
        self.mesh_cut.bind("<KeyRelease>", lambda _: self._draw_mesh_section())
        self.mesh_section_label = tk.StringVar()
        ttk.Label(self.mesh_sections, textvariable=self.mesh_section_label, width=13).pack(side="left", padx=4)
        self.mesh_edges = tk.BooleanVar(value=False)
        ttk.Checkbutton(self.mesh_sections,text="Arestas",variable=self.mesh_edges,
                        command=self._draw_mesh_section).pack(side="left",padx=4)
        self.mesh_obstacle_summary = tk.StringVar()
        ttk.Button(self.mesh_sections, text="Inspecionar obstáculos…", command=self._show_obstacle_summary).pack(side="right")

    def _mesh_view(self):
        return self.mesh_volume if self.mesh_volume.winfo_manager() else self.mesh_viewport

    def _mesh_cut_label(self, value):
        data, mode = self.mesh_volume_data, self.mesh_section_mode.get()
        if data and mode.startswith("Corte"):
            axis = "XYZ".index(mode[-1])
            p, q = data.low[axis], data.high[axis]
            self.mesh_section_label.set(f"{mode[-1]} = {p + (q-p)*float(value):.5g} m")

    def _select_mesh_section(self, _event=None):
        mode = self.mesh_section_mode.get()
        if mode.startswith("Corte"):
            self.mesh_edges.set(True)
            self.mesh_volume.orient({"X": "YZ", "Y": "XZ", "Z": "XY"}[mode[-1]])
        self._draw_mesh_section()

    def _draw_mesh_section(self):
        data = self.mesh_volume_data
        if not data:
            return
        mode = self.mesh_section_mode.get()
        cut = mode.startswith("Corte")
        self.mesh_cut.state(["!disabled"] if cut else ["disabled"])
        self.mesh_section_label.set("")
        self.mesh_volume.shaded = not cut
        self.mesh_volume.wire = self.mesh_edges.get()
        obstacle_patches = {patch for _, names in self.mesh_obstacles for patch in names}
        if cut:
            self._mesh_cut_label(self.mesh_cut.get())
            self.mesh_volume.surface = read_data(self.root, "Preparando corte", data.slice, "XYZ".index(mode[-1]), self.mesh_cut.get())
            self.mesh_volume.colors = bytes.fromhex("83bd94") * data.count
            count = len(set(self.mesh_volume.surface.labels))
            self.mesh_volume.caption = f"{count:,} células no corte · vazios ficam abertos"
        else:
            names = obstacle_patches if mode == "Só obstáculos" else None
            self.mesh_volume.surface = read_data(self.root, "Preparando superfície", data.surface, patch_colors=True, only=names)
            self.mesh_volume.colors = b"".join(bytes.fromhex("eda56b" if name in obstacle_patches else "83bd94")
                                               for name in data.patches)
            self.mesh_volume.caption = (f"{len(obstacle_patches)} patches de obstáculos encontrados"
                                        if names is not None else f"{data.count:,} células · obstáculos em laranja")
        self.mesh_volume.schedule()

    def _show_obstacle_summary(self):
        messagebox.showinfo("Obstáculos na malha", self.mesh_obstacle_summary.get(), parent=self.root)

    def _build_physics(self):
        self.physics_tabs = SectionTabs(self.physics)
        self.physics_tabs.pack(fill="both", expand=True)
        self.fluid_page = ttk.Frame(self.physics_tabs)
        self.physics_tabs.add(self.fluid_page, text="Fluido", description="Defina o fluido, suas propriedades e o acoplamento com as partículas.")
        fluid_form = self.fluid_form = ScrollForm(self.fluid_page, width=360)
        fluid_form.pack(side="left", fill="both", expand=True)
        setup = fluid_form.body
        setup._stack_fields = True
        ttk.Label(setup, text="ESCOAMENTO INCOMPRESSÍVEL", style="Section.TLabel").pack(anchor="w", pady=(1, 5))
        self.fluid_button = ttk.Button(setup, text="Biblioteca de fluidos…", command=lambda: select_fluid(self))
        self.fluid_button.pack(fill="x", pady=(1, 4))
        self.dem_button = ttk.Button(setup, text="Partícula e acoplamento", command=self._edit_dem_settings)
        self.dem_layout_button = ttk.Button(setup, text="Posições e saídas DEM", command=self._edit_dem_layout)
        for key, label in (
            ("fluid", "Fluido"),
            ("density", "Densidade ρ (kg/m³)"),
            ("temperature", "Temperatura ref. (°C)"),
            ("inlet_speed", "Entrada normal (m/s)"),
            ("outlet_pressure", "Saída p (m²/s²)"),
            ("viscosity", "Viscosidade ν (m²/s)"),
            ("intensity", "Intensidade (fração)"),
            ("turbulent_length", "Escala turbulenta (m)"),
        ):
            self._field(setup, key, label, label_width=20)
        self.fluid_details = ttk.Label(setup, wraplength=310)
        self.fluid_details.pack(anchor="w", pady=(4, 2))
        self.mu_button = ttk.Button(setup, text="Definir viscosidade dinâmica μ…", command=self._set_dynamic_viscosity)
        self.mu_button.pack(fill="x", pady=(0, 4))
        self.rheology_button = ttk.Button(setup, command=lambda: select_rheology(self))
        self.rheology_button.pack(fill="x", pady=(0, 4))
        mapping = ttk.Frame(self.physics_tabs, padding=6)
        self.physics_tabs.add(mapping, text="Fronteiras", description="Selecione uma face do domínio para definir entrada, saída, parede ou periodicidade.")
        ttk.Label(mapping, text="CONDIÇÕES NAS FRONTEIRAS", style="Section.TLabel").pack(anchor="w", pady=(0, 8))
        self.boundary_hint = tk.StringVar(value="Clique em uma linha ou face para atribuir a condição.")
        ttk.Label(mapping, textvariable=self.boundary_hint, wraplength=525, justify="left").pack(anchor="w")
        tools = ttk.Frame(mapping)
        tools.pack(fill="x", pady=(4, 0))
        self.physics_view_mode = tk.StringVar(value="Raio X")
        modes = ttk.Combobox(tools, textvariable=self.physics_view_mode, state="readonly", width=17,
                            values=("Raio X", "Todos os contornos", "Só obstáculos", "Face selecionada"))
        self.physics_display_modes=modes
        modes.pack(side="left", padx=(0, 5))
        modes.bind("<<ComboboxSelected>>", lambda _: self._update_boundary_surface())
        self.boundary_patch = tk.StringVar()
        self.boundary_patch_picker = ttk.Combobox(tools, textvariable=self.boundary_patch, state="readonly", width=18)
        self.boundary_patch_picker.pack(side="left", padx=(0, 5))
        def select_patch(_=None):
            self.physics_view_mode.set("Face selecionada")
            self._update_boundary_surface()
        self.boundary_patch_picker.bind("<<ComboboxSelected>>", select_patch)
        self.physics_periodic = ttk.Button(tools, text="Periodicidade…", command=self._periodic_dialog)
        self.physics_periodic.pack(side="right")
        self.import_groups = ttk.Button(mapping, text="Configurar face / grupo Gmsh…", command=self._edit_import_groups)
        self.boundary_partner = None
        self.boundary_view = BoundaryView(mapping, self._pick_boundary)
        self.boundary_menu = tk.Menu(self.boundary_view, tearoff=False)
        self.boundary_view.pack(fill="both", expand=True, pady=6)
        self.cad_boundary_view = VolumeView(mapping, picked=self._pick_cad_face)
        self.cad_mesh = None
        self.cad_mesh_key = None
        self.cad_surface_path = None
        self.cad_patch_roles = {}
        self._physics_surface_key = None
        self._physics_surface_cache = {}
        self.boundary_view.bind("<Escape>", self._cancel_periodic_pick)
        legend = ttk.Frame(mapping)
        legend.pack(fill="x")
        for role, text in ROLE_LABELS.items():
            ttk.Label(legend, text=f"● {text}", foreground=BOUNDARY_COLORS[role]).pack(side="left", padx=(0, 9))
        periodic = ttk.Frame(mapping)
        periodic.pack(anchor="w", pady=(8, 0))
        self.periodic_buttons = []
        for axis in (0, 2):
            button = ttk.Button(periodic, command=lambda target=axis: self.toggle_periodic(target))
            button.pack(side="left", padx=(0, 6))
            self.periodic_buttons.append(button)

        self.insertion_panel = ParticleEditor(self.physics_tabs, self)
        self.gravity_panel = GravityPanel(self.physics_tabs, self._schedule_preview)
        self.physics_tabs.add(self.gravity_panel, text="Gravidade",
                              description="Ative ou desative a gravidade e escolha o eixo, o sentido e a intensidade.")

    def _build_solver(self):
        model_bar = ttk.Frame(self.simulation, padding=(0, 0, 0, 8))
        model_bar.pack(fill="x")
        choices = ttk.Frame(model_bar)
        choices.pack(fill="x")
        time = ttk.Frame(choices)
        time.pack(anchor='w',pady=(0,6))
        self._field(time, "time_mode", "Regime", ("Permanente", "Transiente"), label_width=8, choice_width=12)
        model = ttk.Frame(choices)
        model.pack(side="left",fill='x',expand=True)
        self._field(model, "flow_model", "Modelo", tuple(FLOW_MODELS.values()), label_width=8, choice_width=36)
        self.form['flow_model'][1].configure(height=18)
        self.form['flow_model'][1].bind('<<ComboboxSelected>>',self._flow_model_selected)
        self.model_info_button=ttk.Button(choices,text='?',width=3,command=self._selected_model_help)
        self.model_info_button.pack(side='left',padx=(6,0))
        ttk.Button(choices, text="Todos os modelos / custo…", command=self._model_guide).pack(side="right", padx=(12,0))
        self.model_help = ttk.Label(model_bar, wraplength=670, justify="left")
        self.model_help.pack(anchor="w", pady=(2, 0))
        adaptation = ttk.Frame(model_bar)
        self.adaptation_controls=adaptation
        self.adaptive = tk.BooleanVar()
        self.adaptive.trace_add("write", self._schedule_preview)
        self.adaptive_toggle = ttk.Checkbutton(adaptation, text="Adaptar malha durante o transiente",
                                               variable=self.adaptive, command=self._show_solver_adaptation)
        self.adaptive_toggle.pack(side="left")
        self.adaptive_availability = ttk.Label(adaptation, wraplength=440, justify="left")
        self.adaptive_availability.pack(side="left", padx=(12, 0))
        self.solver_panes = ttk.Panedwindow(self.simulation, orient="horizontal")
        self.solver_panes.pack(fill="both", expand=True)
        sidebar = ttk.Frame(self.solver_panes, padding=(0, 0, 16, 0), width=330)
        self.solver_panes.add(sidebar, weight=0)
        actions = ttk.Frame(sidebar)
        actions.pack(side="bottom", fill="x")
        scroll = self.solver_form = ScrollForm(sidebar, width=315)
        scroll.pack(fill="both", expand=True)
        self.solver_canvas = canvas = scroll.canvas
        setup = scroll.body
        setup._stack_fields = True
        self.solver_name = tk.StringVar(value="simpleFoam")
        self.solver_title = ttk.Label(setup, textvariable=self.solver_name, style="Section.TLabel")
        self.solver_title.pack(anchor="w", pady=(1, 5))
        self._field(setup, "iterations", "Iterações / passos", label_width=18)
        self._field(setup, "tolerance", "Tolerância SIMPLE", label_width=18)
        self._field(setup, "delta_t", "Passo de tempo (s)", label_width=18)
        self._field(setup, "max_courant", "Courant alvo (0 = fixo)", label_width=21)
        self._field(setup, "outer_correctors", "Corretores externos", label_width=18)
        self._field(setup, "pressure_correctors", "Corretores de pressão", label_width=18)
        self._field(setup, "non_orthogonal", "Corr. não ortogonais", label_width=18)
        self._field(setup, "cores", "Núcleos da CPU", label_width=18)
        self._field(setup, "reconstruction", "Resultados MPI", tuple(RECONSTRUCTION_MODES.values()),
                    label_width=16, choice_width=21)
        self._field(setup, "reconstruction_frames", "Quadros no FoamStudio", label_width=21)
        self.reconstruction_help = ttk.Label(setup, wraplength=265, justify="left")
        self.use_gpu = tk.BooleanVar()
        self.use_gpu.trace_add("write", self._schedule_preview)
        self.gpu_toggle = ttk.Checkbutton(setup, text="Usar GPU", variable=self.use_gpu)
        self.gpu_toggle.pack(anchor="w", pady=(7, 0))
        self.gpu_help = ttk.Label(setup, wraplength=226)
        self.gpu_help.pack(anchor="w", pady=(0, 4))
        self._field(setup, "adapt_interval", "A cada N passos", label_width=18)
        self._field(setup, "adapt_passes", "Máx. de avaliações", label_width=18)
        self._field(setup, "adapt_threshold", "Limiar ΔU/Uentrada", label_width=18)
        self._field(setup, "adapt_gradient", "Refino (s⁻¹)", label_width=18)
        self._field(setup, "adapt_coarsen_gradient", "Desrefino (s⁻¹)", label_width=18)
        self._field(setup, "adapt_refine_percent", "Limite de refino (%)", label_width=18)
        self.field_rows["adapt_help"] = ttk.Label(
            setup, text="Desrefino vazio usa ⅓ do limiar de refino. Zero desativa o desrefino.",
            wraplength=245, justify="left",
        )
        for key in ("adapt_interval", "adapt_passes", "adapt_threshold", "adapt_gradient",
                    "adapt_coarsen_gradient", "adapt_refine_percent"):
            self.field_rows[key].pack_forget()
        self.simulate_button = ttk.Button(actions, text="Executar simulação", style="Accent.TButton", command=self.simulate)
        self.simulate_button.pack(fill="x", pady=(12, 5))
        self.stop_button = ttk.Button(actions, text="Parar simulação e salvar", command=self.stop_simulation)
        self.stop_button.pack(fill="x", pady=(0, 5))
        self.cancel_button = ttk.Button(actions, text="Cancelar simulação", command=self.cancel.set)
        self.cancel_button.pack(fill="x")
        self.solver_state = tk.StringVar()
        ttk.Label(actions, textvariable=self.solver_state, wraplength=245).pack(anchor="w", pady=(6, 0))

        plots = ttk.Frame(self.solver_panes)
        self.solver_panes.add(plots, weight=1)
        self.solver_graph = tk.StringVar(value="Resíduos iniciais")
        graph = ttk.Combobox(plots, textvariable=self.solver_graph, values=tuple(SOLVER_GRAPHS),
                             state="readonly", width=27)
        graph.pack(anchor="w", pady=(0, 5))
        graph.bind("<<ComboboxSelected>>", lambda _: self._update_solver_graph())
        self.residual_plot = ResidualPlot(plots)
        self.residual_plot.pack(fill="both", expand=True)

    def _show_solver_adaptation(self):
        if self.adaptive.get():
            self.solver_canvas.yview_moveto(0)

    def _update_solver_graph(self):
        graph = self.solver_graph.get()
        attribute = SOLVER_GRAPHS[graph][0]
        reference = self.run_tolerance if attribute == "rows" else self.run_courant if attribute == "courant" else None
        self.residual_plot.graph = graph
        self.residual_plot.update_data(getattr(self.solver_history, attribute), reference)

    _model_descriptions = {key:item.description for key,item in FLOW_CATALOG.items()}

    def _model_guide(self):
        current=self._option('flow_model',FLOW_MODELS,'laminar')
        return FlowModelPicker(self.root,current,self._choose_flow_model,planar=self.form['mode'][0].get()=='2D',
                               version=self.backend.version,coupled=self.mode=='cfdem')

    def _choose_flow_model(self,key):
        self.form['flow_model'][0].set(FLOW_MODELS[key]);self._flow_model_selected()

    def _flow_model_selected(self,_event=None):
        model=FLOW_CATALOG[self._option('flow_model',FLOW_MODELS,'laminar')]
        if model.transient_only:self.form['time_mode'][0].set('Transiente')
        self._schedule_preview()

    def _selected_model_help(self):
        return show_model_help(self.root,FLOW_CATALOG[self._option('flow_model',FLOW_MODELS,'laminar')])

    def _flow_regime(self):
        model = self._option("flow_model", FLOW_MODELS, "laminar")
        transient = self.form["time_mode"][0].get() == "Transiente"
        if model == "laminar":
            return "transient" if transient else "steady"
        return model + "_transient" if transient else model

    def _build_results(self):
        panels = ttk.Panedwindow(self.results, orient="horizontal")
        panels.pack(fill="both", expand=True)
        self.field_viewer = FieldViewer(panels)
        panels.add(self.field_viewer, weight=5)
        summary = ttk.Frame(panels, padding=(10, 0, 0, 0))
        ttk.Label(summary, text="RESUMO", style="Section.TLabel").pack(anchor="w", pady=(0, 7))
        self.solution = self._text(summary, width=34)
        self.solution_button = ttk.Button(summary, text="Abrir pasta da simulação",
                                          command=lambda: self.open_case(solution=True))
        self.solution_button.pack(side="bottom", anchor="e", pady=(6, 0))
        self.paraview_button = ttk.Button(summary, text="Abrir no ParaView", command=self.open_paraview)
        self.paraview_button.pack(side="bottom", anchor="e", pady=(6, 0))
        self.export_button = ttk.Button(summary, text="Exportar resultados", style="Accent.TButton",
                                        command=self._result_export_dialog)
        self.export_button.pack(side="bottom", anchor="e", pady=(6, 0))
        self.dem_history_button = ttk.Button(summary, text="Velocidades DEM", command=self._show_dem_history)
        panels.add(summary, weight=1)

    def _text(self, parent, width=50, height=8):
        host = ttk.Frame(parent)
        host.pack(fill="both", expand=True)
        widget = tk.Text(host, height=height, width=width, wrap="word", borderwidth=0, highlightthickness=0, state="disabled",
                         padx=12, pady=9, font=("Consolas", 10))
        scrollbar = ttk.Scrollbar(host, orient="vertical", command=widget.yview)
        widget.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        widget.pack(side="left", fill="both", expand=True)
        return widget

    def _stage_changed(self, _event):
        selected = self.tabs.select()
        if selected in self.navigation:
            self.stage_title.set(self.tabs.tab(selected, "text"))
            for pane, button in self.navigation.items():
                button.configure(style="Selected.Rail.TButton" if pane == selected else "Rail.TButton")
        if self.tabs.select() == str(self.results):
            self.field_viewer.load()
        self.root.after_idle(self._paint_stage)

    def _paint_stage(self):
        # Only draw the final visible page, after Notebook has mapped its children.
        for view in (self.viewport, self.mesh_viewport, self.boundary_view, self.mesh_volume,
                     self.cad_boundary_view, self.import_geometry_view, self.field_viewer.volume,
                     self.field_viewer.canvas):
            if view.winfo_viewable():
                view.schedule()

    def _field(self, parent, key, label, choices=None, label_width=15, choice_width=14):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=3)
        stacked = getattr(parent, "_stack_fields", False)
        caption = ttk.Label(row, text=label, width=0 if stacked else label_width)
        caption.pack(anchor="w", pady=(0, 3)) if stacked else caption.pack(side="left")
        if stacked:
            row.bind("<Configure>", lambda event: caption.configure(wraplength=max(100, event.width-8)))
        var = tk.StringVar()
        widget = (ttk.Combobox(row, textvariable=var, values=choices, state="readonly", width=choice_width)
                  if choices else ttk.Entry(row, textvariable=var, width=17))
        widget.pack(fill="x", expand=True) if stacked else widget.pack(side="right", fill="x", expand=True)
        self.form[key] = var, widget
        self.field_rows[key] = row
        var.trace_add("write", self._schedule_preview)
        if key in GEOMETRY_FIELDS:
            widget.bind("<FocusIn>",self._begin_geometry_field,add="+")
            widget.bind("<FocusOut>",self._finish_geometry_field,add="+")

    def _schedule_preview(self, *_):
        if not getattr(self, "preview_pending", False):
            self.preview_pending = True
            self.root.after(80, self._refresh_preview)

    def _refresh_preview(self):
        self.preview_pending = False
        self._set_project_controls()
        try:
            project = self._input(mesh_only=True) if self.path else None
            scene = snappy_case_project(project) if project else None
            self.geometry_error.set("")
        except ValueError as error:
            self.geometry_error.set(str(error))
            project = scene = None
        self.viewport.project = scene
        self.viewport.scene_shapes = None
        self.viewport.scene_bounds = None
        self.viewport.scene_wire = set()
        self._imported_refinement_context(project)
        if project and project.mesh.method == "gmsh3d":
            parts = tuple(part for part in project.parts if part.shape.kind in VOLUME_KINDS)
            if parts:
                colors = {"fluid": "#82bd91", "obstacle": "#eda56b", "guide": "#8e9c95"}
                self.viewport.scene_shapes = tuple((part.shape, colors[part.role]) for part in parts)
                bounds = [part.shape.bounds(project.geometry) for part in parts]
                self.viewport.scene_bounds = tuple(tuple(op(row[side][i] for row in bounds) for i in range(3))
                                                    for side, op in enumerate((min, max)))
                self.viewport.scene_wire = {i for i, part in enumerate(parts) if part.role != "obstacle"}
        self.viewport.redraw()
        self.mesh_viewport.project = scene
        self.boundary_view.project = scene
        self.boundary_view.schedule()
        report = self._load_report(project) if project else None
        self._show_report(report)
        self.insertion_panel.set_project(scene if self.mode == "cfdem" else None, report[0] if report else None)
        try:
            simulation_project = self._input(base=project) if project else None
        except ValueError:
            simulation_project = None
        self._show_solution(self._load_solution(simulation_project))

    def _imported_refinement_context(self,project):
        if not project or not project.external or not project.geometry.planar:
            self.viewport.context_edges=()
            return
        asset=project.external
        key=(asset['data'],asset['scale'])
        if getattr(self,'_geometry_context_key',None)!=key:
            context = read_data(self.root, "Preparando contornos", _geometry_context,
                                asset, self.workspace, self.cad_mesh)
            if context is not None:
                self._geometry_context_edges, self._geometry_context_bounds = context
                self._geometry_context_key = key
        if getattr(self,'_geometry_context_key',None)==key:
            self.viewport.context_edges=self._geometry_context_edges
            self.viewport.scene_bounds=self._geometry_context_bounds

    @undoable
    def toggle_periodic(self, index):
        if self.path and self.worker is None:
            role = "wall" if self.boundary_roles.faces[index] == "cyclic" else "cyclic"
            self.boundary_roles = self.boundary_roles.update(index, role)
            self._schedule_preview()

    def edit_faces(self):
        if self.path and self.worker is None:
            self.tabs.select(self.physics)

    def _edit_import_groups(self):
        if not self.cad_patch_roles:
            return
        roles = self.external.get("roles", {}) if self.external else {f"cad_{tag}":role for tag,role in self.volume_roles}
        labels = {label: role for role, label in ROLE_LABELS.items()}
        dialog, panel = panel_for(self.root, "Grupos físicos do Gmsh")
        group = ttk.Combobox(panel, values=tuple(self.cad_patch_roles), state="readonly", width=35)
        group.pack(fill="x")
        choice = ttk.Combobox(panel, values=tuple(labels), state="readonly", width=35)
        choice.pack(fill="x", pady=6)

        def update(_=None):
            name = group.get()
            choice.set(ROLE_LABELS[roles.get(name, self.cad_patch_roles[name])])

        def apply():
            name = group.get()
            role = labels[choice.get()]
            dialog.destroy()
            if role == "cyclic":
                self._periodic_dialog(initial=name)
            else:
                self._apply_boundary(("external", name) if self.external else ("cad", int(name.removeprefix("cad_"))), role)

        group.set(self.boundary_patch.get() if self.boundary_patch.get() in self.cad_patch_roles else next(iter(self.cad_patch_roles)))
        group.bind("<<ComboboxSelected>>", update)
        update()
        ttk.Button(panel, text="Aplicar condição", command=apply, style="Accent.TButton").pack(anchor="e")

    def _set_dynamic_viscosity(self):
        value = simpledialog.askstring("Viscosidade dinâmica", "Viscosidade dinâmica μ (Pa·s)",
                                       parent=self.root)
        if value is None:
            return
        try:
            rho = float(self.form["density"][0].get().replace(",", "."))
            mu = float(value.replace(",", "."))
            if not all(math.isfinite(x) and x > 0 for x in (rho, mu, mu / rho)):
                raise ValueError
        except (ValueError, ZeroDivisionError):
            messagebox.showerror("Viscosidade dinâmica", "Informe densidade e viscosidade positivas e finitas.",
                                 parent=self.root)
            return
        self.form["viscosity"][0].set(str(mu / rho))

    def _pick_boundary(self, target, event):
        if self.worker or not self.path:
            return
        key, caption, current = target
        if self.boundary_partner is not None:
            first = self.boundary_partner
            self.boundary_partner = None
            if key[0] != "profile" or key[1] == first:
                self.boundary_hint.set("Escolha duas faces externas diferentes para a periodicidade.")
            else:
                self._apply_boundary(("profile", first), "cyclic", partner=key[1])
            return
        self.boundary_view.selected = key
        self.boundary_view.redraw()
        self.boundary_hint.set(f"{caption} · {ROLE_LABELS[current]}")
        menu = self.boundary_menu
        menu.delete(0, "end")
        for role, label in ROLE_LABELS.items():
            if role == "cyclic" and key[0] == "solid":
                continue
            caption = "Parede (no-slip)" if role == "wall" else "Deslizamento (slip)" if role == "slip" else label
            menu.add_command(label=caption, command=lambda r=role: self._apply_boundary(key, r))
        if QT:
            try:
                menu.popup()
            finally:
                menu.destroy()
            return
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    @undoable
    def _apply_boundary(self, key, role, partner=None):
        try:
            kind, index, *edge = key
            if kind in ("cad", "external"):
                if role == "cyclic":
                    self._periodic_dialog(initial=index if kind == "external" else f"cad_{index}")
                    return
                name = index if kind == "external" else f"cad_{index}"
                removed = {n for a,b,_ in self.patch_pairs if name in (a,b) for n in (a,b)}
                self.patch_pairs = tuple(row for row in self.patch_pairs if name not in row[:2])
                if self.external:
                    reset = {**self.external.get("roles", {})}
                    reset.update({n:"wall" for n in removed})
                    self.external = {**self.external, "roles":reset}
                else:
                    reset = dict(self.volume_roles)
                    reset.update({int(n.removeprefix("cad_")):"wall" for n in removed})
                    self.volume_roles = tuple(sorted(reset.items()))
            if kind == "box":
                self.boundary_roles = self.boundary_roles.update(index, role)
            elif kind == "cad":
                roles = dict(self.volume_roles)
                roles[index] = role
                self.volume_roles = tuple(sorted(roles.items()))
            elif kind == "external":
                self.external = {**self.external, "roles": {**self.external.get("roles", {}), index: role}}
            elif kind == "profile":
                if role == "cyclic" and partner is None:
                    self.boundary_partner = index
                    self.boundary_hint.set("Clique na face externa parceira. Use Esc para cancelar.")
                    return
                profile = self.profile
                roles, pairs = list(profile.roles), []
                for a, b in profile.pairs:
                    if index in (a, b) or partner in (a, b):
                        roles[a] = roles[b] = "wall"
                    else:
                        pairs.append((a, b))
                roles[index] = role
                if partner is not None:
                    roles[partner] = "cyclic"
                    pairs.append((index, partner))
                self.profile = replace(profile, roles=tuple(roles), pairs=tuple(pairs))
            else:
                shape = self.solids[index]
                count = {"rectangle": 4, "triangle": 3, "polygon": len(shape.vertices)}.get(shape.kind, 1)
                roles = list(shape.edge_roles)
                if len(roles) <= 1:
                    roles = (roles or ["wall"]) * count
                roles[edge[0]] = role
                roles = tuple(roles) if any(value != "wall" for value in roles) else ()
                self.solids = (*self.solids[:index], replace(shape, edge_roles=roles), *self.solids[index + 1:])
                if roles:
                    self.form["method"][0].set(MESH_METHODS["gmsh"])
            self.boundary_hint.set(f"{ROLE_LABELS[role]} aplicada. Clique em outra face para continuar.")
            self._schedule_preview()
        except ValueError as error:
            self.boundary_hint.set(str(error))

    def _cancel_periodic_pick(self, _event=None):
        self.boundary_partner = None
        self.boundary_hint.set("Clique em uma linha ou face para atribuir a condição.")

    def start_drawing(self, mode, index=None):
        if not self.viewport.project or not self.viewport.project.geometry.planar or self.worker or self.draw_mode:
            return
        profile = domain_profile(self.viewport.project) if mode == "domain" else None
        points = (list(profile.points) if profile else
                  list(section(self.solids[index], 96)) if index is not None else [])
        handles = list(profile.handles) if profile and profile.handles else [None] * len(points)
        sources = list(range(len(points))) if profile or index is not None else []
        self._open_draft(mode, index, PathDraft(points, handles, sources, bool(points)), "node" if points else "pen")

    def start_domain_operand(self, operation):
        if not self.viewport.project or not self.viewport.project.geometry.planar or self.worker or self.draw_mode:
            return
        selection = self.solid_list.curselection()
        if len(selection) > 1:
            self.geometry_error.set("Selecione um sólido para operar com o domínio, ou clique no fundo para desenhar um operando.")
            return
        index = selection[0] if selection else None
        points = list(section(self.solids[index], 96)) if index is not None else []
        draft = PathDraft(points, [None] * len(points), [None] * len(points), bool(points))
        self._open_draft(operation, index, draft, "move" if points else "pen")

    def _open_draft(self, mode, index, draft, tool):
        self.draw_mode = mode, index
        self.viewport.draft = draft
        self.draw_controls.pack(fill="x", pady=(0, 6), before=self.viewport)
        self.path_tool.set(tool)
        self._set_path_tool()
        self._set_project_controls()
        self.viewport.focus_set()

    def _set_path_tool(self):
        self.viewport.draft_tool = self.path_tool.get()
        self.solid_help.configure(text=self._path_help())
        self.viewport.redraw()

    def _path_help(self):
        mode, _ = self.draw_mode
        action = {"union": "União com o domínio", "difference": "Recorte do domínio",
                  "intersection": "Interseção com o domínio"}.get(mode, "Edição do contorno")
        instruction = {
            "pen": "clique para criar nós e clique no primeiro para fechar.",
            "node": "arraste um nó ou clique na aresta para inserir outro.",
            "curve": "clique numa aresta e arraste as alças da curva.",
            "move": "arraste para deslocar a forma inteira.",
        }[self.viewport.draft_tool]
        return f"{action} · {instruction}"

    def _straighten_edge(self):
        draft = self.viewport.draft
        if draft and draft.edge is not None and draft.handles[draft.edge] is not None:
            draft.remember()
            draft.handles[draft.edge] = None
        self.viewport.redraw()

    def undo_vertex(self):
        self.viewport._draft_command("undo")

    def cancel_drawing(self):
        self.draw_mode = self.viewport.draft = None
        self.draw_controls.pack_forget()
        self._schedule_preview()

    @undoable
    def reset_profile(self):
        if not self.path or self.worker or self.draw_mode:
            return
        self.profile = None
        self.cancel_drawing()

    @undoable
    def finish_drawing(self):
        if not self.draw_mode:
            return
        mode, index = self.draw_mode
        draft = self.viewport.draft
        try:
            current = self._input(mesh_only=True)
            mesh = replace(current.mesh, method="gmsh")
            profile, solids = self.profile, self.solids
            if mode in ("union", "difference", "intersection"):
                result = combine_domain(current, Profile(draft.points, handles=draft.handles), mode, index)
            elif mode.startswith("domain"):
                profile = with_boundaries(draft.points, draft.handles, domain_profile(current), draft.sources)
                result = apply_profile(current, profile, solids)
            else:
                name = self.solids[index].name if index is not None else f"Polígono {len(self.solids) + 1}"
                points, sampled = flatten(draft.points, draft.handles)
                solid = Solid.polygon(name, points, current.geometry.depth)
                if index is not None and solids[index].edge_roles:
                    roles = solids[index].edge_roles
                    mapped = [roles[origin] if (origin := draft.sources[i]) is not None and origin < len(roles)
                              else "wall" for i in sampled]
                    solid = replace(solid, edge_roles=tuple(mapped))
                solids = (*solids, solid) if index is None else (*solids[:index], solid, *solids[index + 1:])
                result = replace(current, mesh=mesh, profile=profile, solids=solids, flow=replace(current.flow, adaptive=False))
        except ValueError as error:
            self.geometry_error.set(str(error))
            return
        self.profile, self.solids, self.parts = result.profile, result.solids, result.parts
        for key in ("length", "height"):
            self.form[key][0].set(str(getattr(result.geometry, key)))
        self.form["method"][0].set(MESH_METHODS["gmsh"])
        self.cancel_drawing()
        self._show_solids(index if mode == "solid" and index is not None else None)
        original = domain_profile(current)
        if self.profile and len(self.profile.pairs) < len(original.pairs):
            self.status.set("Contorno atualizado · reveja os pares periódicos afetados")

    @undoable
    def combine_solids(self, operation):
        selection = self.solid_list.curselection()
        if len(selection) != 2:
            self.geometry_error.set("Selecione exatamente dois sólidos com Ctrl. O primeiro da lista é A.")
            return
        a, b = selection
        try:
            project = self._input(mesh_only=True)
            shapes = boolean(section(self.solids[a], 96), section(self.solids[b], 96), operation)
            name = {"union": "União", "difference": "Recorte", "intersection": "Interseção"}[operation]
            combined = tuple(Solid.polygon(f"{name} {i + 1}", shape, project.geometry.depth)
                             for i, shape in enumerate(shapes))
            others = tuple(solid for i, solid in enumerate(self.solids) if i not in selection)
            replace(project, mesh=replace(project.mesh, method="gmsh"), solids=(*others, *combined),
                    flow=replace(project.flow, adaptive=False))
        except ValueError as error:
            self.geometry_error.set(str(error))
            return
        self.solids = (*others, *combined)
        self.form["method"][0].set(MESH_METHODS["gmsh"])
        self._show_solids(len(others))

    def choose_gmsh(self):
        types = [("Executável Gmsh", "*.exe"), ("Todos", "*")] if sys.platform == "win32" else [("Todos", "*")]
        path = filedialog.askopenfilename(parent=self.root, title="Selecionar executável Gmsh", filetypes=types)
        if path:
            self.settings["gmsh_executable"] = path
            self._persist_settings()
            self._set_project_controls()

    def open_assembly(self):
        if not self.path or self.worker or self.draw_mode:
            return
        try:
            project = self._input()
        except ValueError as error:
            self.geometry_error.set(str(error))
            return

        @self._as_undoable
        def keep(parts):
            if parts != self.parts:
                self.patch_pairs = ()
                self.volume_roles = ()
            self.parts = parts
            self.status.set("Formas guardadas · use Salvar para gravar no projeto")

        def apply(result):
            self._apply_project_form(result)
            self.status.set("Geometria construída · confira as condições de contorno antes de simular")

        return AssemblyEditor(self.root, project, self.view_dark, apply, keep)

    def _selected_solid(self):
        selection = self.solid_list.curselection()
        return selection[0] if selection else None

    def _select_solid(self, _event=None):
        if self.solid_list.curselection():
            self.region_list.selection_clear(0,'end')
        self._selection_controls()
        region=self._selected_region()
        self.viewport.selected_solid = len(self.solids)+region if region is not None else self._selected_solid()
        self.viewport.schedule()

    def _pick_solid(self, index):
        if index is not None and index>=len(self.solids):
            self.region_list.selection_clear(0,'end')
            self.region_list.selection_set(index-len(self.solids))
            self._select_region()
            return
        self.region_list.selection_clear(0,'end')
        self.solid_list.selection_clear(0, "end")
        if index is not None:
            self.solid_list.selection_set(index)
            self.solid_list.see(index)
        self._select_solid()

    def _finish_solid_drag(self):
        if self.viewport.project is not None:
            try:
                self.viewport.project = replace(
                    self.viewport.project,
                    solids=self.solids,
                    refinement_regions=self.refinement_regions,
                )
                self.solids = self.viewport.project.solids
                self.refinement_regions = self.viewport.project.refinement_regions
            except ValueError as error:
                self.geometry_error.set(str(error))
        if self._drag_before is not None:
            self.undo_history.record(self._drag_before,self._capture_undo())
            self._drag_before=None
            self._undo_changed()
        selected=self.viewport.selected_solid
        if selected is not None and selected>=len(self.solids):
            self._show_regions(selected-len(self.solids))
            self._schedule_preview()
        else:
            self._show_solids(selected)

    def _transform_solid(self, index, candidate):
        project = self.viewport.project
        try:
            if index>=len(self.solids):
                region=index-len(self.solids)
                row=replace(self.refinement_regions[region],shape=candidate)
                if project.external is None:
                    row.shape.check_domain(project.geometry)
                regions=(*self.refinement_regions[:region],row,*self.refinement_regions[region+1:])
                solids=self.solids
            else:
                candidate = canonical_solid(project, candidate)
                validate_solid(project, candidate)
                if project.mesh.method == "ogrid" and any(box_axes(project)):
                    limits = (project.geometry.length, project.geometry.height, project.geometry.depth)
                    if any(active and (lo <= 0 or hi >= limit) for lo, hi, limit, active in
                           zip(*candidate.bounds(project.geometry), limits, box_axes(project))):
                        raise ValueError("Para um obstáculo atravessando uma fronteira periódica, use Gmsh ou malha cartesiana. O-grid requer o obstáculo inteiro no interior.")
                solids = (*self.solids[:index], candidate, *self.solids[index + 1:])
                regions=self.refinement_regions
            updated = copy(project)
            object.__setattr__(updated, "solids", solids)
            object.__setattr__(updated, "refinement_regions", regions)
        except ValueError as error:
            self.geometry_error.set(str(error))
            return
        self.geometry_error.set("")
        if self._drag_before is None:
            self._finish_geometry_field()
            self._drag_before=self._capture_undo()
        self.solids = solids
        self.refinement_regions=regions
        self.viewport.project = updated
        self.viewport.schedule()

    def _show_solids(self, selected=None):
        self.solid_list.delete(0, "end")
        for solid in self.solids:
            self.solid_list.insert("end", f"{solid.name}  ·  {PRIMITIVES[solid.kind]}")
        if selected is not None and selected < len(self.solids):
            self.solid_list.selection_set(selected)
        self._select_solid()
        self._schedule_preview()
        self._show_regions()

    def _selected_region(self):
        selected=self.region_list.curselection()
        return selected[0] if selected else None

    def _select_region(self,_event=None):
        selected=self._selected_region()
        if selected is not None:
            self.solid_list.selection_clear(0,'end')
            self.viewport.selected_solid=len(self.solids)+selected
        self._selection_controls()
        self.viewport.schedule()

    def _show_regions(self,selected=None):
        self.region_list.delete(0,'end')
        for row in self.refinement_regions:
            self.region_list.insert('end',f'{row.shape.name} · h = {row.cell_size:g} m')
        if selected is not None and selected<len(self.refinement_regions):
            self.region_list.selection_set(selected)
            self._select_region()

    def _mesh_method_selected(self,_event=None):
        value=self.form['method'][0].get()
        selected=next((key for key,label in MESH_METHODS.items() if label==value),'gmsh')
        if selected in MESH_PRESETS:
            _,algorithm,quads,_=MESH_PRESETS[selected]
            self.form['gmsh_algorithm'][0].set(GMSH_ALGORITHMS[algorithm][0])
            self.gmsh_quads.set(quads)
        elif selected=='gmsh':
            self.form['gmsh_algorithm'][0].set(GMSH_ALGORITHMS['delaunay'][0])
            self.gmsh_quads.set(False)
        if mesh_backend(selected)=='ogrid':
            self.refine_outer_walls.set(False)
        self._schedule_preview()

    def _gmsh_options_changed(self,_event=None):
        choice=self._option('method',MESH_METHODS,'gmsh')
        if choice=='gmsh3d':
            return
        imported=choice.startswith('external_')
        if mesh_backend(choice)=='gmsh' or imported:
            algorithm=self._option('gmsh_algorithm',{key:value[0] for key,value in GMSH_ALGORITHMS.items()},'delaunay')
            suffix='quad' if self.gmsh_quads.get() else 'bamg' if algorithm=='bamg' else 'tri'
            key='external_'+suffix if imported else 'gmsh' if suffix=='tri' else 'gmsh_'+suffix
            self.form['method'][0].set(MESH_METHODS[key])
        self._schedule_preview()

    def _outer_refinement_changed(self):
        if self.external and self.refine_outer_walls.get() and self.form['method'][0].get()==MESH_METHODS['external']:
            self.form['method'][0].set(MESH_METHODS['external_tri'])
            self._mesh_method_selected()
        self._schedule_preview()

    def add_region(self):
        if self.worker or not self.path or self.form['mode'][0].get()!='2D':
            return
        try:
            box=self._box()
            kind={'Retângulo':'rectangle','Círculo':'circle','Elipse':'ellipse'}[self.region_kind.get()]
            x,y=box.length/2,box.height/2
            if self.external and self.cad_mesh:
                x,y=((a+b)/2 for a,b in zip(self.cad_mesh.low[:2],self.cad_mesh.high[:2]))
            elif self.external and self.viewport.scene_bounds:
                low_x,low_y,high_x,high_y=self.viewport.scene_bounds
                x,y=(low_x+high_x)/2,(low_y+high_y)/2
            radius=min(box.length,box.height)/6
            shape=Solid(kind,f'Refino {len(self.refinement_regions)+1}',x,y,box.depth/2,
                        box.length/4 if kind=='rectangle' else radius,box.height/3 if kind=='rectangle' else radius*.7,box.depth)
            bulk=float(self.form['gmsh_size'][0].get().replace(',','.')) or max(box.length,box.height)/60
            self._solid_dialog(shape,None,RefinementRegion(shape,bulk/3))
        except ValueError as error:
            self.geometry_error.set(str(error))

    def edit_region(self):
        selected=self._selected_region()
        if selected is not None and not self.worker:
            region=self.refinement_regions[selected]
            self._solid_dialog(region.shape,selected,region)

    @undoable
    def remove_region(self):
        selected=self._selected_region()
        if selected is not None and not self.worker:
            self.refinement_regions=self.refinement_regions[:selected]+self.refinement_regions[selected+1:]
            self._show_regions();self.viewport.selected_solid=None;self._schedule_preview()

    def _box(self):
        dims = [float(self.form[key][0].get().replace(",", ".")) for key in ("length", "height", "depth")]
        return Box(*dims, self.form["mode"][0].get() == "2D")

    def _uses_assembly(self):
        method = self.form["method"][0].get()
        return method == MESH_METHODS["gmsh3d"] or (method == MESH_METHODS["snappy"] and any(
            part.role == "fluid" and part.shape.kind in VOLUME_KINDS for part in self.parts
        ))

    def add_solid(self):
        if self._uses_assembly():
            editor = self.open_assembly()
            if editor:
                editor.groups.select(1)
            return
        try:
            box = self._box()
        except ValueError as error:
            self.geometry_error.set(str(error))
            return
        kind = next(key for key, label in PRIMITIVES.items() if label == self.primitive.get())
        if kind == "polygon":
            self.start_drawing("solid")
            return
        radius = min(box.length, box.height, box.depth if kind == "sphere" else float("inf")) / 8
        a = box.length / 4 if kind in LINEAR_KINDS else radius
        solid = Solid(kind, f"{PRIMITIVES[kind]} {len(self.solids) + 1}", box.length / 2, box.height / 2, box.depth / 2,
                      a, box.height / (8 if kind in ("ellipse", "ellipsoid") else 4),
                      box.depth / (8 if kind == "ellipsoid" else 4))
        self._solid_dialog(solid, None)

    def edit_solid(self):
        index = self._selected_solid()
        if index is not None and self.worker is None:
            if self.solids[index].kind == "polygon":
                self.start_drawing("solid", index)
            else:
                self._solid_dialog(self.solids[index], index)

    @undoable
    def rotate_solid(self):
        if self.worker or self.form["mode"][0].get() != "2D":
            return
        selected = tuple(self.solid_list.curselection())
        if not selected:
            self.geometry_error.set("Selecione um objeto 2D para girar ou use Montar com formas.")
            return
        angle = simpledialog.askfloat("Girar objetos 2D", "Incremento anti-horário (graus):",
                                      initialvalue=15, parent=self.root)
        if angle is None:
            return
        try:
            solids = tuple(replace(shape, angle=shape.angle + angle) if i in selected else shape
                           for i, shape in enumerate(self.solids))
            replace(self._input(mesh_only=True), solids=solids)
        except ValueError as error:
            self.geometry_error.set(str(error))
            return
        self.solids = solids
        self.geometry_error.set("")
        self._show_solids(selected[0])

    @undoable
    def remove_solid(self):
        index = self._selected_solid()
        if index is not None:
            self.solids = self.solids[:index] + self.solids[index + 1:]
            self._show_solids()

    def _solid_dialog(self, solid, index, refinement=None):
        dialog = tk.Toplevel(self.root)
        dialog.transient(self.root)
        dialog.title('Região de refinamento · '+PRIMITIVES[solid.kind] if refinement else PRIMITIVES[solid.kind])
        dialog.grab_set()
        panel = ttk.Frame(dialog, padding=15)
        panel.pack(fill="both", expand=True)
        fields = [("name", "Nome"), ("x", "Centro X (m)"), ("y", "Centro Y (m)")]
        planar = self.form["mode"][0].get() == "2D"
        if planar:
            fields.append(("angle", "Rotação anti-horária (°)"))
        else:
            fields.append(("z", "Centro Z (m)"))
        if solid.kind in LINEAR_KINDS:
            fields.extend((("a", "Comprimento X (m)"), ("b", "Altura Y (m)")))
        elif solid.kind in ("ellipse", "ellipsoid"):
            fields.extend((("a", "Semieixo X (m)"), ("b", "Semieixo Y (m)")))
        else:
            fields.append(("a", "Raio (m)"))
        if refinement:
            fields.extend((('cell_size','Tamanho de célula na região (m)'),('transition','Transição Gmsh (m; 0 = auto)')))
        if solid.kind in ("box", "cylinder", "cone", "prism"):
            fields.append(("c", "Extensão Z (m)"))
        elif solid.kind == "ellipsoid":
            fields.append(("c", "Semieixo Z (m)"))
        values = {}
        for row, (key, label) in enumerate(fields):
            ttk.Label(panel, text=label).grid(row=row, column=0, sticky="w", pady=4, padx=(0, 14))
            var = tk.StringVar(value=str(getattr(refinement,key) if refinement and key in ('cell_size','transition') else getattr(solid, key)))
            ttk.Entry(panel, textvariable=var).grid(row=row, column=1, pady=4)
            values[key] = var
        error = tk.StringVar()
        ttk.Label(panel, textvariable=error, wraplength=285).grid(row=len(fields), columnspan=2, sticky="w")

        @self._as_undoable
        def apply():
            try:
                model = dict(vars(solid))
                model.update({key: var.get().strip() if key == "name" else float(var.get().replace(",", "."))
                              for key, var in values.items() if key not in ('cell_size','transition')})
                updated = Solid(**model)
                if not self.external:
                    if refinement:
                        updated.check_domain(self._box())
                    else:
                        from .periodic_geometry import canonical_solid, validate_solid
                        context=self._input(mesh_only=True,solids=())
                        updated=canonical_solid(context,updated)
                        validate_solid(context,updated)
                if refinement:
                    region=replace(refinement,shape=updated,cell_size=float(values['cell_size'].get().replace(',','.')),
                                   transition=float(values['transition'].get().replace(',','.')))
            except ValueError as exc:
                error.set(str(exc))
                return
            if refinement:
                selection=len(self.refinement_regions) if index is None else index
                if index is None:self.refinement_regions+= (region,)
                else:self.refinement_regions=self.refinement_regions[:index]+(region,)+self.refinement_regions[index+1:]
                if self.external and self.form['method'][0].get()==MESH_METHODS['external']:
                    self.form['method'][0].set(MESH_METHODS['external_tri']);self._mesh_method_selected()
                elif self.form['method'][0].get()==MESH_METHODS['ogrid']:
                    self.form['method'][0].set(MESH_METHODS['gmsh'])
                dialog.destroy();self._show_regions(selection);self._schedule_preview()
                return
            if index is None:
                selection = len(self.solids)
                self.solids += (updated,)
            else:
                selection = index
                self.solids = self.solids[:index] + (updated,) + self.solids[index + 1:]
            dialog.destroy()
            self._show_solids(selection)

        ttk.Button(panel, text="Aplicar", style="Accent.TButton", command=apply).grid(row=len(fields) + 1, column=1, sticky="e")
        dialog.bind("<Return>", lambda _: apply())
        dialog.bind("<Escape>", lambda _: dialog.destroy())

    def _input(self, mesh_only=False, *, solids=None, base=None):
        fields = {key: var.get().strip() for key, (var, _) in self.form.items()}
        planar = fields["mode"] == "2D"
        choice = self._option("method", MESH_METHODS, "uniform")
        if choice not in mesh_methods(planar, imported=self.external is not None,
                                      legacy=getattr(self, "_legacy_mesh_method", None)):
            raise ValueError("Escolha um método de malha compatível com a dimensão do projeto.")
        method=mesh_backend(choice)
        remesh=choice.startswith('external_')
        regime = self._flow_regime()
        adaptive = False
        fitted_adaptive = adaptive and (method in BODY_FITTED_ADAPTIVE_METHODS or self.refinement_regions or self.refine_outer_walls.get())
        transient = regime == "transient" or regime.endswith("_transient")
        turbulent = regime not in ("steady", "transient")
        if not mesh_only:
            item=FLOW_CATALOG[self._option('flow_model',FLOW_MODELS,'laminar')]
            reason=availability(item,planar=planar,version=self.backend.version,coupled=self.mode=='cfdem')
            if reason:raise ValueError(reason)

        def number(key):
            return float(fields[key].replace(",", "."))

        try:
            if base is None:
                geometry = Box(*(number(key) for key in ("length", "height", "depth")), planar)
                mesh = Resolution(int(fields["nx"]), int(fields["ny"]), 1 if planar else int(fields["nz"]),
                                  method=method, gx=number("gx") if method == "graded" else 1.0,
                                  gy=number("gy") if method == "graded" else 1.0,
                                  gz=number("gz") if method == "graded" and not planar else 1.0,
                                  refinement=int(fields["refinement"]) if method in ("local", "snappy", "snappy2d") else 1,
                                  refine_band=number("refine_band") if method in ("local", "snappy2d", "gmsh") or remesh else 0.025,
                                  radial_cells=int(fields["radial_cells"]) if method == "ogrid" else 16,
                                  radial_grading=number("radial_grading") if method == "ogrid" else 3.0,
                                  gmsh_algorithm=self._option("gmsh_algorithm", {key: value[0] for key, value
                                                                                 in GMSH_ALGORITHMS.items()}, "delaunay")
                                  if method == "gmsh" or remesh else "delaunay",
                                  gmsh_size=number("gmsh_size") if method in ("gmsh", "gmsh3d", "external") else 0.0,
                                  gmsh_wall_size=number("gmsh_wall_size") if method in ("gmsh", "gmsh3d") or remesh else 0.0,
                                  gmsh_quads=(method == "gmsh" or remesh) and self.gmsh_quads.get(),remesh_import=remesh,
                                  refine_obstacles=self.refine_obstacles.get(),refine_outer_walls=planar and self.refine_outer_walls.get(),
                                  outer_wall_size=number('outer_wall_size') if planar and self.refine_outer_walls.get() else 0,
                                  outer_wall_band=number('outer_wall_band') if planar and self.refine_outer_walls.get() else .025)
            else:
                geometry, mesh = base.geometry, base.mesh
            reconstruction = self._option("reconstruction", RECONSTRUCTION_MODES, "all")
            cores = None if mesh_only else int(fields["cores"])
            flow = self.saved_flow if mesh_only else Flow(
                inlet_speed=number("inlet_speed"), outlet_pressure=number("outlet_pressure"),
                viscosity=number("viscosity"), iterations=int(fields["iterations"]),
                tolerance=number("tolerance"), regime=regime,
                delta_t=number("delta_t") if transient else self.saved_flow.delta_t,
                intensity=number("intensity") if turbulent else self.saved_flow.intensity,
                turbulent_length=number("turbulent_length") if turbulent else self.saved_flow.turbulent_length,
                outer_correctors=int(fields["outer_correctors"]) if transient else self.saved_flow.outer_correctors,
                pressure_correctors=int(fields["pressure_correctors"]) if transient else self.saved_flow.pressure_correctors,
                non_orthogonal=int(fields["non_orthogonal"]),
                cores=cores, use_gpu=self.use_gpu.get(),
                adaptive=adaptive,
                adapt_interval=int(fields["adapt_interval"]) if adaptive else self.saved_flow.adapt_interval,
                adapt_passes=int(fields["adapt_passes"]) if adaptive else self.saved_flow.adapt_passes,
                adapt_threshold=number("adapt_threshold") if adaptive and not fitted_adaptive else self.saved_flow.adapt_threshold,
                adapt_gradient=number("adapt_gradient") if fitted_adaptive else self.saved_flow.adapt_gradient,
                adapt_coarsen_gradient=(number("adapt_coarsen_gradient") if fields["adapt_coarsen_gradient"] else None)
                if fitted_adaptive else self.saved_flow.adapt_coarsen_gradient,
                adapt_refine_percent=number("adapt_refine_percent") if fitted_adaptive else self.saved_flow.adapt_refine_percent,
                fluid=fields["fluid"], density=number("density"), temperature=number("temperature"),
                rheology=self.rheology, rheology_coeffs=self.rheology_coeffs,
                max_courant=number("max_courant") if transient and turbulent else self.saved_flow.max_courant,
                reconstruction=reconstruction,
                reconstruction_frames=int(fields["reconstruction_frames"]) if transient and cores > 1
                and reconstruction == "sample"
                else self.saved_flow.reconstruction_frames,
            )
            if mesh_only and planar and flow.model.three_dimensional:
                flow=replace(flow,adaptive=False,regime='transient')
            if flow.adaptive:
                flow = replace(flow, adaptive=False)
        except ValueError as error:
            if str(error).startswith(("could not convert", "invalid literal")):
                raise ValueError("Preencha os valores numéricos e use inteiros para células e iterações.") from error
            raise
        if base is not None and solids is None:
            if geometry.planar and flow.model.three_dimensional:
                raise ValueError(f'{flow.model.name} requer geometria 3D e regime transiente; não use uma lâmina 2D.')
            if flow.adaptive and not geometry.planar:
                raise ValueError("A malha adaptativa deste fluxo requer uma geometria 2D.")
            if flow.adaptive and mesh.method not in ADAPTIVE_METHODS:
                raise ValueError("A adaptação requer Gmsh 2D, seção snappyHexMesh 2D ou malha cartesiana.")
            reused = copy(base)
            object.__setattr__(reused, "flow", flow)
            return reused
        return Project(fields["name"], geometry, mesh, flow, self.solids if solids is None else solids, self.boundary_roles, self.profile,
                       self.parts, self.volume_roles, self.external, self.patch_pairs, self.dem_settings,
                       self.gravity_panel.read(),self.refinement_regions)

    def _option(self, key, options, default):
        label = self.form[key][0].get()
        return next((name for name, text in options.items() if text == label), default)

    def _visible_field(self, key, visible, before=None):
        row = self.field_rows[key]
        if visible and not row.winfo_manager():
            options = {"before": before} if before else {}
            row.pack(fill="x", pady=3, **options)
        elif not visible and row.winfo_manager():
            row.pack_forget()

    def _selection_controls(self):
        is_open, busy = self.path is not None, self.worker is not None
        planar = self.form["mode"][0].get() != "3D"
        region_state = "normal" if is_open and planar and not busy else "disabled"
        selected_region=self._selected_region() is not None
        for button in (self.edit_region_button,self.remove_region_button):
            button.configure(state='normal' if region_state=='normal' and selected_region else 'disabled')
        state = "normal" if is_open and not busy and self._selected_solid() is not None else "disabled"
        self.edit_solid_button.configure(state=state)
        self.remove_solid_button.configure(state=state)
        for entry in ("Editar sólido selecionado…", "Remover sólido selecionado"):
            self.menus["Editar"].entryconfigure(entry, state=self.edit_solid_button.cget("state"))
        self.menus["Editar"].entryconfigure("Girar objeto 2D…", state=self.edit_solid_button.cget("state") if planar else "disabled")

    def _set_project_controls(self):
        is_open, busy = self.path is not None, self.worker is not None
        coupled = self.mode == "cfdem"
        description=('Defina o fluido, suas propriedades e o acoplamento com as partículas.' if coupled else
                     'Defina o fluido, suas propriedades e as condições do escoamento.')
        self.physics_tabs.descriptions[str(self.fluid_page)]=description
        if self.physics_tabs.select()==str(self.fluid_page):self.physics_tabs.description.set(description)
        if coupled and str(self.insertion_panel) not in self.physics_tabs.tabs():
            self.physics_tabs.add(self.insertion_panel, text="Partículas", description="Escolha onde e quando inserir. A prévia permite mover a região ou uma partícula com o mouse.")
        elif not coupled and str(self.insertion_panel) in self.physics_tabs.tabs():
            if self.physics_tabs.select()==str(self.insertion_panel):self.physics_tabs.select(self.fluid_page)
            self.physics_tabs.forget(self.insertion_panel)
        if coupled and not self.dem_button.winfo_manager():
            self.dem_button.pack(fill="x", pady=(1, 4), after=self.fluid_button)
            self.dem_layout_button.pack(fill="x", pady=(1, 4), after=self.dem_button)
        elif not coupled:
            self.dem_button.pack_forget()
            self.dem_layout_button.pack_forget()
        self.dem_button.configure(state="normal" if is_open and not busy else "disabled")
        dem_state = "normal" if coupled and is_open and not busy else "disabled"
        self.dem_layout_button.configure(state=dem_state)
        self.menus["Scripts"].entryconfigure("Executar script de partículas", state=dem_state)
        if coupled and not self.dem_mesh_button.winfo_manager():
            self.dem_mesh_button.pack(fill="x", pady=5, after=self.case_button.master)
        elif not coupled:
            self.dem_mesh_button.pack_forget()
        self.dem_mesh_button.configure(state="normal" if is_open and not busy else "disabled")
        self.home_button.configure(state="disabled" if busy or self.mode == "home" else "normal")
        self.cfdem_panel.set_busy(busy, cancelable=busy and self.operation == "cfdem")
        imported = self.external is not None
        imported_cad = imported and not self.external["name"].lower().endswith(".msh")
        planar = self.form["mode"][0].get() != "3D"
        compatible={key:label for key,label in FLOW_MODELS.items()
                    if not availability(FLOW_CATALOG[key],planar=planar,version=self.backend.version,coupled=coupled)}
        self.form['flow_model'][1].configure(values=tuple(compatible.values()))
        if self.form['flow_model'][0].get() not in compatible.values():
            self.form['flow_model'][0].set(FLOW_MODELS['laminar'])
        for widget in (self.physics_display_modes,self.boundary_patch_picker):
            if planar:widget.pack_forget()
            elif not widget.winfo_manager():widget.pack(side='left',padx=(0,5),before=self.physics_periodic)
        self.gravity_panel.set_context(planar=planar,coupled=coupled,editable=is_open and not busy)
        self.assembly_button.configure(state="normal" if is_open and not imported and not busy and not self.draw_mode else "disabled")
        for button in self.geometry_views:
            button.configure(state="normal" if is_open and not planar else "disabled")
        for widget in self.cad_tools:
            widget.configure(state="normal" if is_open and not imported and planar and not busy and not self.draw_mode else "disabled")
        kinds = PLANAR_KINDS if planar else VOLUME_KINDS
        names = tuple(PRIMITIVES[kind] for kind in kinds)
        self.primitive_picker.configure(values=names, state="readonly" if is_open and not busy else "disabled")
        if self.primitive.get() not in names:
            self.primitive.set(names[0])
        self.add_solid_button.configure(state="normal" if is_open and not imported and not busy else "disabled")
        region_state='normal' if is_open and planar and not busy else 'disabled'
        self.add_region_button.configure(state=region_state)
        self.region_picker.configure(state='readonly' if region_state=='normal' else 'disabled')
        self._selection_controls()
        self.viewport.manipulation_enabled = is_open and (not imported or bool(self.refinement_regions)) and not busy and not self._uses_assembly()
        self.solid_help.configure(text=
            self._path_help() if self.draw_mode else
            "Em 2D, os sólidos atravessam a espessura. Ajuste suas fronteiras na aba Física." if planar else
            "A superfície do obstáculo é uma parede sem deslizamento. Use Editar para ajustar o centro em Z.")
        available = mesh_methods(planar, imported=imported, legacy=getattr(self, "_legacy_mesh_method", None))
        custom = self.profile or any(solid.kind == "polygon" or solid.edge_roles for solid in self.solids)
        if planar and custom and not imported:
            available = {key:MESH_METHODS[key] for key in ('gmsh','gmsh_quad','gmsh_bamg')}
        method_var, method_selector = self.form["method"]
        method_selector.configure(values=tuple(available.values()))
        if method_var.get() not in available.values():
            method_var.set(available["external" if imported else "gmsh" if planar and custom else "uniform"])
        choice=self._option("method", available, "uniform")
        method = mesh_backend(choice)
        remesh=choice.startswith('external_')
        graded = method == "graded"
        gmsh = method in ("gmsh", "gmsh3d") or remesh
        for key in ("nx", "ny", "nz"):
            self._visible_field(key, not gmsh and not imported and (key != "nz" or not planar), self.mesh_help)
        self._visible_field("gmsh_size", gmsh or imported_cad, self.mesh_help)
        self._visible_field("gmsh_wall_size", gmsh, self.mesh_help)
        self._visible_field("gmsh_tools", gmsh or imported_cad, self.mesh_help)
        self._visible_field("gmsh_algorithm", method == "gmsh" or remesh, self.mesh_help)
        for key in ('outer_wall_size','outer_wall_band'):
            self._visible_field(key,planar and self.refine_outer_walls.get() and method!='ogrid',self.mesh_help)
        for widget in (self.outer_refine_toggle,self.obstacle_refine_toggle):
            widget.configure(state='normal' if is_open and not busy and planar and method!='ogrid' else 'disabled')
        for widget in (self.gmsh_picker, self.gmsh_quad_check, self.mesh_periodic, *self.periodic_buttons):
            widget.configure(state="normal" if is_open and not busy else "disabled")
        for widget in (self.mesh_periodic, *self.periodic_buttons):
            if method in ("gmsh3d", "external"):
                widget.configure(state="disabled")
        for axis, button in zip((0, 2), self.periodic_buttons):
            state = "ativa" if self.boundary_roles.faces[axis] == "cyclic" else "inativa"
            button.configure(text=f"Periódica {'X' if axis == 0 else 'Y'} · {state}")
        self.mesh_periodic.configure(text=self.periodic_buttons[1].cget("text"))
        if self.profile:
            for widget in (*self.periodic_buttons, self.mesh_periodic):
                widget.configure(state="disabled")
        self.physics_periodic.configure(state="normal" if is_open and not busy else "disabled")
        self.gmsh_picker.configure(text="Trocar Gmsh" if self.settings.get("gmsh_executable") else "Selecionar Gmsh")
        self._visible_field("gx", graded, self.mesh_help)
        self._visible_field("gy", graded, self.mesh_help)
        self._visible_field("gz", graded and not planar, self.mesh_help)
        self._visible_field("refinement", method in ("local", "snappy", "snappy2d"), self.mesh_help)
        self._visible_field("refine_band", method in ("local", "snappy2d", "gmsh") or remesh, self.mesh_help)
        self._visible_field("radial_cells", method == "ogrid", self.mesh_help)
        self._visible_field("radial_grading", method == "ogrid", self.mesh_help)
        self.mesh_help.configure(text={
            "gmsh": "Use 0 para definir tamanhos automaticamente. A faixa controla a transição perto dos sólidos.",
            "gmsh3d": "Use Montar com formas para definir o volume. Tetraedros com tamanhos em metros (0 = automático).",
            "uniform": "Base uniforme. Paredes e regiões vermelhas podem receber refino local em XY.",
            "graded": "Razão entre a última e a primeira célula. 1 mantém a base uniforme. Aceita refino em paredes e regiões.",
            "local": "Subdivide células em XY junto aos obstáculos, paredes externas e regiões habilitadas.",
            "snappy2d": "Ajusta uma lâmina 3D aos obstáculos e extrai a malha XY em uma camada.",
            "snappy": "Exige domínio 3D e obstáculos. Refina e ajusta a malha às superfícies.",
            "ogrid": "2D com um círculo ou elipse. Aumente a concentração para adensar as células junto ao contorno.",
            "external": (f"{self.external['name']} • " + ("Regera pelos contornos, com refino local e os mesmos grupos de fronteira."
                         if remesh else "Selecione uma opção de regeração para refinar paredes ou regiões." if not imported_cad else "Regenere com o tamanho geral escolhido.")) if imported else "",
        }[method])
        regime = self._flow_regime()
        transient = regime == "transient" or regime.endswith("_transient")
        self._visible_field("intensity", regime not in ("steady", "transient"))
        self._visible_field("turbulent_length", regime not in ("steady", "transient"))
        for key in ("delta_t", "outer_correctors", "pressure_correctors"):
            self._visible_field(key, transient, self.field_rows["non_orthogonal"])
        self._visible_field("max_courant", transient and regime != "transient", self.field_rows["outer_correctors"])
        try:
            parallel = int(self.form["cores"][0].get()) > 1
        except ValueError:
            parallel = False
        reconstruction = self._option("reconstruction", RECONSTRUCTION_MODES, "all")
        self._visible_field("reconstruction", parallel, self.gpu_toggle)
        self._visible_field("reconstruction_frames", parallel and reconstruction == "sample", self.gpu_toggle)
        if parallel and reconstruction != "all":
            if not self.reconstruction_help.winfo_manager():
                self.reconstruction_help.pack(anchor="w", pady=(0, 4), before=self.gpu_toggle)
            self.reconstruction_help.configure(text=(
                "Para ver a série completa no ParaView, use Case Type → Decomposed Case."
                if reconstruction == "latest" else "Lê processorN diretamente em Resultados; não executa reconstructPar."
                if reconstruction=='decomposed' else "Quadros distribuídos pela série, incluindo o último."))
        else:
            self.reconstruction_help.pack_forget()
        adaptive_reason = (
            "Abra um projeto 2D." if not is_open else
            "Refino automático disponível apenas no laminar 2D." if not planar or method not in ADAPTIVE_METHODS else
            "Selecione Laminar e Transiente." if regime != "transient" else ""
        )
        adaptive_available = not adaptive_reason
        self.adaptive_availability.configure(text=adaptive_reason)
        self.adaptive_toggle.configure(state="normal" if adaptive_available and not busy else "disabled")
        show_adaptive = False
        for key in ("adapt_interval", "adapt_passes"):
            self._visible_field(key, show_adaptive, self.solver_title)
        fitted = method in BODY_FITTED_ADAPTIVE_METHODS or self.refinement_regions or self.refine_outer_walls.get()
        self._visible_field("adapt_threshold", show_adaptive and not fitted, self.solver_title)
        for key in ("adapt_gradient", "adapt_coarsen_gradient", "adapt_refine_percent", "adapt_help"):
            self._visible_field(key, show_adaptive and fitted, self.solver_title)
        self.field_rows["tolerance"].winfo_children()[0].configure(
            text="Tolerância linear" if transient else "Tolerância SIMPLE")
        self.field_rows["iterations"].winfo_children()[0].configure(
            text="Trocas CFD–DEM" if coupled else "Intervalos de saída" if transient and regime != "transient" else
            "Passos de tempo" if transient else "Iterações máximas")
        model = self._option("flow_model", FLOW_MODELS, "laminar")
        solver = "CFD–DEM" if coupled else "pimpleFoam" if transient else "simpleFoam"
        item=FLOW_CATALOG[model]
        family='URANS' if item.family=='RANS' and transient else item.family
        self.solver_name.set(solver if model == "laminar" else f"{solver} · {family}")
        reason=availability(item,planar=planar,version=self.backend.version,coupled=coupled)
        self.model_help.configure(text=f'Custo típico: {item.cost_label.lower()} · ordem aproximada. {item.description} '+reason)
        gpu_available = bool(getattr(self.backend, "gpu_bashrc", "") and self.backend.version == "2606")
        self.gpu_toggle.configure(state="normal" if is_open and not busy and (gpu_available or self.use_gpu.get())
                                  else "disabled")
        self.gpu_help.configure(text="Perfil GPU configurado · 1 núcleo" if gpu_available else
                                "Requer OpenFOAM v2606 compilado com GPU e configurado ao iniciar.")
        for key, (_, widget) in self.form.items():
            editable = is_open and not busy and (key != "nz" or not planar)
            if imported and (key in ("mode", "length", "height") or (key == "depth" and not planar)):
                editable = False
            widget.configure(state=("readonly" if key in ("mode", "method", "flow_model", "time_mode",
                                                           "gmsh_algorithm", "reconstruction") else "normal")
                             if editable else "disabled")
        if item.transient_only:
            self.form['time_mode'][1].configure(state='disabled')
        project_state = "normal" if is_open and not busy else "disabled"
        for widget in (self.fluid_button, self.rheology_button, self.mu_button, self.mesh_suggestion):
            widget.configure(state=project_state)
        self.rheology_button.configure(text=f"Reologia: {RHEOLOGY[self.rheology][0]}…")
        try:
            nu, rho = (float(self.form[key][0].get().replace(",", ".")) for key in ("viscosity", "density"))
            self.fluid_details.configure(text=f"Viscosidade dinâmica μ = {nu * rho:.6g} Pa·s")
        except ValueError:
            self.fluid_details.configure(text="")
        self.menus["Arquivo"].entryconfigure("Importar Gmsh / CAD / STL…",
                                             state="disabled" if busy else "normal")
        for entry in ("Salvar", "Salvar projeto ZIP…", "Exportar geometria / malha…"):
            self.menus["Arquivo"].entryconfigure(entry, state=project_state)
        self.menus["Scripts"].entryconfigure("Executar script de geometria…", state="disabled" if imported else project_state)
        self.menus["Editar"].entryconfigure("Condições de contorno…", state=project_state)
        self._set_export_state()
        self.generate_button.configure(state="normal" if is_open and not busy else "disabled")
        self.simulate_button.configure(text="Executar CFD–DEM" if coupled else "Executar simulação")
        self.simulate_button.configure(state="normal" if is_open and not busy and self.mesh_approved else "disabled")
        self.menus["Ajuda"].entryconfigure("Diagnóstico do OpenFOAM", state="disabled" if busy else "normal")
        self.mesh_cancel_button.configure(state="normal" if busy and self.operation == "mesh" else "disabled")
        self.cancel_button.configure(state="normal" if busy and self.operation in ("simulation", "coupled") else "disabled")
        self.stop_button.configure(state="normal" if busy and self.operation in ("simulation", "coupled") and not self.stop.is_set() else "disabled")

    def _show_report(self, item):
        self.case = item[0] if item else None
        project = self.mesh_viewport.project
        self._refresh_3d_views(project, self.case)
        mesh = (self.case / "constant/polyMesh" if self.case and project
                and project.geometry.planar and (project.mesh.method in ("ogrid", "local", "snappy2d", "gmsh") or
                                                 project.refinement_regions or project.mesh.refine_outer_walls) else None)
        try:
            self.mesh_viewport.set_mesh_result(mesh)
        except (OSError, ValueError) as error:
            self.mesh_viewport.set_mesh_result(None)
            self._put(self.console, f"Visualização da malha indisponível: {error}\n")
        self.mesh_approved = bool(item and item[1]["status"].startswith("Aprovada"))
        for key, display in self.mesh_metrics.items():
            value = item[1]["metrics"].get(key) if item else None
            display.set("—" if value is None else f"{value:,}".replace(",", ".") if isinstance(value, int)
                        else f"{value:.3f}".replace(".", ","))
        self.quality_title.set(item[1]["status"] if item else "Qualidade da malha")
        self.simulate_button.configure(state="normal" if self.mesh_approved and self.worker is None else "disabled")
        self.case_button.configure(state="normal" if self.case else "disabled")
        if not item:
            self._put(self.report, "Aguardando uma execução de checkMesh para esta configuração.", replace=True)
            return
        case, report = item
        lines = [case.name, ""]
        for key, value in report["metrics"].items():
            formatted = str(value) if isinstance(value, int) else f"{value:.8g}"
            lines.append(f"{key}   {formatted}")
        total = report["metrics"].get("Células", 0)
        for kind, count in report["cell_types"].items():
            lines.append(f"{kind}   {count}" + (f" ({100 * count / total:.2f}%)" if total else ""))
        if report["failed_checks"] is not None:
            lines.append(f"Verificações reprovadas   {report['failed_checks']}")
        if report["messages"]:
            lines.extend(["", *report["messages"]])
        self._put(self.report, "\n".join(lines), replace=True)

    def _refresh_3d_views(self, project, case):
        volume = project is not None and not project.geometry.planar
        imported = project is not None and project.external is not None
        cad = imported or (volume and project.mesh.method == "gmsh3d")
        key = (self.path, project.geometry, project.parts) if cad else None
        if key != self.cad_mesh_key:
            self.cad_mesh_key = key
            self.cad_mesh = self.cad_surface_path = None
            self.cad_patch_roles = {}
            self._physics_surface_cache.clear()
            self._physics_surface_key = None
            self.cad_boundary_view.surface = None
        mesh = case / "constant/polyMesh" if case and (volume or imported) else None
        if mesh != self.mesh_surface_path:
            self.mesh_surface_path = mesh
            self.mesh_volume.surface = None
            self.mesh_volume_data = None
            if mesh:
                try:
                    data = read_data(self.root, "Carregando malha 3D", VolumeMesh, mesh)
                    self.mesh_volume_data = data
                    self.mesh_volume.bounds = data.low, data.high
                    self.mesh_volume.wire = self.mesh_edges.get()
                    manifest = case / "snappy_obstacles.json"
                    names = json.loads(manifest.read_text(encoding="utf-8")) if manifest.is_file() else None
                    original = read_data(self.root, "Carregando geometria", Project.load, case / "input.json")
                    self.mesh_obstacles = obstacle_boundaries(data, original, names)
                    self.mesh_obstacle_summary.set("\n".join(
                        f"{name}: {sum(len(data.patches[p]) for p in found):,} faces ({', '.join(found)})"
                        if found else f"{name}: nenhuma face reconhecida"
                        for name, found in self.mesh_obstacles
                    ) or "Nenhuma parede de obstáculo identificada.")
                    self.mesh_section_mode.set("Superfície")
                    self._draw_mesh_section()
                    if imported and not volume:
                        self.mesh_volume.orient("XY")
                    if cad:
                        rows = json.loads((case / "volume_patches.json").read_text(encoding="utf-8"))
                        self.cad_patch_roles = {name: role for name, role, _ in rows}
                        self.cad_mesh = data
                        self.cad_surface_path = mesh
                        self._physics_surface_key = None
                        self._physics_surface_cache.clear()
                        self.cad_boundary_view.bounds = data.low, data.high
                except (OSError, ValueError, KeyError, IndexError) as error:
                    self._put(self.console, f"Vista 3D indisponível: {error}\n")
            self.mesh_volume.schedule()
        if imported and self.cad_mesh and volume:
            src = self.cad_surface_path
            view = self.import_geometry_view
            if getattr(view, "source", None) != src:
                view.source = src
                view.bounds = self.cad_mesh.low, self.cad_mesh.high
                view.surface = read_data(self.root, "Preparando superfície", self.cad_mesh.surface, patch_colors=True)
                view.colors = bytes.fromhex("82bd91") * len(self.cad_mesh.patches)
                view.caption = project.external["name"]
                view.orient("Iso" if volume else "XY")
            self.viewport.pack_forget()
            if not view.winfo_manager():
                view.pack(fill="both", expand=True, before=self.solid_help)
        else:
            self.import_geometry_view.pack_forget()
            if not self.viewport.winfo_manager():
                self.viewport.pack(fill="both", expand=True, before=self.solid_help)
            self._imported_refinement_context(project)
            self.viewport.schedule()
        if cad and self.cad_patch_roles:
            if not self.import_groups.winfo_manager():
                self.import_groups.pack(anchor="w", pady=4, before=self.cad_boundary_view
                                        if self.cad_boundary_view.winfo_manager() else self.boundary_view
                                        if self.boundary_view.winfo_manager() else None)
        else:
            self.import_groups.pack_forget()
        if (volume or imported) and mesh and self.mesh_volume_data:
            self.mesh_viewport.pack_forget()
            if not self.mesh_sections.winfo_manager():
                self.mesh_sections.pack(fill="x")
            if not self.mesh_volume.winfo_manager():
                self.mesh_volume.pack(fill="both", expand=True)
        else:
            self.mesh_sections.pack_forget()
            self.mesh_volume.pack_forget()
            if not self.mesh_viewport.winfo_manager():
                self.mesh_viewport.pack(fill="both", expand=True)
        if not cad:
            self.cad_boundary_view.pack_forget()
            if not self.boundary_view.winfo_manager():
                self.boundary_view.pack(fill="both", expand=True)
            return
        self.boundary_view.pack_forget()
        if not self.cad_boundary_view.winfo_manager():
            self.cad_boundary_view.pack(fill="both", expand=True)
        if self.cad_mesh:
            roles = project.external.get("roles", {}) if imported else dict(project.volume_roles)
            self.cad_boundary_view.colors = b"".join(bytes.fromhex(BOUNDARY_COLORS[
                roles.get(name if imported else int(name.removeprefix("cad_")), self.cad_patch_roles[name])
                if name in self.cad_patch_roles else "wall"
            ][1:]) for name in self.cad_mesh.patches)
            self.cad_boundary_view.caption = "Clique numa face para configurar a fronteira"
            self._update_boundary_surface()
        else:
            self.cad_boundary_view.caption = "Gere a malha para selecionar as faces do CAD"
        self.cad_boundary_view.schedule()

    def _update_boundary_surface(self):
        data = self.cad_mesh
        if data is None:
            return
        names = tuple(name for name in data.patches if name in self.cad_patch_roles)
        self.boundary_patch_picker.configure(values=names)
        if self.boundary_patch.get() not in names and names:
            self.boundary_patch.set(names[0])
        mode = 'Todos os contornos' if self.form['mode'][0].get()=='2D' else self.physics_view_mode.get()
        obstacles = {p for _,found in getattr(self,"mesh_obstacles",()) for p in found}
        inside = obstacles or (set(names)-outer_patches(data))
        visible = ({self.boundary_patch.get()} if mode == "Face selecionada" else
                   inside if mode == "Só obstáculos" else inside or set(names) if mode == "Raio X" else set(names))
        visible &= set(names)
        key = (id(data),frozenset(visible))
        if key != self._physics_surface_key:
            self._physics_surface_key = key
            if key not in self._physics_surface_cache:
                if len(self._physics_surface_cache) >= 6:
                    self._physics_surface_cache.clear()
                self._physics_surface_cache[key] = read_data(self.root, "Preparando fronteiras", data.surface, patch_colors=True,only=visible)
            self.cad_boundary_view.surface = self._physics_surface_cache[key]
        self.cad_boundary_view.bounds = data.low,data.high
        lines=[]
        if mode == "Raio X":
            for axis in range(3):
                others=[k for k in range(3) if k!=axis]
                for u in (0,1):
                    for v in (0,1):
                        a=list(data.low); b=list(data.low)
                        a[others[0]]=b[others[0]]=(data.low,data.high)[u][others[0]]
                        a[others[1]]=b[others[1]]=(data.low,data.high)[v][others[1]]
                        b[axis]=data.high[axis]
                        lines.append((tuple(a),tuple(b)))
        self.cad_boundary_view.context_lines=tuple(lines)
        self.cad_boundary_view.caption=("Nenhum obstáculo identificado; selecione um grupo na lista" if not visible else
                                       f"{self.boundary_patch.get()} · {mode}" if mode=="Face selecionada" else
                                       f"{mode} · clique para configurar")
        self.cad_boundary_view.schedule()

    def _periodic_dialog(self, initial=None):
        if not self.path or self.worker:
            return
        cad = self.external is not None or self.form["method"][0].get() == MESH_METHODS["gmsh3d"]
        if cad and self.cad_mesh is None:
            self.boundary_hint.set("Gere a malha Gmsh uma vez para identificar as faces; depois configure o par periódico.")
            return
        if cad:
            choices = {name:("external",name) if self.external else ("cad",int(name.removeprefix("cad_")))
                       for name in self.cad_patch_roles}
        else:
            from .boundary_view import planar_boundaries
            project=self._input(mesh_only=True)
            choices={caption:key for key,caption,_,_ in planar_boundaries(project) if key[0] in ("box","profile")}
            if not project.geometry.planar:
                choices={label:("box",i) for i,label in enumerate(("X−","X+","Y−","Y+","Z−","Z+"))}
        if len(choices)<2:
            return
        dialog,panel=panel_for(self.root,"Periodicidade por translação")
        first,second=tk.StringVar(),tk.StringVar()
        for caption,var in (("Primeira fronteira",first),("Fronteira parceira",second)):
            ttk.Label(panel,text=caption).pack(anchor="w")
            ttk.Combobox(panel,textvariable=var,values=tuple(choices),state="readonly",width=38).pack(fill="x",pady=(2,7))
        first.set(initial if initial in choices else next(iter(choices)))
        second.set(next(name for name in choices if name!=first.get()))
        error=tk.StringVar()
        ttk.Label(panel,text="As faces devem coincidir por translação e ter normais opostas. "
                  "Após aplicar, gere novamente a malha. MSH já pronto precisa ter faces conformes.",wraplength=370).pack(anchor="w",pady=7)
        ttk.Label(panel,textvariable=error,wraplength=370).pack(anchor="w")
        if self.patch_pairs:
            ttk.Label(panel,text="Pares atuais: " + "; ".join(f"{a} ↔ {b}" for a,b,_ in self.patch_pairs),wraplength=370).pack(anchor="w",pady=5)
        @self._as_undoable
        def apply():
            try:
                a,b=first.get(),second.get()
                if a==b:
                    raise ValueError("Escolha duas fronteiras diferentes.")
                if cad:
                    shift=translated_pair(self.cad_mesh,a,b)
                    if self.external and self.external["name"].lower().endswith(".msh"):
                        from .periodic import order_faces
                        groups={name:[(0,self.cad_mesh.faces[i]) for i in self.cad_mesh.patches[name]] for name in (a,b)}
                        order_faces(groups,self.cad_mesh.points,((a,b,shift),))
                    removed={n for x,y,_ in self.patch_pairs if a in (x,y) or b in (x,y) for n in (x,y)}
                    pairs=tuple(row for row in self.patch_pairs if a not in row[:2] and b not in row[:2])+((a,b,shift),)
                    proposed=self._input(mesh_only=True)
                    if self.external:
                        roles={**self.external.get("roles",{}),**{n:"wall" for n in removed},a:"cyclic",b:"cyclic"}
                        proposed=replace(proposed,external={**self.external,"roles":roles},patch_pairs=pairs)
                    else:
                        roles={**dict(self.volume_roles),**{int(n.removeprefix("cad_")):"wall" for n in removed},
                               int(a.removeprefix("cad_")):"cyclic",int(b.removeprefix("cad_")):"cyclic"}
                        proposed=replace(proposed,volume_roles=tuple(sorted(roles.items())),patch_pairs=pairs)
                    self.patch_pairs=proposed.patch_pairs
                    self.external,self.volume_roles=proposed.external,proposed.volume_roles
                else:
                    key_a,key_b=choices[a],choices[b]
                    if key_a[0]=="box":
                        if key_b[1] != key_a[1]^1:
                            raise ValueError("Escolha as duas faces opostas do mesmo eixo.")
                        self.boundary_roles=self.boundary_roles.update(key_a[1],"cyclic")
                    else:
                        profile=self.profile
                        roles=list(profile.roles); pairs=[]
                        for x,y in profile.pairs:
                            if key_a[1] in (x,y) or key_b[1] in (x,y):
                                roles[x]=roles[y]="wall"
                            else:
                                pairs.append((x,y))
                        roles[key_a[1]]=roles[key_b[1]]="cyclic"
                        self.profile=replace(profile,roles=tuple(roles),pairs=tuple(pairs)+((key_a[1],key_b[1]),))
                self.boundary_hint.set("Par periódico configurado. Salve e gere novamente a malha.")
                self._schedule_preview()
                dialog.destroy()
            except ValueError as exc:
                error.set(str(exc))
        ttk.Button(panel,text="Aplicar par periódico",style="Accent.TButton",command=apply).pack(anchor="e")

    def _pick_cad_face(self, index, event):
        if self.cad_mesh is None or not 0 <= index < len(self.cad_mesh.patches):
            return
        name = tuple(self.cad_mesh.patches)[index]
        self.boundary_patch.set(name)
        if self.external:
            if name in self.cad_patch_roles:
                role = self.external.get("roles", {}).get(name, self.cad_patch_roles[name])
                self._pick_boundary((("external", name), name, role), event)
            return
        tag = int(name.removeprefix("cad_"))
        role = dict(self.volume_roles).get(tag, self.cad_patch_roles[name])
        self._pick_boundary((("cad", tag), f"Face {tag}", role), event)

    def _show_solution(self, item):
        if self.mode == "cfdem":
            self._show_coupled_result(item)
            return
        self.coupled_result = None
        self.dem_history_button.pack_forget()
        previous = getattr(self, "solution_case", None)
        self.solution_case = item[0] if item else None
        self.solution_reconstruction = item[1].get("reconstruction") if item else None
        self.solution_button.configure(state="normal" if item else "disabled")
        self._set_export_state()
        self.field_viewer.set_case(self.solution_case, item[1]["time"] if item else None)
        if self.tabs.select() == str(self.results):
            self.field_viewer.load()
        if self.solution_case != previous and self.worker is None:
            self.solver_history = SolverHistory()
            self.run_tolerance = self.run_courant = None
            if item:
                try:
                    flow = read_data(self.root, "Carregando configuração", Project.load, self.solution_case / "input.json").flow
                    self.solver_history = read_data(self.root, "Lendo histórico do solver", load_solver_history, self.solution_case, flow)
                    self.residual_plot.transient = flow.transient
                    self.run_tolerance = None if flow.transient else flow.tolerance
                    self.run_courant = flow.max_courant if flow.courant_controlled else None
                except (OSError, KeyError, ValueError) as error:
                    self._put(self.console, f"Histórico indisponível: {error}\n")
            self._update_solver_graph()
        if not item:
            message = ("Aguardando a simulação desta configuração." if self.mesh_approved
                       else "Gere e verifique a malha para iniciar a simulação.")
            if self.worker is None:
                self.solver_state.set(message)
            self._put(self.solution, message, replace=True)
            return
        case, result = item
        transient = result.get("transient", result.get("regime") == "transient")
        status = ("Simulação parada com resultados parciais" if result.get("stopped") else "Simulação transiente concluída" if transient else
                  "Convergência atingida" if result["converged"] else "Convergência não confirmada pelo solver")
        stamp = f"t = {result['time']} s" if transient else f"iteração {result['time']}"
        if self.worker is None:
            self.solver_state.set(f"{status} · {stamp}")
        lines = [status, f"Último resultado gravado · {stamp}", case.name, ""]
        if self.solution_reconstruction and self.solution_reconstruction.get('mode')=='decomposed':
            lines.extend([f"Leitura direta MPI · {self.solution_reconstruction['frames']} instantes · sem reconstrução",''])
        elif self.solution_reconstruction:
            frames = self.solution_reconstruction["frames"]
            lines.extend([f"Tempos reconstruídos no FoamStudio: {frames}",
                          "Série completa no ParaView: Case Type → Decomposed Case → Apply.", ""])
        lines.extend(f"{name}   {value:.8g}" for name, value in result["metrics"].items())
        if result["residuals"]:
            lines.extend(["", "Resíduos iniciais do último passo" if transient else "Resíduos iniciais da última iteração"])
            lines.extend(f"{name}   {value:.4g}" for name, value in result["residuals"].items())
        self._put(self.solution, "\n".join(lines), replace=True)

    def _set_export_state(self):
        state = "normal" if self.solution_case and self.worker is None else "disabled"
        self.export_button.configure(state=state)
        self.paraview_button.configure(state=state)
        self.menus["Arquivo"].entryconfigure("Exportar resultados…", state=state)

    def _show_coupled_result(self, item):
        previous = self.coupled_result
        self.coupled_result = item[0] if item else None
        self.solution_case = self.coupled_result / "CFD" if item else None
        self.solution_reconstruction = None
        self.solution_button.configure(state="normal" if item else "disabled")
        self._set_export_state()
        if item:
            _, result = item
            cfd = self.solution_case
            if previous != self.coupled_result or self.field_viewer.case != cfd:
                times = read_data(self.root, "Buscando instantes", CaseFields, cfd).times
                selected_reconstruction = result.get("reconstruction_mode") in ("latest", "sample")
                if selected_reconstruction:
                    times = [time for time in times if float(time) > 0]
                try:
                    self.dem_trajectory = read_data(self.root, "Lendo trajetórias DEM", particle_trajectory, self.coupled_result, times, result.get("dem_dt_s"))
                except (OSError, ValueError) as error:
                    self.dem_trajectory = {}
                    self._put(self.console, f"Trajetórias DEM indisponíveis: {error}\n")
                positions = read_data(self.root, "Carregando partículas", particle_positions, cfd, [time for time in times if time not in self.dem_trajectory])
                positions.update({time: tuple(point.position for point in points)
                                  for time, points in self.dem_trajectory.items()})
                if result.get("initial_positions_m") and "0" in times:
                    positions.setdefault("0", tuple(tuple(point) for point in result["initial_positions_m"]))
                diameter = result.get("diameter_m", 0.0)
                planar = result.get("planar")
                if planar is None:
                    model = self.coupled_result / "input.json"
                    planar = model.is_file() and read_data(self.root, "Carregando geometria", Project.load, model).geometry.planar
                self.field_viewer.set_case(cfd, result["cfd_output"], native_volume=not planar, native_planar=planar,
                                           markers=positions, marker_radius=diameter / 2,
                                           skip_initial=selected_reconstruction)
            if self.tabs.select() == str(self.results):
                self.field_viewer.load()
            self.dem_history_button.pack(side="bottom", anchor="e", pady=(6, 0))
            speed = result["particle_velocity_m_s"][1]
            final_count = result.get("particles_final", len(self.field_viewer.markers.get(result["cfd_output"], ())))
            label = "Vy do centro de massa" if result.get("velocity_statistic") == "center_of_mass" else "Vy da partícula"
            final_line = f"{label} no instante final: {speed:.6g} m/s" if final_count else "Sem partículas no quadro final."
            state = "parado com resultados parciais" if result.get("stopped") else "concluído"
            exchanges = (f"{result.get('exchanges_completed', '?')} de {result['exchanges']}" if result.get("stopped")
                         else str(result["exchanges"]))
            message = (f"CFD–DEM {state} em t = {result['cfd_output']} s\n"
                       f"{exchanges} trocas · {result['cells']:,} células\n"
                       f"{result.get('particles_inserted', result['particles'])} inseridas · {final_count} no quadro final\n"
                       + (f"{result['insertions_skipped']} inserções omitidas por local ocupado.\n" if result.get('insertions_skipped') else "")
                       + final_line)
            if result.get('reconstruction_mode')=='decomposed':
                message+=f"\nLeitura direta MPI · {result.get('available_frames',0)} instantes · sem reconstrução"
            elif "reconstructed_frames" in result:
                message += f"\nQuadros CFD reconstruídos: {result['reconstructed_frames']}"
            if result.get("solver") and result.get("coupling_mode") in COUPLING_LABELS:
                message += f"\n{result['solver']} · {COUPLING_LABELS[result['coupling_mode']]}"
                if result.get("particle_geometry") == "cylinder2d":
                    message += " · Cilindros 2D"
        else:
            self.dem_trajectory = {}
            self.dem_history_button.pack_forget()
            self.field_viewer.set_case(None)
            message = ("Aguardando o resultado acoplado deste projeto." if self.mesh_approved
                       else "Gere e verifique a malha na aba Malha.")
        self._put(self.solution, message, replace=True)
        if self.worker is None:
            self.solver_state.set(message.splitlines()[0])

    def _show_dem_history(self):
        if not self.coupled_result:
            return
        try:
            rows = dem_samples(self.coupled_result / "DEM/post/velocity.txt")
        except (OSError, ValueError) as error:
            messagebox.showerror("Histórico DEM", str(error), parent=self.root)
            return
        _, panel = panel_for(self.root, "Velocidades DEM")
        series = {"Resumo da execução": rows}
        if self.dem_trajectory:
            series = {"Centro de massa": rows}
            for time, points in self.dem_trajectory.items():
                for point in points:
                    series.setdefault(f"Partícula {point.identifier}", []).append((float(time), *point.velocity))
        choice = ttk.Combobox(panel, values=tuple(series), state="readonly")
        choice.current(0)
        choice.pack(anchor="w", pady=(0, 5))
        text = self._text(panel, width=57, height=15)

        def display(_event=None):
            self._put(text, "Tempo (s)           Vx           Vy           Vz (m/s)\n" +
                      "".join(f"{row[0]:10.6g} {row[1]:12.6g} {row[2]:12.6g} {row[3]:12.6g}\n"
                              for row in series[choice.get()]), replace=True)

        choice.bind("<<ComboboxSelected>>", display)
        display()

    def _edit_dem_settings(self):
        dialog, panel = panel_for(self.root, "Partículas e acoplamento")
        dem = self.dem_settings or DemSettings()
        automatic, manual = "Automática pela malha", "Posições definidas"
        mode = tk.StringVar(master=dialog, value=manual if dem.positions_for_insertion else automatic)
        entries = ttk.Frame(panel)
        entries.pack(fill="x")
        ttk.Label(entries, text="Inserção inicial").grid(row=0, column=0, sticky="w", padx=(0, 10), pady=3)
        selector = ttk.Combobox(entries, textvariable=mode, values=(automatic, manual) if dem.positions_m else (automatic,),
                                width=24, state="readonly")
        selector.grid(row=0, column=1, sticky="ew", pady=3)
        values = {}
        widgets = {}
        for row, (key, label, value) in enumerate((
            ("particles", "Quantidade de partículas", dem.particles), ("diameter", "Diâmetro (µm)", dem.diameter_um),
            ("density", "Densidade (kg/m³)", dem.density), ("young", "Módulo de Young (Pa)", dem.young_pa),
            ("poisson", "Coeficiente de Poisson", dem.poisson), ("substeps", "Passos DEM por troca", dem.substeps),
            ("profile", "Perfil CFDEM no Ubuntu", self.settings.get("cfdem_profile", "")),
        ), start=1):
            ttk.Label(entries, text=label).grid(row=row, column=0, sticky="w", padx=(0, 10), pady=3)
            field = values[key] = tk.StringVar(master=dialog, value=value)
            widget = widgets[key] = ttk.Entry(entries, textvariable=field, width=26)
            widget.grid(row=row, column=1, sticky="ew", pady=3)
        layout_hint = tk.StringVar(master=dialog)
        coupling = tk.StringVar(master=dialog, value=COUPLING_LABELS[dem.coupling])
        row = entries.grid_size()[1]
        ttk.Label(entries, text="Acoplamento").grid(row=row, column=0, sticky="w", padx=(0, 10), pady=3)
        ttk.Combobox(entries, textvariable=coupling, values=tuple(COUPLING_LABELS.values()), state="readonly",
                     width=31).grid(row=row, column=1, sticky="ew", pady=3)
        ttk.Label(panel, textvariable=layout_hint,
                  wraplength=410).pack(anchor="w", pady=6)
        ttk.Label(panel, text="O DEM segue as faces periódicas do CFD em X/Y/Z.",
                  wraplength=440).pack(anchor="w",pady=(0,5))
        details = tk.StringVar(master=dialog)
        ttk.Label(panel, textvariable=details, wraplength=440, justify="left").pack(anchor="w", pady=(0, 8))

        def read():
            numbers = {key: var.get().strip().replace(",", ".") for key, var in values.items() if key != "profile"}
            return replace(dem, diameter_um=float(numbers["diameter"]), density=float(numbers["density"]),
                           substeps=int(numbers["substeps"]),
                           particles=len(dem.positions_m) if mode.get() == manual else int(numbers["particles"]),
                           young_pa=float(numbers["young"]), poisson=float(numbers["poisson"]),
                           use_positions=mode.get() == manual,
                           coupling=next(key for key, label in COUPLING_LABELS.items() if label == coupling.get()))

        def diagnose(use_suggestion=False):
            try:
                settings = read()
                project = self._input()
                flow = project.flow
                report = self._load_report(project)
                metrics = report[1].get("metrics", {}) if report else {}
                volume = metrics.get("Volume mínimo (m³)")
                thickness = project.geometry.depth if project.geometry.planar else None
                cylinder = thickness and settings.coupling in ("auto", "resolved")
                estimate = dem_sizing(settings, cfd_dt=flow.delta_t, inlet_speed=flow.inlet_speed,
                                      kinematic_viscosity=flow.viscosity, fluid_density=flow.density,
                                      min_cell_volume=volume, cylinder_thickness=thickness if cylinder else None,
                                      gravity_m_s2=math.hypot(*project.gravity_settings.vector))
                regime = "resolved" if cylinder else settings.coupling
                if volume:
                    regime, size_ratio, _, _, _ = coupling_regime(settings, flow.density, volume, thickness=thickness)
                limit = 0.1 * min(estimate.rayleigh, estimate.hertz) if regime == "resolved" else estimate.step_limit
                substeps = max(1, math.ceil(flow.delta_t / limit))
                if use_suggestion:
                    values["substeps"].set(str(substeps))
                current = flow.delta_t / (substeps if use_suggestion else settings.substeps)
                lines = [f"Regime previsto: {COUPLING_LABELS[regime]}",
                         f"Passo DEM atual {current:.3g} s · sugerido até {limit:.3g} s ({substeps:,} subpassos)."]
                if cylinder:
                    lines.append("Cilindros atravessam a espessura da malha e se movem no plano XY. "
                                 "Confirme a estimativa de passo reduzindo o passo DEM.")
                    if volume:
                        lines.append(f"Menor célula no plano · Δeq/dp = {size_ratio:.3g}. "
                                     "Refine a malha ao redor do cilindro e compare os resultados.")
                elif regime == "resolved":
                    lines.append("Use células suficientemente finas ao redor da esfera.")
                else:
                    lines.append(f"Troca CFD–DEM atual {flow.delta_t:.3g} s · referência conservadora {estimate.exchange_limit:.3g} s.")
                    if project.geometry.planar and regime in ("one_way", "two_way"):
                        lines.append("Este modelo usa esferas. Selecione Automático para cilindros 2D.")
                if estimate.volume_ratio is not None and regime != "resolved":
                    ratio = estimate.volume_ratio
                    status = ("Célula pequena para o modelo não resolvido." if ratio < 3 else
                              "Célula muito maior que a partícula. Revise a resolução local do escoamento." if ratio > 10000 else
                              "O volume mínimo passa na triagem do CFDEM.")
                    lines.extend((f"Menor célula/partícula: Vc/Vp = {ratio:.3g}, Δeq/dp = {estimate.cell_ratio:.3g}.",
                                  f"Courant estimado da troca: {estimate.estimated_courant:.3g}. {status}"))
                elif not volume:
                    lines.append("Gere e verifique a malha para obter o volume mínimo das células.")
                details.set("\n".join(lines))
            except (ValueError, ArithmeticError) as error:
                details.set(f"Revise os parâmetros para calcular a sugestão. {error}")

        def apply():
            try:
                settings = read()
                profile = values["profile"].get().strip()
                if profile and not profile.startswith("/"):
                    raise ValueError("Informe o caminho absoluto do perfil no Ubuntu.")
            except ValueError as error:
                messagebox.showerror("Partícula e acoplamento", str(error), parent=dialog)
                return
            self.dem_settings = settings
            self.settings["cfdem_profile"] = profile
            self._persist_settings()
            dialog.destroy()
            self._schedule_preview()

        actions = ttk.Frame(panel)
        actions.pack(fill="x")
        ttk.Button(actions, text="Usar passo sugerido", command=lambda: diagnose(True)).pack(side="left")
        ttk.Button(actions, text="Aplicar", style="Accent.TButton", command=apply).pack(side="right")
        for key, value in values.items():
            if key != "profile":
                value.trace_add("write", lambda *_: diagnose())
        coupling.trace_add("write", lambda *_: diagnose())
        automatic_count = str(dem.particles)

        def change_mode(_event=None):
            nonlocal automatic_count
            if mode.get() == manual:
                automatic_count = values["particles"].get()
                values["particles"].set(str(len(dem.positions_m)))
                widgets["particles"].configure(state="disabled")
                layout_hint.set("Cada posição gera uma partícula. Escolha a inserção automática para digitar a quantidade.")
            else:
                widgets["particles"].configure(state="normal")
                values["particles"].set(automatic_count)
                layout_hint.set("A quantidade é livre dentro das células disponíveis. As posições manuais ficam salvas.")

        selector.bind("<<ComboboxSelected>>", change_mode)
        change_mode()

    def _edit_dem_layout(self):
        try:
            project = self._input(mesh_only=True)
            mesh_case = self._load_report(project) if self.path else None
            project = snappy_case_project(project)
            needs_mesh = project.mesh.method in ("gmsh3d", "external") and mesh_case is None
            ports = [] if needs_mesh else [name for name, role, _ in simulation_boundary_specs(
                mesh_case[0] if mesh_case else None, project) if role in ("inlet", "outlet")]
        except (OSError, ValueError) as error:
            messagebox.showerror("Posições e saídas DEM", str(error), parent=self.root)
            return
        current = self.dem_settings or DemSettings()
        dialog, panel = panel_for(self.root, "Posições e saídas DEM")
        dims = "X Y, ou X Y Z" if project.geometry.planar else "X Y Z"
        planar_hint = ""
        if project.geometry.planar and current.coupling in ("auto", "resolved"):
            dims = "X Y"
            planar_hint = "\nO cilindro fica centralizado na espessura da malha."
        ttk.Label(panel, text=f"Posições iniciais em metros ({dims}), uma por linha.\nVazio usa a inserção automática.{planar_hint}",
                  justify="left").pack(anchor="w", pady=(0, 6))
        editor = tk.Text(panel, width=46, height=7, background=self.console.cget("background"),
                         foreground=self.console.cget("foreground"), insertbackground=self.console.cget("foreground"))
        editor.pack(fill="both", expand=True)
        editor.insert("1.0", "\n".join(" ".join(f"{value:.15g}" for value in point) for point in current.positions_m))
        ttk.Label(panel, text="Fronteiras por onde o DEM pode sair", style="Section.TLabel").pack(anchor="w", pady=(10, 5))
        port_list = tk.Listbox(panel, selectmode="multiple", exportselection=False, height=max(1, min(5, len(ports))),
                               background=self.console.cget("background"), foreground=self.console.cget("foreground"))
        port_list.pack(fill="x")
        allowed = set(ports if current.exit_patches is None else current.exit_patches)
        for index, name in enumerate(ports):
            port_list.insert("end", name)
            if name in allowed:
                port_list.selection_set(index)
        note = ("Gere a malha para listar as entradas e saídas." if needs_mesh else
                "Os portos desmarcados funcionam como paredes para o DEM. O contorno do fluido é preservado.")
        ttk.Label(panel, text=note, wraplength=390).pack(anchor="w", pady=6)

        def apply():
            try:
                lines = (line.split("#", 1)[0].split() for line in editor.get("1.0", "end-1c").splitlines())
                points = tuple(tuple(float(value.replace(",", ".")) for value in line) for line in lines if line)
                if not project.geometry.planar and any(len(point) != 3 for point in points):
                    raise ValueError("No CFD 3D, informe X Y Z para cada partícula.")
                exits = current.exit_patches if needs_mesh else tuple(ports[i] for i in port_list.curselection())
                use_positions = bool(points) and (current.use_positions or points != current.positions_m)
                changes = dict(positions_m=points, exit_patches=exits, use_positions=use_positions)
                if points != current.positions_m:
                    changes.update(insertion_pattern="mesh", insertion_mode="initial", insertion_events=())
                self.dem_settings = replace(current, **changes)
            except ValueError as error:
                messagebox.showerror("Posições e saídas DEM", str(error), parent=dialog)
                return
            dialog.destroy()
            self._schedule_preview()

        ttk.Button(panel, text="Aplicar", style="Accent.TButton", command=apply).pack(anchor="e")

    def _save_particle_template(self):
        name = filedialog.asksaveasfilename(parent=self.root, initialdir=self.workspace,
                                            title="Salvar exemplo de posições DEM", initialfile="particulas.py",
                                            defaultextension=".py", filetypes=[("Script Python", "*.py")])
        if name:
            try:
                Path(name).write_text(PARTICLE_TEMPLATE, encoding="utf-8")
            except OSError as error:
                messagebox.showerror("Salvar exemplo", str(error), parent=self.root)

    def _save_insertion_template(self):
        name = filedialog.asksaveasfilename(parent=self.root, initialdir=self.workspace,
                                           title="Salvar inserção programada", initialfile="insercao.py",
                                           defaultextension=".py", filetypes=[("Script Python", "*.py")])
        if name:
            try:
                Path(name).write_text(INSERTION_TEMPLATE, encoding="utf-8")
            except OSError as error:
                messagebox.showerror("Salvar exemplo", str(error), parent=self.root)

    def _apply_particle_script(self):
        try:
            project = self._input()
        except ValueError as error:
            messagebox.showerror("Script de partículas", str(error), parent=self.root)
            return
        name = filedialog.askopenfilename(parent=self.root, initialdir=self.workspace,
                                          title="Executar script de partículas", filetypes=[("Script Python", "*.py")])
        if name:
            def generate():
                return run_particle_script(Path(name), project, lambda line: self.events.put(("log", line)),
                                           self.cancel, workspace=self.workspace).dem

            self._start("particle_script", generate)

    def _load_solution(self, project):
        if project and self.mesh_approved:
            try:
                if self.mode == "cfdem":
                    return read_data(self.root, "Buscando resultados CFD–DEM", latest_coupled_result, self.case, project)
                return read_data(self.root, "Buscando resultados", latest_simulation, self.case, project)
            except (OSError, ValueError) as error:
                self._put(self.console, f"Resultado indisponível: {error}\n")
        return None

    def _load_report(self, project):
        try:
            return read_data(self.root, "Buscando malha", latest_report, self.path, project, self.backend.version)
        except (OSError, ValueError) as error:
            self._put(self.console, f"Relatório indisponível: {error}\n")
            return None

    def _put(self, widget, text, replace=False):
        widget.configure(state="normal")
        if replace:
            widget.delete("1.0", "end")
        widget.insert("end", text)
        widget.see("1.0" if replace else "end")
        widget.configure(state="disabled")

    def set_theme(self):
        background, panel, text, muted, accent, active, border, ink = (
            ("#151B1A", "#202927", "#DCE5DD", "#a6b6a9", "#EDA56B", "#314638", "#3b4940", "#2e1b0e") if self.dark else
            ("#F5F5EF", "#eaece3", "#293B30", "#53685a", "#B95D21", "#dce8db", "#c7d2c6", "#ffffff")
        )
        focus = "#82BD91" if self.dark else "#3D8050"
        self.style.configure("Brand.TLabel", background=panel, foreground=focus, font=("Segoe UI", 14, "bold"))
        self.root.configure(background=background)
        self.solver_canvas.configure(background=background)
        self.style.configure(".", background=background, foreground=text, font=("Segoe UI", 10),
                             bordercolor=background, lightcolor=background, darkcolor=background, focuscolor=focus)
        self.style.configure("Header.TFrame", background=panel)
        self.style.configure("Metric.TFrame", background=panel)
        self.style.configure("MetricCaption.TLabel", background=panel, foreground=muted, font=("Segoe UI", 9))
        self.style.configure("MetricValue.TLabel", background=panel, foreground=text,
                             font=("Segoe UI Variable", 17, "bold"))
        self.style.configure("RailCaption.TLabel", background=panel, foreground=muted, font=("Segoe UI", 8, "bold"))
        self.style.configure("Page.TLabel", foreground=text, font=("Segoe UI Variable", 25, "bold"))
        self.style.configure("Section.TLabel", foreground=muted, font=("Segoe UI Variable", 10, "bold"))
        self.style.configure("Muted.TLabel", foreground=muted)
        self.style.configure("SectionNav.TFrame", background=panel)
        self.style.configure("Section.TNotebook", borderwidth=0)
        self.style.configure("Section.TButton", background=panel, foreground=muted, padding=(16, 10), anchor="center", font=("Segoe UI", 10))
        self.style.map("Section.TButton", background=[("active", active)], foreground=[("active", text)])
        self.style.configure("Selected.Section.TButton", background=focus, foreground=background,
                             padding=(16, 10), font=("Segoe UI", 10, "bold"), anchor="center")
        self.style.map("Selected.Section.TButton", background=[("active", focus)], foreground=[("active", background)])
        self.style.configure("Status.TLabel", background=panel, foreground=muted)
        self.style.configure("TButton", padding=(11, 6), background=panel, foreground=text, relief="flat",
                             borderwidth=0, bordercolor=panel, lightcolor=panel, darkcolor=panel)
        self.style.map("TButton", background=[("active", active)], foreground=[("disabled", muted)],
                       bordercolor=[("focus", focus), ("active", active)], lightcolor=[], darkcolor=[])
        self.style.configure("Accent.TButton", foreground=ink, background=accent, font=("Segoe UI", 10, "bold"),
                             padding=(12, 8))
        self.style.map("Accent.TButton", background=[("disabled", panel), ("active", accent)],
                       foreground=[("disabled", muted), ("active", ink)])
        self.style.configure("Rail.TButton", anchor="w", padding=(14, 9), relief="flat", borderwidth=0,
                             background=panel, lightcolor=panel, darkcolor=panel)
        self.style.configure("Selected.Rail.TButton", background=active, foreground="#82BD91" if self.dark else "#3D8050",
                             font=("Segoe UI Variable", 10, "bold"))
        self.style.map("Selected.Rail.TButton", background=[("active", active)])
        self.style.configure("Menu.TMenubutton", background=panel, foreground=text, padding=(10, 5),
                             borderwidth=0, arrowcolor=muted, lightcolor=panel, darkcolor=panel)
        self.style.map("Menu.TMenubutton", background=[("active", active)])
        for menu in (*self.menus.values(), *self.cad_menus, self.boundary_menu):
            menu.configure(background=panel, foreground=text, activebackground=active, activeforeground=text,
                           disabledforeground=muted, borderwidth=0, relief="flat")
        self.style.configure("TEntry", fieldbackground=panel, foreground=text, insertcolor=text,
                             padding=(7, 4), bordercolor=panel, lightcolor=panel, darkcolor=panel)
        self.style.configure("TCombobox", fieldbackground=panel, foreground=text, arrowcolor=text,
                             padding=(7, 4), bordercolor=panel, lightcolor=panel, darkcolor=panel, background=panel)
        self.style.configure("TSpinbox", fieldbackground=panel, foreground=text, arrowcolor=text,
                             bordercolor=panel, lightcolor=panel, darkcolor=panel, background=panel)
        for control in ("TEntry", "TCombobox", "TSpinbox"):
            self.style.map(control, bordercolor=[("focus", focus), ("!focus", panel)],
                           lightcolor=[], darkcolor=[])
        self.style.map("TCombobox", fieldbackground=[("readonly", panel), ("disabled", background)],
                       foreground=[("readonly", text), ("disabled", muted)])
        self.style.map("TSpinbox", fieldbackground=[("readonly", panel), ("disabled", background)])
        self.style.configure("TNotebook", borderwidth=0, tabmargins=0)
        self.style.map("TNotebook.Tab", background=[("selected", focus), ("active", active)],
                       foreground=[("selected", background), ("!selected", muted)])
        self.style.configure("TNotebook.Tab", padding=(18, 10), foreground=text, borderwidth=0)
        self.style.configure("Workspace.TNotebook", borderwidth=0)
        self.style.configure("Treeview", background=panel, fieldbackground=panel, foreground=text, rowheight=29, borderwidth=0)
        self.style.configure("Treeview.Heading", background=active, foreground=text, padding=(8, 5), borderwidth=0)
        self.style.configure("TCheckbutton", indicatorbackground=panel, indicatorforeground=focus)
        self.style.map("TCheckbutton", indicatorbackground=[("selected", panel), ("!selected", panel)])
        self.style.configure("Vertical.TScrollbar", background=active, troughcolor=background, arrowcolor=muted,
                             bordercolor=background, gripcount=0)
        self.style.configure("Horizontal.TScale", background=active, troughcolor=panel, bordercolor=border)
        self.style.configure("Console.TPanedwindow", background=background, sashthickness=3)
        self.console_handle.configure(background=panel)
        self._paint_console_handle()
        self.style.configure("Horizontal.TProgressbar", background=accent, troughcolor=background, bordercolor=background)
        for widget in (self.console, self.report, self.solution, self.cfdem_panel.console):
            widget.configure(background=panel, foreground=text, selectbackground=active)
        self.solid_list.configure(background=panel, foreground=text, selectbackground=active, selectforeground=text)
        self.root.option_add("*TCombobox*Listbox.background", panel)
        self.root.option_add("*TCombobox*Listbox.foreground", text)
        self.root.option_add("*TCombobox*Listbox.selectBackground", active)
        self.root.option_add("*TCombobox*Listbox.selectForeground", text)
        self.apply_view_theme()
        self.fluid_form.canvas.configure(background=background)
        self.geometry_form.canvas.configure(background=background)
        self.mesh_form.canvas.configure(background=background)
        self.region_list.configure(background=panel,foreground='#f26b73',selectbackground=active,selectforeground='#ff9ba1')
        self.gravity_panel.set_theme(self.dark)

    @property
    def view_dark(self):
        return self.dark

    def apply_view_theme(self):
        dark = self.view_dark
        for view in (self.viewport, self.mesh_viewport, self.boundary_view, self.residual_plot, self.field_viewer,
                     self.cfdem_panel.field_viewer):
            view.dark = dark
            view.redraw()
        for view in (self.mesh_volume, self.cad_boundary_view, self.import_geometry_view):
            view.dark = dark
            view.schedule()
        self.insertion_panel.set_theme(dark)

    def toggle_theme(self):
        self.dark = not self.dark
        self.settings["theme"] = "dark" if self.dark else "light"
        self._persist_settings()
        self.set_theme()

    def _persist_settings(self):
        try:
            write_json(self.preferences, self.settings)
        except OSError as error:
            self._put(self.console, f"Falha ao salvar preferências: {error}\n")

    def _refresh_recent(self):
        self.recent.configure(values=self.settings.get("recent", []))
        self.recent.set("Projetos recentes")

    def _open_recent(self, _event):
        candidate = self.recent.get()
        if self._can_switch():
            self._load(Path(candidate))
        self._refresh_recent()

    def _can_switch(self):
        if self.worker is not None:
            self.status.set("Aguarde a execução atual.")
            return False
        if self.path is not None:
            try:
                if self._input() == read_data(self.root, "Verificando projeto", Project.load, self.path):
                    return True
            except (OSError, ValueError):
                pass
            return messagebox.askyesno("Alterações pendentes", "Descartar as alterações ainda não salvas?")
        return True

    def _load(self, path):
        try:
            self.loading.show("Carregando projeto")
            project = read_data(self.root, "Carregando projeto", Project.load, path)
        except (OSError, ValueError) as error:
            messagebox.showerror("Abrir projeto", str(error))
            return
        self.path = path
        target=self.mode if self.mode in ('cfd','cfdem') else 'cfdem' if project.dem else 'cfd'
        self.loading.show("Preparando geometria")
        self._switch_mode(target)
        self._apply_project_form(project)
        prior = [name for name in self.settings.get("recent", []) if name != str(path)]
        self.settings["recent"] = [str(path), *prior][:10]
        self._persist_settings()
        self._refresh_recent()
        self._show_project_name(project)
        self.undo_history.clear()
        self._field_before=None
        self._drag_before=None
        self._undo_changed()

    @undoable
    def _apply_project_form(self, project):
        self._cancel_periodic_pick()
        self.boundary_view.selected = None
        self.saved_flow = project.flow
        self.dem_settings = project.dem
        self.gravity_panel.load(project.gravity_settings)
        self._legacy_mesh_method = project.mesh.method
        self.solids = project.solids
        self.refinement_regions=project.refinement_regions
        self.parts = project.parts
        self.volume_roles = project.volume_roles
        self.patch_pairs = project.patch_pairs
        self.external = project.external
        self.rheology, self.rheology_coeffs = project.flow.rheology, project.flow.rheology_coeffs
        self.profile = project.profile
        self.cancel_drawing()
        self.boundary_roles = project.boundaries
        self.viewport.fit()
        self.mesh_viewport.fit()
        values = {"name": project.name, "mode": "2D" if project.geometry.planar else "3D",
                  "length": project.geometry.length, "height": project.geometry.height, "depth": project.geometry.depth}
        values.update(vars(project.mesh))
        values.update(vars(project.flow))
        if project.flow.adapt_coarsen_gradient is None:
            values["adapt_coarsen_gradient"] = ""
        values["reconstruction"] = RECONSTRUCTION_MODES[project.flow.reconstruction]
        values.pop("rheology")
        values.pop("rheology_coeffs")
        self.use_gpu.set(values.pop("use_gpu"))
        values.pop('adaptive');self.adaptive.set(False)
        self.gmsh_quads.set(values.pop("gmsh_quads"))
        self.refine_obstacles.set(values.pop('refine_obstacles'))
        self.refine_outer_walls.set(values.pop('refine_outer_walls'))
        values.pop('remesh_import')
        values["method"] = MESH_METHODS[mesh_choice(project.mesh)]
        values["gmsh_algorithm"] = GMSH_ALGORITHMS[project.mesh.gmsh_algorithm][0]
        regime = values.pop("regime")
        model = project.flow.model.key
        values["flow_model"] = FLOW_MODELS[model]
        values["time_mode"] = "Transiente" if project.flow.transient else "Permanente"
        for key, value in values.items():
            self.form[key][0].set(str(value))
        self._show_solids()

    def _show_project_name(self, project):
        self.project_title.set(project.name)
        self.root.title(f"{project.name} · FoamLSN {__version__}")
        self.status.set(f"{project.name}  •  {self.path.name}")

    def new(self):
        if not self._can_switch():
            return
        name = filedialog.asksaveasfilename(initialdir=self.workspace, initialfile="Canal retangular.foamstudio.json",
                                            defaultextension=".foamstudio.json", title="Novo projeto",
                                            filetypes=[("Projeto FoamStudio", "*.foamstudio.json")])
        if name:
            path = Path(name)
            try:
                if path.exists():
                    raise FileExistsError("Use outro nome ou abra o projeto existente.")
                coupled = self.mode == "cfdem"
                flow = Flow(regime="transient", cores=2, delta_t=0.001, iterations=5, max_courant=0) if coupled else Flow()
                Project(path.name.removesuffix(".foamstudio.json"), flow=flow,
                        dem=DemSettings() if coupled else None).save(path)
                self._load(path)
            except (OSError, ValueError) as error:
                messagebox.showerror("Criar projeto", str(error))

    def import_gmsh(self):
        if self.worker or not self._can_switch():
            return
        filename = filedialog.askopenfilename(parent=self.root, title="Importar Gmsh / CAD / STL",
                    filetypes=[("Gmsh / CAD / STL", "*.msh *.geo *.geo_unrolled *.step *.stp *.brep *.iges *.igs *.stl")])
        if not filename:
            return
        source = Path(filename)
        dialog, panel = panel_for(self.root, "Importar do Gmsh")
        ttk.Label(panel, text=source.name, style="Section.TLabel").pack(anchor="w")
        dimension = tk.StringVar(value="3D" if source.suffix.lower() == ".stl" else self.form["mode"][0].get() or "2D")
        units = tk.StringVar(value="m")
        for title, variable, choices in (("Dimensão da malha", dimension, ("2D", "3D")),
                                         ("Unidade do arquivo", units, ("m", "cm", "mm", "µm", "pol."))):
            row = ttk.Frame(panel)
            row.pack(fill="x", pady=5)
            ttk.Label(row, text=title).pack(side="left", padx=(0, 12))
            ttk.Combobox(row, width=9, textvariable=variable, values=choices, state="readonly").pack(side="right")
        ttk.Label(panel, text="Em 2D, use um plano XY. STL: um invólucro 3D fechado delimitando o fluido; a superfície será remalhada. Atribua entrada e saída em Física após importar.",
                  wraplength=360).pack(anchor="w", pady=7)

        def start():
            filename = filedialog.asksaveasfilename(parent=dialog, initialdir=self.workspace,
                        initialfile=f"{source.stem}.foamstudio.json", defaultextension=".foamstudio.json",
                        title="Salvar projeto importado", filetypes=[("Projeto FoamStudio", "*.foamstudio.json")])
            if not filename:
                return
            target = Path(filename)
            if target.exists():
                messagebox.showerror("Importar do Gmsh", "Escolha um nome de projeto novo.", parent=dialog)
                return
            gmsh = self.settings.get("gmsh_executable") or os.environ.get("FOAMSTUDIO_GMSH") or shutil.which("gmsh")
            try:
                with source.open("rb") as file:
                    plain = source.suffix.lower() == ".msh" and is_msh22(file.read(128))
            except OSError as error:
                messagebox.showerror("Importar do Gmsh", str(error), parent=dialog)
                return
            if not plain and not gmsh:
                gmsh = filedialog.askopenfilename(parent=dialog, title="Selecione o executável do Gmsh")
                if not gmsh:
                    return
                self.settings["gmsh_executable"] = gmsh
                self._persist_settings()
            dim = int(dimension.get()[0])
            scale = {"m": 1., "cm": .01, "mm": .001, "µm": 1e-6, "pol.": .0254}[units.get()]
            dialog.destroy()

            def convert():
                def emit(line):
                    self.events.put(("log", line))

                with TemporaryDirectory(dir=self.workspace) as folder:
                    project = load_project(source, target.name.removesuffix(".foamstudio.json"), dim, scale,
                                           Path(folder), emit, self.cancel, gmsh)
                run_mesh(target, project, self.backend, emit, self.cancel, gmsh_executable=gmsh)
                project.save(target)
                return target

            self._start("import", convert)

        ttk.Button(panel, text="Importar e verificar", style="Accent.TButton", command=start).pack(anchor="e")

    def open(self):
        if not self._can_switch():
            return
        path = filedialog.askopenfilename(initialdir=self.workspace, title="Abrir projeto",
                                           filetypes=[("Projetos FoamStudio", ("*.foamstudio.json", "*.zip")),
                                                      ("JSON", "*.json"), ("Projeto ZIP", "*.zip")])
        if not path:
            return
        archive = Path(path)
        if archive.suffix.lower() != ".zip":
            self._load(archive)
            return
        parent = filedialog.askdirectory(initialdir=archive.parent, title="Escolha onde restaurar o projeto")
        if parent:
            self._start("restore", lambda: restore_bundle(archive, Path(parent), self.cancel))

    def save(self, mesh_only=False):
        try:
            project = self._input(mesh_only=mesh_only)
            project.save(self.path)
            self.saved_flow = project.flow
            self._show_project_name(project)
            return project
        except (OSError, ValueError) as error:
            messagebox.showerror("Salvar projeto", str(error))
            return None

    def bundle_project(self):
        if self.path is None or self.worker is not None:
            return
        try:
            project = self._input()
            report = self._load_report(project)
            mesh = report[0] if report else None
            result = latest_simulation(mesh, project) if mesh else None
        except (OSError, ValueError) as error:
            messagebox.showerror("Projeto ZIP", str(error))
            return
        name = filedialog.asksaveasfilename(parent=self.root, title="Salvar projeto ZIP",
                                            initialdir=self.path.parent, defaultextension=".zip",
                                            initialfile=self.path.name.removesuffix(".foamstudio.json") + ".zip",
                                            filetypes=[("Projeto ZIP", "*.zip")])
        if name:
            destination = Path(name)

            def write():
                save_bundle(destination, project, mesh, result[0] if result else None, self.cancel)
                self.events.put(("log", f"Projeto salvo em {destination}\n"))
                return f"Projeto salvo · {destination.name}"

            self._start("bundle", write)

    def save_script_template(self):
        name = filedialog.asksaveasfilename(title="Salvar modelo de script Python", parent=self.root,
                                            initialdir=self.workspace, initialfile="canal_com_obstaculo.py",
                                            defaultextension=".py", filetypes=[("Script Python", "*.py")])
        if name:
            try:
                Path(name).write_text(TEMPLATE, encoding="utf-8", newline="\n")
                self.status.set(f"Modelo Python salvo · {Path(name).name}")
            except OSError as error:
                messagebox.showerror("Modelo Python", str(error))

    def apply_geometry_script(self):
        if self.path is None or self.worker is not None:
            return
        try:
            project = self._input()
        except ValueError as error:
            messagebox.showerror("Script de geometria", str(error))
            return
        name = filedialog.askopenfilename(parent=self.root, title="Executar script Python de geometria",
                                          initialdir=self.path.parent, filetypes=[("Script Python", "*.py")])
        if not name:
            return

        def generate():
            geometry = run_geometry_script(Path(name), project, lambda line: self.events.put(("log", line)),
                                           self.cancel, workspace=self.workspace)
            flow = project.flow
            if flow.adaptive and (not geometry.geometry.planar or geometry.mesh.method not in ADAPTIVE_METHODS):
                flow = replace(flow, adaptive=False)
            return replace(geometry, name=project.name, flow=flow, dem=project.dem)

        self._start("script", generate)

    def export_geometry_dialog(self):
        if not self.path or self.worker:
            return
        try:
            project = self._input(mesh_only=True)
        except ValueError as error:
            messagebox.showerror("Exportar geometria", str(error), parent=self.root)
            return
        report = self._load_report(project)
        mesh_source = report[0] / "constant" / "polyMesh" if report else None
        choices = {} if project.external else {
            "Geometria → Gmsh GEO (editável)": "geo",
            "Geometria → Gmsh MSH (malha volumétrica em 3D)": "msh",
            "Geometria → STL (superfície para Blender / Gmsh)": "stl",
        }
        if mesh_source:
            choices["Malha gerada → STL (superfície CFD)"] = "mesh-stl"
        if not choices:
            messagebox.showinfo("Exportar superfície", "Gere e verifique a malha importada antes de exportar sua superfície.", parent=self.root)
            return
        dialog, panel = panel_for(self.root, "Exportar geometria / malha")
        choice = tk.StringVar(value=next(iter(choices)))
        ttk.Combobox(panel, textvariable=choice, values=tuple(choices), width=58,
                     state="readonly").pack(fill="x")
        ttk.Label(panel, text="STL contém apenas a superfície triangulada, sem células volumétricas ou condições de contorno. "
                  "Exportação em metros. No Blender, use escala 1 e unidade metro. Em 2D, o STL inclui a espessura Z.",
                  wraplength=470, justify="left").pack(anchor="w", pady=10)

        def begin():
            key = choices[choice.get()]
            extension = ".stl" if key == "mesh-stl" else "." + key
            filename = filedialog.asksaveasfilename(parent=dialog, title="Exportar geometria / malha",
                        initialdir=self.path.parent, initialfile=self.path.name.removesuffix(".foamstudio.json") + extension,
                        defaultextension=extension, filetypes=[(extension.upper()[1:], "*" + extension)])
            if not filename:
                return
            destination = Path(filename)
            if destination.suffix.lower() != extension:
                messagebox.showerror("Formato", f"Use a extensão {extension} para esta opção.", parent=dialog)
                return
            gmsh = self.settings.get("gmsh_executable") or os.environ.get("FOAMSTUDIO_GMSH") or shutil.which("gmsh")
            if key in ("msh", "stl") and not gmsh:
                gmsh = filedialog.askopenfilename(parent=dialog, title="Selecione o executável Gmsh")
                if not gmsh:
                    return
                self.settings["gmsh_executable"] = gmsh
                self._persist_settings()
            dialog.destroy()
            def write():
                emit = lambda line: self.events.put(("log", line))
                if key == "mesh-stl":
                    count = export_mesh_stl(mesh_source, destination, self.cancel)
                    emit(f"Superfície exportada: {count} triângulos em {destination}\n")
                else:
                    export_geometry(project, destination, gmsh, emit, self.cancel)
                return f"Exportação concluída · {destination}"
            self._start("export", write)

        ttk.Button(panel, text="Exportar", style="Accent.TButton", command=begin).pack(anchor="e")

    def _result_export_dialog(self):
        if self.coupled_result and self.worker is None:
            case = self.coupled_result
            name = filedialog.asksaveasfilename(parent=self.root, title="Exportar resultados CFD–DEM",
                                                initialdir=self.path.parent, initialfile="resultado-cfdem.zip",
                                                defaultextension=".zip", filetypes=[("Resultados ZIP", "*.zip")])
            if name:
                def export():
                    export_coupled_result(case, Path(name), self.cancel)
                    return f"Resultados CFD–DEM exportados · {Path(name).name}"

                self._start("export", export)
            return
        case = self.solution_case
        if case is None or self.worker is not None:
            return
        formats = {**EXPORT_FORMATS, "all": "Todos os formatos disponíveis"}
        dialog = tk.Toplevel(self.root, background=self.root.cget("background"))
        dialog.title("Exportar resultados")
        dialog.transient(self.root)
        panel = ttk.Frame(dialog, padding=16)
        panel.pack(fill="both", expand=True)
        choice = tk.StringVar(value=formats["openfoam"])
        ttk.Label(panel, text="Formato").pack(anchor="w", pady=(0, 5))
        ttk.Combobox(panel, textvariable=choice, state="readonly", width=43,
                     values=tuple(formats.values())).pack(fill="x")
        ttk.Label(panel, text="Para abrir no ParaView, selecione OpenFOAM e abra case.foam na pasta exportada.",
                  wraplength=380, justify="left").pack(anchor="w", pady=(8, 10))

        def begin():
            parent = filedialog.askdirectory(parent=dialog, title="Escolha a pasta de destino",
                                             initialdir=self.path.parent)
            if not parent:
                return
            key = next(key for key, label in formats.items() if label == choice.get())
            base = Path(parent) / f"{case.name}-{key}"
            destination = base
            counter = 2
            while destination.exists():
                destination = base.with_name(f"{base.name}-{counter}")
                counter += 1
            dialog.destroy()

            def write():
                export_result(case, destination, key, self.backend,
                              lambda line: self.events.put(("log", line)), self.cancel)
                self.events.put(("log", f"Resultados exportados em {destination}\n"))
                return f"Resultados exportados · {destination}"

            self._start("export", write)

        ttk.Button(panel, text="Exportar", style="Accent.TButton", command=begin).pack(anchor="e")
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.grab_set()

    def visualization_diagnostic(self):
        rows=[]
        for name,view in (("Geometria",self.viewport),("Malha 2D",self.mesh_viewport),
                          ("Malha 3D",self.mesh_volume),("Física 2D",self.boundary_view),
                          ("Física 3D",self.cad_boundary_view),("Importação",self.import_geometry_view),
                          ("Resultados 2D",self.field_viewer.canvas),("Resultados 3D",self.field_viewer.volume)):
            gpu=getattr(view,"gpu",None)
            rows.append(f"{name}: {gpu.info if gpu else getattr(view,'gpu_error','CPU ou vista ainda não aberta')}")
        messagebox.showinfo("Visualização OpenGL", "\n\n".join(rows), parent=self.root)

    def diagnose(self):
        def verify():
            code, message = self.backend.probe()
            self.events.put(("log", message + "\n"))
            return (f"OpenFOAM v{self.backend.version} disponível" if code == 0
                    else "Integração indisponível. Consulte o console.")

        self._start("diagnostic", verify)

    def generate(self):
        project = self.save(mesh_only=True)
        if project:
            project_path = self.path

            def mesh():
                case = run_mesh(project_path, project, self.backend,
                                lambda line: self.events.put(("log", line)), self.cancel,
                                gmsh_executable=self.settings.get("gmsh_executable"))
                return f"Verificação concluída · {case.name}"

            self._start("mesh", mesh)

    def simulate(self):
        if self.mode == "cfdem" and self.dem_settings is None:
            self.dem_settings = DemSettings()
        project = self.save()
        if project:
            project_path = self.path
            coupled = self.mode == "cfdem"
            profile = self.settings.get("cfdem_profile", "")
            if coupled:
                try:
                    validate_coupled_project(project)
                except ValueError as error:
                    messagebox.showerror("Executar CFD–DEM", str(error), parent=self.root)
                    return
            transient = project.flow.transient
            self.residual_plot.transient = transient
            self.run_tolerance = None if transient else project.flow.tolerance
            self.run_courant = project.flow.max_courant if project.flow.courant_controlled else None
            self.solver_history = SolverHistory(project.flow.density, project.flow.adaptive)
            self.run_solver = "CFD–DEM" if coupled else project.flow.solver

            def solve():
                if coupled:
                    return run_coupled_project(project_path, project, self.backend, profile,
                                               lambda line: self.events.put(("log", line)), self.cancel, stop=self.stop)
                case, result = run_simulation(project_path, project, self.backend,
                                              lambda line: self.events.put(("log", line)), self.cancel, stop=self.stop)
                label = (f"t = {result['time']} s" if transient else
                         "convergência atingida" if result["converged"] else "convergência não confirmada")
                state = "parada com resultados parciais" if result.get("stopped") else "concluída"
                return f"Simulação {state} · {label} · {case.name}"

            self._start("coupled" if coupled else "simulation", solve)

    def stop_simulation(self):
        if self.worker is not None and self.operation in ("simulation", "coupled", "cfdem"):
            self.stop.set()
            self.stop_button.configure(state="disabled")
            self.cfdem_panel.stop.configure(state="disabled")
            self.status.set("Parando: aguardando gravar o passo atual e preparar os resultados…")
            self.solver_state.set("Parada solicitada · gravando resultados…")

    def _make_worker(self, execute):
        return threading.Thread(target=execute, daemon=True)

    def _start(self, operation, function):
        self.operation = operation
        self.cancel.clear()
        self.stop.clear()
        if operation == "cfdem":
            self.cfdem_panel.tabs.select(self.cfdem_panel.log_page)
            self._put(self.cfdem_panel.console, "", replace=True)
        elif operation == "diagnostic":
            self.show_console()
            self.console.focus_set()
        elif operation in ("mesh", "simulation", "coupled"):
            self.tabs.select(self.quality if operation == "mesh" else self.simulation)
        else:
            self.show_console()
        if operation in ("simulation", "coupled"):
            self._update_solver_graph()
            self.solver_state.set(f"Executando {self.run_solver}…")
        if operation in ("diagnostic", "mesh", "simulation", "coupled"):
            self._put(self.console, "", replace=True)
        self.status.set({"diagnostic": "Consultando OpenFOAM...", "mesh": "Gerando e verificando malha...",
                         "simulation": f"Executando {self.solver_name.get()}...", "export": "Exportando resultados...",
                         "bundle": "Salvando projeto ZIP...", "restore": "Restaurando projeto ZIP...",
                         "script": "Executando script de geometria...", "import": "Importando geometria ou malha...",
                         "cfdem": "Executando tarefa CFD–DEM...", "coupled": "Preparando e executando CFD–DEM...",
                         "particle_script": "Executando script de partículas..."}[operation])
        self.loading.set_job(True)

        def execute():
            result = "Execução interrompida."
            try:
                result = function()
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                self.events.put(("log", f"\n{error}\n"))
                result = str(error) if isinstance(error, Cancelled) else "Falha na execução. Consulte o console."
            finally:
                self.events.put(("done", result))

        self.worker = self._make_worker(execute)
        self._set_project_controls()
        self.worker.start()

    def _poll(self):
        lines = []
        residuals_changed = False
        for _ in range(300):
            try:
                event, value = self.events.get_nowait()
            except queue.Empty:
                break
            if event == "log":
                lines.append(value)
                if self.operation in ("simulation", "coupled"):
                    for line in value.splitlines():
                        residuals_changed = self.solver_history.add(line) or residuals_changed
            else:
                if self.operation in ("simulation", "coupled") and residuals_changed:
                    self._update_solver_graph()
                    residuals_changed = False
                self.worker = None
                self.loading.set_job(False)
                if self.operation == "coupled" and isinstance(value, tuple):
                    self.tabs.select(self.results)
                    self._show_coupled_result(value)
                    value = "Simulação CFD–DEM parada com resultados parciais." if value[1].get("stopped") else "Simulação CFD–DEM concluída."
                elif self.operation == "coupled":
                    self.solver_state.set(value)
                elif self.operation == "cfdem" and isinstance(value, Path):
                    try:
                        self.cfdem_panel.show_result(value)
                        value = f"CFD–DEM concluído · {value.name}"
                    except (OSError, ValueError, TypeError, KeyError) as error:
                        lines.append(f"\n{error}\n")
                        value = "Falha ao abrir o resultado CFD–DEM. Consulte o console."
                elif self.operation == "restore" and isinstance(value, Path):
                    self._load(value)
                    value = f"Projeto restaurado · {value.parent.name}"
                elif self.operation == "import" and isinstance(value, Path):
                    self._load(value)
                    self.tabs.select(self.quality)
                    value = "Importação concluída. Confira a qualidade e atribua os grupos em Física."
                elif self.operation == "particle_script" and isinstance(value, DemSettings):
                    self.dem_settings = value
                    self.tabs.select(self.physics)
                    self.physics_tabs.select(self.insertion_panel)
                    self._schedule_preview()
                    value = f"{value.particles} posições DEM importadas · salve o projeto para gravar"
                elif self.operation == "script" and isinstance(value, Project):
                    self._apply_project_form(value)
                    self.tabs.select(self.geometry)
                    value = "Geometria atualizada pelo script · salve para gravar"
                self._set_project_controls()
                self.status.set(value)
                if self.operation == "mesh" and value.startswith("Verificação concluída"):
                    self._refresh_preview()
                    self.tabs.select(self.quality)
                if self.operation == "simulation" and value.startswith(("Simulação concluída", "Simulação parada")):
                    self.tabs.select(self.results)
                    self._show_solution(self._load_solution(self._input()))
                elif self.operation == "simulation":
                    self.solver_state.set(value)
                if getattr(self, "closing", False):
                    self.root.destroy()
                    return
        if lines:
            console = self.cfdem_panel.console if self.operation == "cfdem" else self.console
            self._put(console, "".join(lines))
        if residuals_changed:
            self._update_solver_graph()
            step = (f"t = {self.solver_history.time:g} s" if self.residual_plot.transient else
                    f"iteração {self.solver_history.time:g}")
            self.solver_state.set(f"Parando e gravando · {step}" if self.stop.is_set() else f"Executando {self.run_solver} · {step}")
        self.root.after(16 if self.worker else 70, self._poll)

    def open_paraview(self):
        if not self.solution_case:
            return
        if self.coupled_result:
            try:
                cfd = self.solution_case
                times = read_data(self.root, "Buscando instantes", CaseFields, cfd).times
                marker, particles = paraview_case(self.coupled_result, times, self.field_viewer.markers,
                                                  dem_samples(self.coupled_result / "DEM/post/velocity.txt"),
                                                  trajectory=self.dem_trajectory)
                self._launch_paraview(marker, additional_data=particles)
            except (OSError, ValueError) as error:
                messagebox.showerror("ParaView", str(error), parent=self.root)
            return
        case = self.solution_case
        segments = sorted((case / "decomposed").glob("ate_*/case.foam"),
                          key=lambda marker: float(marker.parent.name.removeprefix("ate_")))
        if self.solution_reconstruction and len(segments) > 1:
            dialog, panel = panel_for(self.root, "Abrir transiente adaptativo no ParaView")
            ttk.Label(panel, text="Escolha o bloco. No ParaView, use Case Type → Decomposed Case → Apply.",
                      wraplength=390).pack(anchor="w", pady=(0, 8))
            labels = {f"Bloco {i} · até {marker.parent.name.removeprefix('ate_')} s": marker
                      for i, marker in enumerate(segments, 1)}
            chooser = ttk.Combobox(panel, values=tuple(labels), state="readonly", width=38)
            chooser.current(len(labels) - 1)
            chooser.pack(fill="x", pady=(0, 8))

            def launch_segment():
                marker = labels[chooser.get()]
                dialog.destroy()
                self._launch_paraview(marker, decomposed=True)

            ttk.Button(panel, text="Abrir no ParaView", command=launch_segment).pack(anchor="e")
            return
        marker = segments[0] if segments else case / "case.foam"
        self._launch_paraview(marker, decomposed=bool(segments or (self.solution_reconstruction and processor_results(case))))

    def _launch_paraview(self, marker, *, decomposed=False, additional_data=()):
        binary = self.settings.get("paraview_executable")
        if not binary or not Path(binary).is_file():
            binary = shutil.which("paraview")
        if not binary and sys.platform == "win32":
            for folder in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
                if folder:
                    installed = sorted(Path(folder).glob("ParaView*/bin/paraview.exe"), reverse=True)
                    if installed:
                        binary = str(installed[0])
                        break
        if not binary:
            binary = filedialog.askopenfilename(parent=self.root, title="Selecione o executável do ParaView",
                                               filetypes=[("Executável", "*.exe"), ("Todos", "*")])
        if not binary:
            return
        try:
            if not marker.is_file():
                raise FileNotFoundError(f"Arquivo de entrada ausente: {marker}")
            if decomposed:
                messagebox.showinfo("Série transiente no ParaView",
                                    "No painel Properties, selecione Case Type → Decomposed Case e clique em Apply.",
                                    parent=self.root)
            scene = marker.parent.parent / "foamlsn-paraview/abrir_foamlsn.py"
            if additional_data and scene.is_file():
                command = [binary, f"--script={scene.resolve()}"]
            else:
                command = [binary, f"--data={marker.resolve()}", *(str(path.resolve()) for path in additional_data)]
            subprocess.Popen(command)
        except OSError as error:
            messagebox.showerror("ParaView", str(error))
            return
        self.settings["paraview_executable"] = binary
        self._persist_settings()

    def open_case(self, solution=False):
        case = (self.coupled_result or self.solution_case) if solution else self.case
        if case:
            self._open_case_folder(case)

    def _open_case_folder(self, case):
        try:
            if sys.platform == "win32":
                os.startfile(case)
            else:
                subprocess.Popen(["xdg-open", str(case)])
        except OSError as error:
            messagebox.showerror("Abrir pasta do caso", str(error))

    def close(self):
        if self.worker is not None:
            self.closing = True
            self.cancel.set()
            self.status.set("Aguardando o encerramento da execução...")
        elif self._can_switch():
            self.root.destroy()


def launch(backend, *, workspace=None, smoke_test=False, cfdem_profile=""):
    if sys.platform == "win32":
        import ctypes

        set_app_id = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        set_app_id.argtypes = (ctypes.c_wchar_p,)
        set_app_id.restype = ctypes.c_long
        set_app_id("Ig80r.FoamLSN")
    root = tk.Tk()
    if smoke_test:
        root.withdraw()
        with TemporaryDirectory() as directory:
            app = Studio(root, backend, Path(directory))
            app._switch_mode("cfd")
            app.tabs.select(app.quality)
            root.update()
            app._switch_mode("cfdem")
            root.update()
            root.destroy()
        return 0
    Studio(root, backend, workspace, cfdem_profile=cfdem_profile)
    root.mainloop()
    return 0
