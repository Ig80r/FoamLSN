"""Case gravity controls shared by CFD and CFD–DEM."""

from .frontend import widgets as tk
from .frontend import ttk

from .project import Gravity
from .frontend import ScrollForm


AXES = ("-X", "+X", "-Y", "+Y", "-Z", "+Z")


class GravityPanel(ttk.Frame):
    def __init__(self, parent, on_change):
        super().__init__(parent)
        self.on_change = on_change
        self.loading = False
        self.planar, self.coupled, self.editable = True, False, False
        self.enabled = tk.BooleanVar(master=self, value=False)
        self.axis = tk.StringVar(master=self, value="-Y")
        self.acceleration = tk.StringVar(master=self, value="9.81")
        self.scroll = ScrollForm(self, width=400)
        self.scroll.pack(fill="both", expand=True)
        body = self.scroll.body
        ttk.Label(body, text="Campo gravitacional", style="Section.TLabel").pack(anchor="w", pady=(0,12))
        self.toggle = ttk.Checkbutton(body, text="Ativar gravidade neste caso", variable=self.enabled)
        self.toggle.pack(anchor="w", pady=(0,18))
        ttk.Label(body, text="Eixo e sentido").pack(anchor="w", pady=(0,4))
        self.selector = ttk.Combobox(body, textvariable=self.axis, values=AXES, state="readonly", width=20)
        self.selector.pack(anchor="w", pady=(0,12))
        ttk.Label(body, text="Intensidade (m/s²)").pack(anchor="w", pady=(0,4))
        self.entry = ttk.Entry(body, textvariable=self.acceleration, width=22)
        self.entry.pack(anchor="w", pady=(0,12))
        ttk.Label(body, text="Referência terrestre: 9,81 m/s². O sinal vem da direção escolhida.",
                  style="Muted.TLabel", wraplength=580, justify="left").pack(anchor="w", pady=(0,18))
        self.summary = tk.StringVar(master=self)
        ttk.Label(body, textvariable=self.summary, style="Section.TLabel", wraplength=580,
                  justify="left").pack(anchor="w", pady=(0,18))
        self.explanation = tk.StringVar(master=self)
        self.help = ttk.Label(body, textvariable=self.explanation, wraplength=650, justify="left", style="Muted.TLabel")
        self.help.pack(anchor="w")
        self.warning = ttk.Label(body, wraplength=580, justify="left")
        self.warning.pack(anchor="w", pady=12)
        body.bind("<Configure>", lambda event: self.help.configure(wraplength=max(200,event.width-20)), add="+")
        for variable in (self.enabled,self.axis,self.acceleration):
            variable.trace_add("write",self._changed)
        self.refresh()

    def load(self, gravity):
        self.loading = True
        self.enabled.set(gravity.enabled)
        self.axis.set(gravity.axis)
        self.acceleration.set(f"{gravity.acceleration:.12g}")
        self.loading = False
        self.refresh()

    def read(self):
        try:
            magnitude = float(self.acceleration.get().strip().replace(",", "."))
        except ValueError as error:
            if self.enabled.get():
                raise ValueError("Informe uma intensidade de gravidade válida em m/s².") from error
            magnitude = 9.81
        return Gravity(self.enabled.get(),self.axis.get(),magnitude)

    def set_context(self, *, planar, coupled, editable):
        self.planar, self.coupled, self.editable = planar, coupled, editable
        self.refresh()

    def refresh(self):
        enabled = self.editable and self.enabled.get()
        self.toggle.configure(state="normal" if self.editable else "disabled")
        self.selector.configure(values=AXES[:4] if self.planar else AXES,
                                state="readonly" if enabled else "disabled")
        self.entry.configure(state="normal" if enabled else "disabled")
        self.explanation.set(
            "CFD–DEM: o mesmo vetor define o peso das partículas e o empuxo do fluido. "
            "Desativar zera ambos. A pressão do fluido neste modelo não inclui a parcela hidrostática."
            if self.coupled else
            "CFD: aplica uma aceleração uniforme à equação de movimento do fluido. "
            "A pressão calculada inclui a parcela hidrostática. Este controle não ativa convecção térmica."
        )
        try:
            gravity = self.read()
            gravity.validate_dimension(self.planar)
            vector = "  ".join(f"{axis}: {value:g}" for axis,value in zip("XYZ",gravity.vector))
            self.summary.set("Gravidade desativada · g = (0, 0, 0) m/s²" if not gravity.enabled else
                             f"Vetor aplicado (m/s²)\n{vector}")
            self.warning.configure(text="Em 2D no plano XY, a gravidade pode atuar em X ou Y." if self.planar else
                                   "Em 3D, escolha X, Y ou Z e o sentido positivo ou negativo.")
        except ValueError as error:
            self.summary.set(str(error))

    def _changed(self,*_):
        if not self.loading:
            self.refresh()
            self.on_change()

    def set_theme(self,dark):
        self.scroll.canvas.configure(background="#151B1A" if dark else "#F5F5EF")
