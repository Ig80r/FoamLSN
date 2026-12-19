"""Presentation settings shared by the planar and volume result views."""

from dataclasses import dataclass, replace
import math
from array import array
from .frontend import widgets as tk
from .frontend import ttk, colorchooser, messagebox
from .glyph_sampling import ALL, NTH, BOUNDS, AREA, VOLUME, MODES


@dataclass(frozen=True)
class Style:
    background: str = ""
    position: str = "Direita"
    ticks: int = 5
    title: bool = True
    minimum: float | None = None
    maximum: float | None = None
    sampling: str = BOUNDS
    stride: int = 10
    seed: int = 42
    head: str = "Preenchida"
    opacity: int = 100
    axes: bool = True
    smooth: bool = False
    count: int = 150
    size: int = 22
    length_by: str = "Velocidade |U|"
    color_by: str = "Cor fixa"
    min_size: int = 2
    vector_width: int = 2
    arrow: str = "#ffffff"
    line: str = "#fff1d4"
    thickness: int = 2
    dots: bool = False
    particle: str = "#ffb14a"

    def theme(self, bg, fg, grid):
        if not self.background:
            return bg, fg, grid
        r, g, b = bytes.fromhex(self.background[1:])
        if .299*r + .587*g + .114*b > 145:
            return self.background, "#1a2825", "#869892"
        return self.background, "#f4f8fa", "#657672"

    def limits(self, values):
        return (min(values), max(values)) if self.minimum is None else (self.minimum, self.maximum)


def palette_index(value, low, high):
    return 128 if high == low else max(0, min(255, round(255 * (value-low)/(high-low))))


def legend(canvas, style, palette, low, high, unit, fg, volume=False):
    if style.position == "Oculta":
        return
    w, h = canvas.winfo_width(), canvas.winfo_height()
    horizontal = style.position == "Inferior"
    right = style.position == "Direita"
    x = w*.22 if horizontal else w-100 if right else 12
    y = h-40 if horizontal else 65
    span = w*.56 if horizontal else max(20, h-y-(110 if volume else 58))
    canvas.create_text(x, y-5, text=unit, fill=fg, anchor="sw", tags="legend")
    for i in range(64):
        a, b = i*span/64, (i+1)*span/64+1
        coords = (x+a, y, x+b, y+10) if horizontal else (x, y+a, x+12, y+b)
        index = round(255*i/63)
        color = palette[128 if high == low else index if horizontal else 255-index]
        canvas.create_rectangle(*coords, fill="#" + color.hex(), outline="", tags="legend")
    count = 1 if high == low else min(style.ticks, max(2, int(span/(85 if horizontal else 22))))
    for i in range(count):
        f = i/(count-1) if count > 1 else .5
        value = low+(high-low)*f if horizontal else high-(high-low)*f
        xy = (x+span*f, y+13) if horizontal else (x+17, y+span*f)
        canvas.create_text(*xy, text=f"{value:.4g}", anchor="n" if horizontal else "w", fill=fg, tags="legend")


DEFAULT_COLORMAP = "Clássico"
COMPONENTS = ("Velocidade Ux", "Velocidade Uy", "Velocidade Uz")
PRESSURE = "Pressão cinemática p"
VECTOR_FIELDS = ("Velocidade |U|", *COMPONENTS, PRESSURE, "Campo exibido")


def default_vector_style(style):
    return replace(style, sampling=AREA, count=2500, stride=10, seed=42,
                   head="Aberta", opacity=65, vector_width=1, arrow="#ffffff",
                   size=38, min_size=2, length_by="Velocidade |U|", color_by="Luz por velocidade")


def mapped_fields(style, rows, sites, pressure):
    """Normalize signed quantities over the full sample, independent of zoom."""
    result = {}
    for name in (style.color_by, style.length_by):
        if name in result or not rows:
            continue
        if name == PRESSURE:
            samples = [sum(pressure[i] for i in labels)/len(labels) for _,labels in sites]
        elif name in COMPONENTS:
            axis = COMPONENTS.index(name)
            samples = [vector[axis] for _,vector,_,_ in rows]
        else:
            continue
        lo,hi = min(samples),max(samples)
        scaled = [(v-lo)/(hi-lo) for v in samples] if hi>lo else [.5]*len(samples)
        result[name] = (lo,hi,scaled)
    return result


def glyph_style(style, speed, peak, scalar, low, high, palette, mapped=None, index=0):
    """Scalar values use the field legend. Speed uses the whole sampled plane."""
    speed_fraction = min(1., speed / peak) if peak else 0.
    field_fraction = max(0., min(1., (scalar-low)/(high-low))) if high != low else .5
    fraction = {"Velocidade |U|": speed_fraction, "Campo exibido": field_fraction}
    if mapped:
        for name, (_,_,samples) in mapped.items():
            fraction[name] = samples[index]
    length = style.min_size + (style.size-style.min_size)*fraction.get(style.length_by, 1.)
    if style.color_by == "Cor fixa":
        color = bytes.fromhex(style.arrow[1:])
    elif style.color_by == "Luz por velocidade":
        stops = ((40,69,172),(87,179,252),(184,247,255),(255,252,197),(239,120,48))
        pos = speed_fraction*4
        n = min(3,int(pos))
        color = bytes(round(a+(b-a)*(pos-n)) for a,b in zip(stops[n],stops[n+1]))
    else:
        color = palette[round(255*fraction[style.color_by])]
    return length, color


def arrows(canvas, rows, style, clip, legend_data, gpu, foreground, mapped=None):
    """Project direction on screen. Color and length stay independent of the camera."""
    x0, y0, x1, y1 = clip
    palette, low, high, peak = legend_data
    vertices = array("f")
    shades = bytearray()
    outlines = bytearray()
    for index,(x, y, u, v, speed, scalar) in enumerate(rows):
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            continue
        projected = math.hypot(u, v)
        if not math.isfinite(speed) or not math.isfinite(projected) or projected <= 1e-10*speed:
            continue
        length, color = glyph_style(style, speed, peak, scalar, low, high, palette, mapped, index)
        if length < 1:
            continue
        dx, dy = u/projected, v/projected
        a, b = x-dx*length/2, y-dy*length/2
        c, d = x+dx*length/2, y+dy*length/2
        if min(a,c) < x0 or min(b,d) < y0 or max(a,c) > x1 or max(b,d) > y1:
            continue
        head = min(8+style.vector_width, length*.45)
        half = min(style.vector_width*.5, head*.3)
        if style.head == "Aberta" and style.opacity < 100 and not gpu:
            base = palette[palette_index(scalar,low,high)]
            color = bytes(round(a+(b-a)*style.opacity/100) for a,b in zip(base,color))
        if style.head == "Aberta":
            head = min(12.,length*.4)
            p,q = c-dx*head,d-dy*head
            hx,hy = -dy*head*.34,dx*head*.34
            if gpu:
                vertices.extend((a,b,c,d,p+hx,q+hy,c,d,c,d,p-hx,q-hy))
                shades.extend((color+bytes((round(255*style.opacity/100),)))*6)
            else:
                canvas.create_line(a,b,c,d,p+hx,q+hy,c,d,p-hx,q-hy, fill="#"+color.hex(),
                                   width=style.vector_width, tags=("field","glyph"))
            continue
        if style.color_by != "Cor fixa":
            border = b"\x11\x1b\x22" if sum(color)>345 else b"\xe7\xf2\xf9"
            if gpu:
                outlines.extend(border*9)
            else:
                canvas.create_line(a,b,c,d, arrow="last", arrowshape=(head+1,head+1,head*.48+1),
                                   fill="#"+border.hex(), width=2*half+2, tags=("field","glyph"))
        if not gpu:
            canvas.create_line(a,b,c,d, arrow="last", arrowshape=(head,head,head*.48),
                               fill="#"+color.hex(), width=2*half, tags=("field","glyph"))
            continue
        p, q = c-dx*head, d-dy*head
        sx, sy = -dy*half, dx*half
        hx, hy = -dy*head*.48, dx*head*.48
        vertices.extend((a+sx,b+sy,a-sx,b-sy,p+sx,q+sy,
                         p+sx,q+sy,a-sx,b-sy,p-sx,q-sy,
                         c,d,p+hx,q+hy,p-hx,q-hy))
        shades.extend(color*9)
    if gpu and vertices:
        if style.head == "Aberta":
            gpu.draw_arrows(vertices, shades, outlines, style.vector_width)
        else:
            gpu.draw_arrows(vertices, shades, outlines)
    if mapped and style.position != "Oculta":
        for row,(name,(lo,hi,_)) in enumerate(mapped.items()):
            unit = "m²/s²" if name == PRESSURE else "m/s"
            channel = "Cor e comprimento" if style.color_by == style.length_by else (
                "Cor" if name == style.color_by else "Comprimento")
            canvas.create_text(canvas.winfo_width()-12,4+row*17,
                               text=f"{channel} · {name} · {lo:.3g} a {hi:.3g} {unit}",
                               anchor="ne",fill=foreground,tags="glyph-scale")
    if style.color_by == "Velocidade |U|" and style.position != "Oculta":
        canvas.create_text(canvas.winfo_width()-12,4+17*len(mapped or ()),text=f"Vetores   |U|   0 a {peak:.4g} m/s",
                           anchor="ne",fill=foreground,
                           tags="glyph-scale")


def settings(view):
    window = tk.Toplevel(view)
    window.configure(background=ttk.Style(view).lookup("TFrame", "background"))
    window.title("Aparência dos resultados")
    window.transient(view.winfo_toplevel())
    book = ttk.Notebook(window)
    book.pack(fill="both", expand=True, padx=12, pady=12)
    style = view.style_options
    values = {}
    widgets = {}
    def tab(name):
        frame = ttk.Frame(book, padding=14)
        book.add(frame, text=name)
        frame.columnconfigure(1, weight=1)
        return frame

    def field(frame, name, label, options=None):
        row = frame.grid_size()[1]
        initial = getattr(style, name)
        if isinstance(initial, bool):
            values[name] = tk.BooleanVar(window, initial)
            widget = ttk.Checkbutton(frame, text=label, variable=values[name])
            widget.grid(row=row, column=0, columnspan=2, sticky="w", pady=5)
            return
        var = values[name] = tk.StringVar(window, "" if initial is None else str(initial))
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", padx=(0,12), pady=6)
        if options == "color":
            def choose():
                color = colorchooser.askcolor(var.get() or "#ffffff", parent=window)[1]
                if color:
                    var.set(color)
                    widget.configure(bg=color)
            widget = tk.Button(frame, textvariable=var, command=choose, bg=initial or "#ddd", width=13)
            if name == "background":
                ttk.Button(frame, text="Usar tema", command=lambda: (var.set(""), widget.configure(bg="#ddd"))).grid(row=row, column=2)
        elif options:
            widget = ttk.Combobox(frame, textvariable=var, values=options, state="readonly", width=19)
        else:
            widget = ttk.Entry(frame, textvariable=var, width=14)
        widget.grid(row=row, column=1, sticky="ew", pady=2)
        widgets[name] = widget
    page = tab("Imagem e escala")
    field(page,"background","Cor de fundo","color")
    field(page,"position","Barra de cores",("Direita","Esquerda","Inferior","Oculta"))
    field(page,"ticks","Rótulos (2–10)")
    field(page,"minimum","Mínimo")
    field(page,"maximum","Máximo")
    field(page,"title","Mostrar título e instante")
    field(page,"axes","Mostrar eixos e moldura")
    field(page,"smooth","Suavizar cores entre células (2D · OpenGL)")
    ttk.Label(page,text="Deixe ambos os limites em branco para escala automática.").grid(columnspan=3,sticky="w")
    other_fields = set(values)
    page = tab("Vetores")
    field(page,"sampling","Distribuição",MODES if view.volume_mode else MODES[:-1])
    widgets["sampling"].configure(width=32)
    field(page,"count","Amostras (1–100.000)")
    field(page,"stride","Intervalo N")
    field(page,"seed","Semente aleatória")
    field(page,"head","Ponta da seta",("Aberta","Preenchida"))
    field(page,"opacity","Opacidade da seta aberta (%)")
    field(page,"color_by","Colorir por",("Cor fixa",*VECTOR_FIELDS,"Luz por velocidade"))
    field(page,"arrow","Cor fixa","color")
    field(page,"length_by","Comprimento por",("Uniforme",*VECTOR_FIELDS))
    for name in ("color_by","length_by"):
        widgets[name].configure(width=32)
    field(page,"min_size","Comprimento mínimo (0–200 px)")
    field(page,"size","Comprimento máximo (1–200 px)")
    field(page,"vector_width","Espessura (1–8 px)")
    vector_fields = values.keys() - other_fields
    ttk.Label(page, text="Ux, Uy, Uz e p usam a faixa do menor ao maior valor das amostras.",
              wraplength=460).grid(columnspan=3, sticky="w")
    hint = ttk.Label(page,wraplength=460,justify="left")
    hint.grid(columnspan=3, sticky="w", pady=4)
    def update_controls(*_):
        mode = values["sampling"].get()
        for name,active in (("stride",mode==NTH),("count",mode not in (ALL,NTH)),
                            ("seed", mode in (AREA,VOLUME)),("opacity",values["head"].get()=="Aberta")):
            widgets[name].configure(state="normal" if active else "disabled")
        hint.configure(text={
            ALL: "Todos os vértices do fluido. Malhas grandes podem demorar.",
            NTH: "Usa um vértice a cada N, na ordem da malha.",
            BOUNDS: "Distribui sobre os limites da vista e descarta pontos fora do fluido.",
            AREA: "Distribui pela área das células do plano ou corte. A semente fixa as posições.",
            VOLUME: "Mostra amostras do interior do fluido em 3D, sem a superfície opaca."
        }[mode])
    for key in ("sampling","head"):
        values[key].trace_add("write", update_controls)
    update_controls()
    if view.glyphs.get():
        book.select(page)
    page = tab("Traçado e partículas")
    field(page,"thickness","Espessura (1–10 px)")
    field(page,"line","Linhas de corrente","color")
    field(page,"dots","Marcar pontos nas linhas 2D")
    field(page,"particle","Partículas DEM","color")
    ttk.Label(page,text="A cor por velocidade em Traçado tem prioridade.").grid(columnspan=3,sticky="w")

    def apply():
        data = {k:v.get() for k,v in values.items()}
        try:
            for key, lo, hi in (("stride",1,10000000),("seed",0,2147483647),("opacity",1,100),("ticks",2,10),("count",1,100000),("size",1,200),("min_size",0,200),("vector_width",1,8),("thickness",1,10)):
                data[key] = int(data[key])
                if not lo <= data[key] <= hi:
                    raise ValueError
            if data["min_size"] > data["size"] and data["length_by"] != "Uniforme":
                raise ValueError
            for key in ("minimum","maximum"):
                raw = data[key].strip().replace(",",".")
                data[key] = float(raw) if raw else None
            a,b = data["minimum"],data["maximum"]
            if (a is None) != (b is None) or (a is not None and not (a < b and math.isfinite(b-a))):
                raise ValueError
        except (ValueError, OverflowError):
            messagebox.showerror("Aparência","Confira os intervalos. Informe mínimo e máximo em ordem crescente ou deixe ambos vazios.",parent=window)
            return
        view.style_options = replace(style, **data)
        view.colormap.set(palette.get())
        if book.index("current")==1 or any(data[k]!=getattr(style,k) for k in vector_fields):
            view.glyphs.set(True)
        if view.volume_mode and view.glyphs.get():
            if data["sampling"] == VOLUME:
                view.section_kind.set("Superfície")
                view.cut.state(["disabled"])
            elif not view.section_kind.get().startswith("Corte"):
                view.section_kind.set("Corte Z")
                view._volume_section_mode()
        window.destroy()
        view.refresh()
    actions = ttk.Frame(window)
    actions.pack(fill="x", padx=12, pady=(0,12))
    def preset():
        chosen = default_vector_style(style)
        for key in vector_fields:
            values[key].set(getattr(chosen,key))
        widgets["arrow"].configure(bg=chosen.arrow)
        book.select(1)
        palette.set(DEFAULT_COLORMAP)
    palette = tk.StringVar(window,view.colormap.get())
    ttk.Button(actions,text="Padrão",command=preset).pack(side="left")
    ttk.Button(actions,text="Aplicar",command=apply).pack(side="right")
    ttk.Button(actions,text="Cancelar",command=window.destroy).pack(side="right",padx=6)
    window.grab_set()
