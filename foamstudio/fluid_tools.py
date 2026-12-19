"""Dialogs for materials and mesh sizing in the desktop editor."""

import math
from .frontend import widgets as tk
from .frontend import messagebox, ttk

from .fluids import FLUIDS, RHEOLOGY, mesh_estimate, validate_rheology


def panel_for(root, title):
    dialog = tk.Toplevel(root)
    dialog.title(title)
    dialog.transient(root)
    dialog.grab_set()
    frame = ttk.Frame(dialog, padding=16)
    frame.pack(fill="both", expand=True)
    return dialog, frame


def select_fluid(studio):
    dialog, panel = panel_for(studio.root, "Biblioteca de fluidos")
    category = tk.StringVar(value=next(iter(FLUIDS)))
    selection = tk.StringVar()
    details = tk.StringVar()
    group = ttk.Combobox(panel, width=49, values=tuple(FLUIDS), textvariable=category, state="readonly")
    group.pack(fill="x")
    item = ttk.Combobox(panel, textvariable=selection, state="readonly", width=57)
    item.pack(fill="x", pady=7)
    ttk.Label(panel, textvariable=details, wraplength=460, justify="left").pack(anchor="w")

    def preset():
        return next(row for row in FLUIDS[category.get()] if row[0] == selection.get())

    def refresh(_=None):
        name, density, mu, temperature = preset()
        is_gas = category.get() == "Gases e vapores"
        detail = "Gases a aproximadamente 1 atm. Use como incompressível quando a variação de densidade for pequena." if is_gas else (
            "Propriedades aproximadas. Para óleos, soluções e misturas, confira a ficha do produto.")
        details.set(f"T = {temperature:g} °C   ·   ρ = {density:g} kg/m³\nμ = {mu:.5g} Pa·s"
                    f"   ·   ν = {mu / density:.5g} m²/s\n\n{detail}")

    def switch(_=None):
        options = tuple(row[0] for row in FLUIDS[category.get()])
        item.configure(values=options)
        selection.set(options[0])
        refresh()

    def apply():
        name, density, mu, temperature = preset()
        for key, value in (("fluid", name), ("density", density), ("temperature", temperature),
                           ("viscosity", mu / density)):
            studio.form[key][0].set(str(value))
        studio.rheology, studio.rheology_coeffs = "Newtonian", ()
        studio._schedule_preview()
        dialog.destroy()

    def custom():
        studio.form["fluid"][0].set("Personalizado")
        studio.form["fluid"][1].focus_set()
        dialog.destroy()

    group.bind("<<ComboboxSelected>>", switch)
    item.bind("<<ComboboxSelected>>", refresh)
    switch()
    actions = ttk.Frame(panel)
    actions.pack(fill="x", pady=(14, 0))
    ttk.Button(actions, text="Fluido personalizado", command=custom).pack(side="left")
    ttk.Button(actions, text="Aplicar fluido", style="Accent.TButton", command=apply).pack(side="right")


def select_rheology(studio):
    dialog, panel = panel_for(studio.root, "Modelo reológico")
    labels = {label: key for key, (label, _) in RHEOLOGY.items()}
    model = tk.StringVar(value=RHEOLOGY[studio.rheology][0])
    choice = ttk.Combobox(panel, values=tuple(labels), textvariable=model, state="readonly", width=44)
    choice.pack(fill="x")
    fields = ttk.Frame(panel)
    fields.pack(fill="x", pady=7)
    ttk.Label(panel, text="Use coeficientes medidos ou ajustados ao seu fluido. Os valores iniciais são exemplos.",
              wraplength=420).pack(anchor="w", pady=(3, 8))
    variables = {}

    def refresh(_=None):
        for child in fields.winfo_children():
            child.destroy()
        variables.clear()
        key = labels[model.get()]
        existing = dict(studio.rheology_coeffs) if key == studio.rheology else {}
        for name, caption, default in RHEOLOGY[key][1]:
            row = ttk.Frame(fields)
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=caption).pack(side="left")
            value = tk.StringVar(value=str(existing.get(name, default)))
            variables[name] = value
            ttk.Entry(row, width=14, textvariable=value).pack(side="right")

    def apply():
        key = labels[model.get()]
        try:
            coeffs = validate_rheology(key, ((name, float(value.get().replace(",", ".")))
                                             for name, value in variables.items()))
        except ValueError as error:
            messagebox.showerror("Modelo reológico", str(error), parent=dialog)
            return
        studio.rheology, studio.rheology_coeffs = key, coeffs
        studio._schedule_preview()
        dialog.destroy()

    choice.bind("<<ComboboxSelected>>", refresh)
    refresh()
    ttk.Button(panel, text="Aplicar modelo", style="Accent.TButton", command=apply).pack(anchor="e")


def suggest_mesh(studio):
    try:
        project = studio._input()
    except ValueError as error:
        messagebox.showerror("Sugestão de malha", str(error), parent=studio.root)
        return
    flow, box, method = project.flow, project.geometry, project.mesh.method
    dialog, panel = panel_for(studio.root, "Sugestão de malha")
    char = tk.StringVar(value=f"{min(box.length, box.height, box.depth if not box.planar else math.inf):g}")
    goal = tk.StringVar(value="1")
    info = tk.StringVar()
    printable = {}
    ttk.Label(panel, text=f"{flow.fluid}   ·   U = {flow.inlet_speed:g} m/s   ·   ν = {flow.viscosity:.5g} m²/s").pack(anchor="w")
    for label, variable in (("Comprimento característico (m)", char), ("y⁺ alvo (RANS)", goal)):
        row = ttk.Frame(panel)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text=label).pack(side="left")
        ttk.Entry(row, width=16, textvariable=variable).pack(side="right")
    ttk.Label(panel, textvariable=info, wraplength=480, justify="left").pack(anchor="w", pady=6)
    can_apply = not project.external or not project.external["name"].lower().endswith(".msh")

    def update(*_):
        try:
            length, target = (float(var.get().replace(",", ".")) for var in (char, goal))
            re, size, wall, counts, first = mesh_estimate(box, flow.inlet_speed, flow.viscosity,
                                                        length, target, turbulent=flow.turbulent)
        except (ValueError, OverflowError, ZeroDivisionError):
            info.set("Preencha comprimentos e y⁺ com valores positivos.")
            apply_button.state(["disabled"])
            return
        printable.update(size=size, wall=wall, counts=counts)
        dimensions = " × ".join(map(str, counts[:2] if box.planar else counts))
        lines = [f"Re ≈ {re:.4g}   ·   tamanho geral ≈ {size:.4g} m   ·   junto à parede ≈ {wall:.4g} m",
                 f"Alternativa cartesiana: {dimensions} células por eixo (aprox.)."]
        if first is not None:
            lines.append(f"Distância inicial parede–centro a partir de y⁺ ≈ {first:.4g} m (placa plana).")
        if flow.rheology != "Newtonian":
            lines.append("Para este modelo reológico, a estimativa usa a viscosidade de referência indicada.")
        if not can_apply:
            lines.append("A malha MSH é fixa. Ajuste a resolução no Gmsh e importe novamente.")
        lines.append("Use o diâmetro hidráulico de um duto ou um comprimento relevante da geometria. "
                     "Confira independência de malha e, para RANS, o y⁺ obtido.")
        info.set("\n\n".join(lines))
        apply_button.state(["!disabled"] if can_apply else ["disabled"])

    def apply():
        if method in ("gmsh", "gmsh3d", "external"):
            studio.form["gmsh_size"][0].set(f"{printable['size']:.10g}")
            if method != "external":
                studio.form["gmsh_wall_size"][0].set(f"{printable['wall']:.10g}")
        else:
            counts = printable["counts"]
            if math.prod(counts) > 5_000_000 and not messagebox.askyesno(
                    "Sugestão de malha", "A estimativa excede cinco milhões de células. Aplicar mesmo assim?",
                    parent=dialog):
                return
            for key, count in zip(("nx", "ny", "nz"), counts):
                studio.form[key][0].set(str(count))
        dialog.destroy()

    apply_button = ttk.Button(panel, text="Aplicar tamanhos", style="Accent.TButton", command=apply)
    apply_button.pack(anchor="e")
    for variable in (char, goal):
        variable.trace_add("write", update)
    update()
