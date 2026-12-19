"""Shape-first assembly editor for planar projects."""

from .frontend import widgets as tk
from dataclasses import replace
from .frontend import ttk

from .cad3d import build_volumes
from .domain_edit import build_assembly, domain_profile
from .history import GeometryUndo, undoable
from .geometry import PART_ROLES, PLANAR_KINDS, PRIMITIVES, VOLUME_KINDS, Part, Solid
from .shape_presets import PALETTE, primitive
from .viewport import Viewport
from .periodic_geometry import box_axes, canonical_solid


class AssemblyEditor(GeometryUndo):
    def __init__(self, parent, project, dark, apply, keep):
        self._init_undo()
        self._drag_before=None
        self.project, self.apply, self.keep = project, apply, keep
        self.planar = project.geometry.planar
        kinds = PLANAR_KINDS if self.planar else VOLUME_KINDS
        self.parts = [part for part in project.parts if part.shape.kind in kinds]
        self.window = tk.Toplevel(parent, background=parent.cget("background"))
        self.window.title("Montagem de geometria 2D" if self.planar else "Montagem de geometria 3D")
        self.window.geometry("1050x685")
        self.window.minsize(850, 545)
        self.window.transient(parent)
        self.window.grab_set()
        self.window.bind("<Escape>", lambda _: self.window.destroy())
        self.window.bind("<Control-z>",self.undo_geometry)
        frame = ttk.Frame(self.window, padding=14)
        frame.pack(fill="both", expand=True)
        sidebar = ttk.Frame(frame, padding=(0, 0, 14, 0))
        sidebar.pack(side="left", fill="y")
        from .frontend import SectionTabs
        self.groups = SectionTabs(sidebar)
        self.groups.pack(fill="x")
        self.trees = {}
        for role, title in (("fluid", "Domínio"), ("obstacle", "Obstáculos")):
            panel = ttk.Frame(self.groups, padding=(3, 4))
            self.groups.add(panel, text=title)
            tree = ttk.Treeview(panel, columns=("role",), height=5, selectmode="extended")
            tree.heading("#0", text="Forma")
            tree.heading("role", text="Função")
            tree.column("#0", width=176)
            tree.column("role", width=105)
            tree.pack(fill="x")
            self.trees[role] = tree
            tree.bind("<<TreeviewSelect>>", self._selection_changed)
        self.groups.bind("<<NotebookTabChanged>>", self._selection_changed)
        primitives = ttk.Frame(sidebar)
        primitives.pack(fill="x", pady=(6, 0))
        self.palette = PALETTE if self.planar else {
            key: (icon, PRIMITIVES[key]) for key, icon in zip(VOLUME_KINDS, ("◇", "▱", "●", "△", "◈", "⬭"))
        }
        self.kinds = {f"{icon}  {label}": key for key, (icon, label) in self.palette.items()}
        self.kind = tk.StringVar(value=next(iter(self.kinds)))
        ttk.Combobox(primitives, textvariable=self.kind, values=tuple(self.kinds), width=13,
                     state="readonly").pack(side="left", fill="x", expand=True)
        ttk.Button(primitives, text="Adicionar forma", command=self._add).pack(side="left", padx=(4, 0))
        if project.mesh.method != "gmsh3d":
            ttk.Button(sidebar, text="Trazer domínio e obstáculos atuais", command=self._import).pack(fill="x", pady=5)
        actions = ttk.Frame(sidebar)
        actions.pack(fill="x", pady=5)
        for role, label in PART_ROLES.items():
            ttk.Button(actions, text=label, command=lambda r=role: self._set_role(r)).pack(side="left", padx=(0, 4))
        edits = ttk.Frame(sidebar)
        edits.pack(fill="x", pady=(0, 6))
        self.undo_button=ttk.Button(edits,text="Desfazer",command=self.undo_geometry,state="disabled")
        self.undo_button.pack(side="left",padx=(0,4))
        ttk.Button(edits, text="Duplicar", command=self._duplicate).pack(side="left")
        ttk.Button(edits, text="Remover", command=self._remove).pack(side="left", padx=4)
        fields = ttk.Frame(sidebar)
        fields.pack(fill="x")
        self.entries = {}
        fields_to_show = ("name", "x", "y", "a", "b", "angle") if self.planar else ("name", "x", "y", "z", "a", "b", "c")
        for row, name in enumerate(fields_to_show):
            label = ttk.Label(fields)
            label.grid(row=row, column=0, sticky="w", padx=(0, 7), pady=2)
            value = tk.StringVar()
            entry = ttk.Entry(fields, textvariable=value, width=15)
            entry.grid(row=row, column=1, sticky="ew", pady=2)
            entry.bind("<Return>", lambda _: self._edit())
            self.entries[name] = label, entry, value
        fields.columnconfigure(1, weight=1)
        self.update_button = ttk.Button(sidebar, text="Atualizar forma", command=self._edit)
        self.update_button.pack(anchor="e", pady=(4, 8))
        self.status = tk.StringVar()
        ttk.Label(sidebar, textvariable=self.status, wraplength=275, justify="left").pack(anchor="w")
        view = ttk.Frame(frame)
        view.pack(side="left", fill="both", expand=True)
        toolbar = ttk.Frame(view)
        toolbar.pack(fill="x", pady=(0, 5))
        ttk.Label(toolbar, text="Verde · Fluido     Laranja · Obstáculo     Cinza · Construção").pack(side="left")
        self.canvas = Viewport(view, show_grid=False, on_select=self._pick, on_transform=self._transform,
                               on_release=self._finish_drag)
        self.canvas.dark = dark
        self.canvas.project = project
        self.canvas.manipulation_enabled = True
        ttk.Button(toolbar, text="Enquadrar", command=self.canvas.fit).pack(side="right")
        if not self.planar:
            controls = ttk.Frame(view)
            controls.pack(fill="x")
            for axis in ("Iso", "XY", "XZ", "YZ"):
                ttk.Button(controls, text=axis, width=4, command=lambda v=axis: self.canvas.orient(v)).pack(side="left")
            ttk.Label(controls, text="Shift + arrastar move a forma em Z").pack(side="left", padx=5)
        footer = ttk.Frame(view)
        footer.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Button(footer, text="Construir geometria", style="Accent.TButton", command=self._build).pack(side="right")
        ttk.Button(footer, text="Guardar formas", command=self._keep).pack(side="right", padx=6)
        ttk.Button(footer, text="Cancelar", command=self.window.destroy).pack(side="right")
        if self.planar:
            rotate_bar = ttk.Frame(sidebar)
            rotate_bar.pack(fill="x", pady=(6, 0))
            ttk.Label(rotate_bar, text="Girar seleção").pack(side="left")
            for degrees in (-15, 15, 90):
                ttk.Button(rotate_bar, text=f"{degrees:+}°", width=5,
                           command=lambda d=degrees: self._rotate(d)).pack(side="left", padx=2)
        else:
            self.move_plane = tk.StringVar(value="Vista")
            ttk.Label(controls, text="Mover em:").pack(side="left", padx=(8, 3))
            plane = ttk.Combobox(controls, width=5, state="readonly", textvariable=self.move_plane,
                                  values=("Vista", "XY", "XZ", "YZ"))
            plane.pack(side="left")
            plane.bind("<<ComboboxSelected>>", lambda _: setattr(self.canvas, "move_plane",
                       "view" if self.move_plane.get() == "Vista" else self.move_plane.get()))
            options = ttk.Frame(view)
            options.pack(fill="x", pady=(4, 5))
            self.transparent = tk.BooleanVar(value=True)
            ttk.Checkbutton(options, text="Ver através do domínio", variable=self.transparent,
                            command=self._paint).pack(side="left")
            self.display = tk.StringVar(value="Sombreado")
            modes = {"Sombreado": "shaded", "Com arestas": "edges", "Aramado": "wire"}
            display = ttk.Combobox(options, width=14, state="readonly", textvariable=self.display,
                                    values=tuple(modes))
            display.pack(side="right")
            def set_display(_=None):
                self.canvas.display_mode = modes[self.display.get()]
                self._paint()
            display.bind("<<ComboboxSelected>>", set_display)
        self.canvas.pack(fill="both", expand=True)
        self._refresh()

    def _capture_undo(self):
        return tuple(self.parts)

    def _restore_undo(self,state):
        self.parts=list(state)
        self.canvas.transform=None
        self._refresh((0,) if self.parts else ())

    def _undo_changed(self):
        if hasattr(self,"undo_button"):
            self.undo_button.configure(state="normal" if self.undo_history.states else "disabled")

    def undo_geometry(self,_event=None):
        if self._drag_before is not None:
            self._finish_drag()
        selected=self._selected()
        if len(selected)==1:
            shape=self.parts[selected[0]].shape
            pending=any(str(entry.cget("state"))!="disabled" and value.get()!=str(getattr(shape,key))
                        for key,(_,entry,value) in self.entries.items())
            if pending:
                self._selection_changed()
                self.status.set("Edição dos campos cancelada.")
                return "break"
        if self._undo_last():self.status.set("Alteração desfeita · Ctrl+Z")
        else:self.status.set("Nada para desfazer.")
        return "break"

    def _selected(self):
        return tuple(int(i) for i in self.trees[self._active_role()].selection())

    def _active_role(self):
        return ("fluid", "obstacle")[self.groups.index("current")]

    @staticmethod
    def _group(role):
        return "obstacle" if role == "obstacle" else "fluid"

    def _refresh(self, selection=()):
        for tree in self.trees.values():
            items = tree.get_children()
            if items:
                tree.delete(*items)
        for index, part in enumerate(self.parts):
            tree = self.trees[self._group(part.role)]
            icon = self.palette.get(part.shape.kind, ("⬠", ""))[0]
            tree.insert("", "end", iid=str(index), text=f"{icon}  {part.shape.name}", values=(PART_ROLES[part.role],))
        if selection:
            role = self._group(self.parts[selection[0]].role)
            self.groups.select(0 if role == "fluid" else 1)
            self.trees[role].selection_set(tuple(str(i) for i in selection if self._group(self.parts[i].role) == role))
        self._selection_changed()
        self._paint(frame=True)
        self.status.set("Selecione formas e indique a função. Construir une as formas de fluido e recorta os obstáculos.")

    def _selection_changed(self, _event=None):
        selected = self._selected()
        self.canvas.selected_solid = selected[0] if selected else None
        shape = self.parts[selected[0]].shape if len(selected) == 1 else None
        kind = shape.kind if shape else ""
        radial = kind in ("circle", "cylinder", "cone", "sphere")
        elliptical = kind in ("ellipse", "ellipsoid")
        labels = {"name": "Nome", "x": "Centro X (m)", "y": "Centro Y (m)", "z": "Centro Z (m)",
                  "a": "Raio (m)" if radial else "Semieixo X (m)" if elliptical else "Largura (m)",
                  "b": "Semieixo Y (m)" if elliptical else "Altura (m)",
                  "c": "Semieixo Z (m)" if kind == "ellipsoid" else "Extensão Z (m)", "angle": "Rotação (°)"}
        for name, (label, field, value) in self.entries.items():
            label.configure(text=labels[name])
            enabled = shape and not (radial and name == "b") and not (kind == "sphere" and name == "c")
            field.configure(state="normal" if enabled else "disabled")
            value.set(str(getattr(shape, name)) if enabled else "")
        self.update_button.configure(state="normal" if shape else "disabled")
        self._paint()

    def _paint(self, *, frame=False):
        colors = ({"fluid": "#82bd91", "obstacle": "#eda56b", "guide": "#8e9c95"} if self.canvas.dark else
                  {"fluid": "#367845", "obstacle": "#b95d21", "guide": "#67766d"})
        self.canvas.scene_shapes = tuple((part.shape, colors[part.role]) for part in self.parts)
        enabled=self.planar and (any(box_axes(self.project)) or bool(self.project.profile and self.project.profile.pairs))
        self.canvas.scene_periodic=frozenset(i for i,part in enumerate(self.parts) if enabled and part.role=='obstacle')
        self.canvas.scene_wire = ({i for i, p in enumerate(self.parts) if p.role != "obstacle"}
                                  if not self.planar and self.transparent.get() else set())
        if frame:
            box = self.project.geometry
            bounds = [part.shape.bounds(box) for part in self.parts]
            self.canvas.scene_bounds = (min([0, *(low[0] for low, _ in bounds)]),
                                        min([0, *(low[1] for low, _ in bounds)]),
                                        max([box.length, *(high[0] for _, high in bounds)]),
                                        max([box.height, *(high[1] for _, high in bounds)]))
            if not self.planar:
                self.canvas.scene_bounds = (
                    tuple(min((0, *(low[k] for low, _ in bounds))) for k in range(3)),
                    tuple(max((limit, *(high[k] for _, high in bounds))) for k, limit in
                          enumerate((box.length, box.height, box.depth))),
                )
        self.canvas.schedule()

    def _pick(self, index):
        if index is None:
            self.trees[self._active_role()].selection_set(())
        else:
            role = self._group(self.parts[index].role)
            self.groups.select(0 if role == "fluid" else 1)
            self.trees[role].selection_set(str(index))
        self._selection_changed()

    def _transform(self, index, shape):
        if index in self.canvas.scene_periodic:shape=canonical_solid(self.project,shape)
        if self._drag_before is None:
            self._drag_before=tuple(self.parts)
        self.parts[index] = replace(self.parts[index], shape=shape)
        self._paint()

    def _finish_drag(self):
        if self._drag_before is not None:
            self.undo_history.record(self._drag_before,tuple(self.parts))
            self._drag_before=None
            self._undo_changed()
        self._selection_changed()
        self._paint(frame=True)

    @undoable
    def _add(self):
        kind = self.kinds[self.kind.get()]
        box = self.project.geometry
        radius = min(box.length, box.height) / 6
        offset = (len(self.parts) % 5) * radius / 2
        name = f"{self.palette[kind][1]} {len(self.parts) + 1}"
        x, y = box.length / 2 + offset, box.height / 2 + offset
        if self.planar:
            shape = primitive(kind, name, x, y, box)
        else:
            span = min(box.length, box.height, box.depth)
            a, b, c = ((box.length/3, box.height/3, box.depth/3) if kind in ("box", "prism") else
                       (span/6, span/6, span/3) if kind in ("cylinder", "cone") else (span/6,)*3)
            shape = Solid(kind, name, x, y, box.depth / 2, a, b, c)
            if not self.parts and kind == "box" and self._active_role() == "fluid":
                shape = Solid(kind, name, box.length/2, box.height/2, box.depth/2,
                              box.length, box.height, box.depth)
        self.parts.append(Part(shape, self._active_role()))
        self._refresh((len(self.parts) - 1,))

    @undoable
    def _import(self):
        box = self.project.geometry
        if not self.planar:
            start = len(self.parts)
            domain = Solid("box", "Domínio atual", box.length / 2, box.height / 2, box.depth / 2,
                           box.length, box.height, box.depth)
            self.parts.extend((Part(domain), *(Part(solid, "obstacle") for solid in self.project.solids)))
            self._refresh((start,))
            return
        profile = domain_profile(self.project)
        domain = (Solid.polygon("Domínio atual", profile.samples[0], box.depth) if self.project.profile else
                  Solid("rectangle", "Domínio atual", box.length / 2, box.height / 2, box.depth / 2,
                        box.length, box.height, box.depth))
        start = len(self.parts)
        self.parts.extend((Part(domain), *(Part(solid, "obstacle") for solid in self.project.solids)))
        self._refresh((start,))

    @undoable
    def _set_role(self, role):
        selected = self._selected()
        for i in selected:
            self.parts[i] = replace(self.parts[i], role=role)
        self._refresh(selected)

    @undoable
    def _edit(self):
        selected = self._selected()
        if len(selected) != 1:
            return
        index = selected[0]
        part = self.parts[index]
        try:
            fields = {name: value.get().strip() for name, (_, entry, value) in self.entries.items()
                      if str(entry.cget("state")) != "disabled"}
            values = {name: value if name == "name" else float(value.replace(",", "."))
                      for name, value in fields.items()}
            self.parts[index] = replace(part, shape=replace(part.shape, **values))
        except ValueError as error:
            self.status.set(str(error))
            return
        self._refresh(selected)

    @undoable
    def _rotate(self, degrees):
        selected = self._selected()
        for index in selected:
            part = self.parts[index]
            self.parts[index] = replace(part, shape=replace(part.shape, angle=part.shape.angle + degrees))
        self._refresh(selected)

    @undoable
    def _duplicate(self):
        selected = self._selected()
        start = len(self.parts)
        shift = min(self.project.geometry.length, self.project.geometry.height) * .08
        for i in selected:
            part = self.parts[i]
            self.parts.append(replace(part, shape=replace(part.shape, name=f"{part.shape.name} · cópia",
                                                         x=part.shape.x + shift, y=part.shape.y + shift)))
        self._refresh(range(start, len(self.parts)))

    @undoable
    def _remove(self):
        selected = set(self._selected())
        self.parts = [part for i, part in enumerate(self.parts) if i not in selected]
        self._refresh()

    def _keep(self):
        self.keep(tuple(self.parts))
        self.window.destroy()

    def _build(self):
        try:
            build = build_assembly if self.planar else build_volumes
            result = build(self.project, tuple(self.parts))
        except ValueError as error:
            self.status.set(str(error))
            return
        self.apply(result)
        self.window.destroy()
