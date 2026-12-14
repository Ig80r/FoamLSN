"""Shape-first assembly editor for planar projects."""

import tkinter as tk
from dataclasses import replace
from tkinter import ttk

from .cad3d import build_volumes
from .domain_edit import build_assembly, domain_profile
from .geometry import PART_ROLES, PLANAR_KINDS, PRIMITIVES, VOLUME_KINDS, Part, Solid
from .shape_presets import PALETTE, primitive
from .viewport import Viewport


class AssemblyEditor:
    def __init__(self, parent, project, dark, apply, keep):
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
        frame = ttk.Frame(self.window, padding=14)
        frame.pack(fill="both", expand=True)
        sidebar = ttk.Frame(frame, padding=(0, 0, 14, 0))
        sidebar.pack(side="left", fill="y")
        self.groups = ttk.Notebook(sidebar)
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
        ttk.Button(edits, text="Duplicar", command=self._duplicate).pack(side="left")
        ttk.Button(edits, text="Remover", command=self._remove).pack(side="left", padx=4)
        fields = ttk.Frame(sidebar)
        fields.pack(fill="x")
        self.entries = {}
        fields_to_show = ("name", "x", "y", "a", "b") if self.planar else ("name", "x", "y", "z", "a", "b", "c")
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
        self.canvas.pack(fill="both", expand=True)
        self._refresh()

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
                  "c": "Semieixo Z (m)" if kind == "ellipsoid" else "Extensão Z (m)"}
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
        self.canvas.scene_wire = ({i for i, p in enumerate(self.parts) if p.role != "obstacle"}
                                  if not self.planar and self._active_role() == "obstacle" else set())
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
        self.canvas.redraw()

    def _pick(self, index):
        if index is None:
            self.trees[self._active_role()].selection_set(())
        else:
            role = self._group(self.parts[index].role)
            self.groups.select(0 if role == "fluid" else 1)
            self.trees[role].selection_set(str(index))
        self._selection_changed()

    def _transform(self, index, shape):
        self.parts[index] = replace(self.parts[index], shape=shape)
        self._paint()

    def _finish_drag(self):
        self._selection_changed()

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
            a = box.length / 3 if kind in ("box", "prism") else min(radius, box.depth / 3)
            shape = Solid(kind, name, x, y, box.depth / 2, a, box.height / 2, box.depth / 2)
        self.parts.append(Part(shape, self._active_role()))
        self._refresh((len(self.parts) - 1,))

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

    def _set_role(self, role):
        selected = self._selected()
        for i in selected:
            self.parts[i] = replace(self.parts[i], role=role)
        self._refresh(selected)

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

    def _duplicate(self):
        selected = self._selected()
        start = len(self.parts)
        shift = min(self.project.geometry.length, self.project.geometry.height) * .08
        for i in selected:
            part = self.parts[i]
            self.parts.append(replace(part, shape=replace(part.shape, name=f"{part.shape.name} · cópia",
                                                         x=part.shape.x + shift, y=part.shape.y + shift)))
        self._refresh(range(start, len(self.parts)))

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
