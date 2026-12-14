"""Reference properties and material-dependent estimates for incompressible flow."""

import math


# Name, density (kg/m³), dynamic viscosity (Pa·s), reference temperature (°C).
# Round engineering reference values. Blends and grades are illustrative.
FLUIDS = {
    "Água e soluções": (
        ("Água — 5 °C", 999.97, 1.519e-3, 5), ("Água — 20 °C", 998.2, 1.002e-3, 20),
        ("Água — 40 °C", 992.2, .653e-3, 40), ("Água — 60 °C", 983.2, .466e-3, 60),
        ("Água — 80 °C", 971.8, .354e-3, 80), ("Água do mar — 35 g/kg", 1025, 1.08e-3, 20),
        ("Salmoura NaCl — 10% em massa", 1071, 1.2e-3, 20),
        ("Glicerina — 50% em massa em água", 1126, 6e-3, 20),
        ("Etilenoglicol — 50% em massa em água", 1070, 3.5e-3, 20),
        ("Propilenoglicol — 50% em massa em água", 1043, 6.4e-3, 20),
    ),
    "Gases e vapores": (
        ("Ar seco", 1.204, 1.825e-5, 20), ("Nitrogênio (N₂)", 1.165, 1.76e-5, 20),
        ("Oxigênio (O₂)", 1.331, 2.04e-5, 20), ("Dióxido de carbono (CO₂)", 1.84, 1.47e-5, 20),
        ("Monóxido de carbono (CO)", 1.165, 1.75e-5, 20), ("Hélio (He)", .166, 1.96e-5, 20),
        ("Argônio (Ar)", 1.661, 2.23e-5, 20), ("Neônio (Ne)", .839, 3.11e-5, 20),
        ("Criptônio (Kr)", 3.49, 2.48e-5, 20), ("Xenônio (Xe)", 5.48, 2.28e-5, 20),
        ("Hidrogênio (H₂)", .0838, 8.8e-6, 20), ("Metano (CH₄)", .667, 1.10e-5, 20),
        ("Etano (C₂H₆)", 1.26, 9.2e-6, 20), ("Propano (C₃H₈)", 1.87, 8.0e-6, 20),
        ("n-Butano gasoso (C₄H₁₀)", 2.48, 7.4e-6, 20), ("Amônia gasosa (NH₃)", .71, 9.8e-6, 20),
        ("Hexafluoreto de enxofre (SF₆)", 6.1, 1.5e-5, 20),
        ("Vapor de água — próximo à saturação a 1 atm", .598, 1.23e-5, 100),
    ),
    "Solventes e líquidos orgânicos": (
        ("Etanol", 789.3, 1.20e-3, 20), ("Metanol", 791.8, .59e-3, 20),
        ("Isopropanol", 785, 2.4e-3, 20), ("Acetona", 790, .32e-3, 20),
        ("Etilenoglicol", 1113, 1.61e-2, 25), ("Propilenoglicol", 1036, 4.0e-2, 25),
        ("Glicerina", 1261, 1.41, 20), ("n-Hexano", 659, .30e-3, 20),
        ("n-Heptano", 684, .41e-3, 20), ("n-Dodecano", 749, 1.48e-3, 20),
        ("Tolueno", 867, .59e-3, 20), ("Benzeno", 879, .65e-3, 20),
        ("Acetato de etila", 900, .45e-3, 20), ("Dimetilsulfóxido (DMSO)", 1100, 2.0e-3, 25),
        ("Dimetilformamida (DMF)", 944, .80e-3, 25), ("Tetraidrofurano (THF)", 889, .46e-3, 25),
    ),
    "Óleos e combustíveis": (
        ("Óleo hidráulico ISO VG 32", 860, .02752, 40), ("Óleo hidráulico ISO VG 46", 870, .04002, 40),
        ("Óleo hidráulico ISO VG 68", 880, .05984, 40), ("Óleo hidráulico ISO VG 100", 890, .0890, 40),
        ("Óleo de silicone — 10 cSt", 935, .00935, 25), ("Óleo de silicone — 100 cSt", 965, .0965, 25),
        ("Óleo de silicone — 1000 cSt", 970, .970, 25), ("Óleo vegetal — soja", 917, .058, 25),
        ("Óleo vegetal — oliva", 910, .081, 20), ("Óleo vegetal — mamona", 960, .65, 25),
        ("Gasolina — referência", 740, .55e-3, 20), ("Diesel — referência", 830, 2.5e-3, 40),
        ("Querosene — referência", 800, 1.6e-3, 20), ("Biodiesel — referência", 880, 4.0e-3, 40),
        ("Petróleo leve — valor ilustrativo", 850, .010, 25), ("Petróleo pesado — valor ilustrativo", 970, .50, 25),
    ),
    "Alimentos e fluidos biológicos": (
        ("Leite integral — referência", 1030, 2.0e-3, 20),
        ("Sacarose em água — 50% em massa", 1232, 1.55e-2, 20),
        ("Sacarose em água — 60% em massa", 1287, 5.9e-2, 20),
        ("Plasma sanguíneo — valor ilustrativo", 1025, 1.3e-3, 37),
        ("Sangue — aproximação a alto cisalhamento", 1060, 3.5e-3, 37),
    ),
    "Metais líquidos e refrigerantes": (
        ("Mercúrio líquido", 13546, 1.53e-3, 20), ("Gálio líquido", 6090, 1.9e-3, 35),
        ("Sódio líquido", 927, .68e-3, 100), ("Alumínio líquido", 2375, 1.3e-3, 700),
        ("Estanho líquido", 6970, 1.9e-3, 250), ("Nitrogênio líquido — a 1 atm", 808, .16e-3, -196),
        ("R134a líquido saturado — 20 °C", 1225, .211e-3, 20),
        ("R134a vapor saturado — 20 °C", 27.8, 1.16e-5, 20),
    ),
}


# Keyword, label, starting value for the OpenCFD transportProperties convention.
RHEOLOGY = {
    "Newtonian": ("Newtoniano", ()),
    "powerLaw": ("Lei de potência", (("k", "k (m²/s, γ̇ normalizada por 1 s⁻¹)", 1e-4),
                                   ("n", "Expoente n", .7), ("nuMin", "ν mínima (m²/s)", 1e-6),
                                   ("nuMax", "ν máxima (m²/s)", .01))),
    "BirdCarreau": ("Bird–Carreau", (("nu0", "ν a cisalhamento zero (m²/s)", .01),
                                    ("nuInf", "ν a alto cisalhamento (m²/s)", 1e-5),
                                    ("k", "Tempo k (s)", 1.), ("n", "Expoente n", .5),
                                    ("a", "Expoente de transição a", 2.))),
    "CrossPowerLaw": ("Cross", (("nu0", "ν a cisalhamento zero (m²/s)", .01),
                                ("nuInf", "ν a alto cisalhamento (m²/s)", 1e-5),
                                ("m", "Tempo m (s)", 1.), ("n", "Expoente n", .5))),
    "HerschelBulkley": ("Herschel–Bulkley / Bingham (n = 1)", (("nu0", "ν máxima (m²/s)", .02),
                           ("tau0", "Tensão de escoamento / ρ (m²/s²)", .002),
                           ("k", "k (m²/s, γ̇ normalizada por 1 s⁻¹)", 1e-4), ("n", "Expoente n", .8))),
    "Casson": ("Casson", (("m", "Viscosidade cinemática plástica (m²/s)", 4e-6),
                          ("tau0", "Tensão de escoamento / ρ (m²/s²)", 3e-6),
                          ("nuMin", "ν mínima (m²/s)", 3.9e-6),
                          ("nuMax", "ν máxima (m²/s)", 1.3e-5))),
}


def validate_rheology(model, values):
    if model not in RHEOLOGY:
        raise ValueError("Selecione um modelo reológico disponível.")
    supplied = dict(values)
    expected = RHEOLOGY[model][1]
    if (set(supplied) != {key for key, _, _ in expected} or
            any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in supplied.values())):
        raise ValueError("Informe todos os coeficientes reológicos com valores positivos e finitos.")
    if supplied.get("nuMin", 0) > supplied.get("nuMax", math.inf) or (
            "nuInf" in supplied and supplied["nuInf"] > supplied["nu0"]):
        raise ValueError("Revise os limites da viscosidade cinemática.")
    return tuple((key, supplied[key]) for key, _, _ in expected)


def transport_settings(flow):
    body = f"transportModel  {flow.rheology};\nnu  [0 2 -1 0 0 0 0] {flow.viscosity:.15g};\n"
    if flow.rheology != "Newtonian":
        rows = "".join(f"    {key} {value:.15g};\n" for key, value in flow.rheology_coeffs)
        body += f"{flow.rheology}Coeffs\n{{\n{rows}}}\n"
    return body


def mesh_estimate(box, speed, nu, length, goal, *, turbulent):
    if not all(math.isfinite(v) and v > 0 for v in (speed, nu, length, goal)):
        raise ValueError("Velocidade, viscosidade, comprimento e y⁺ alvo devem ser positivos e finitos.")
    reynolds = speed * length / nu
    if not math.isfinite(reynolds) or reynolds <= 0:
        raise ValueError("Revise as ordens de grandeza dos dados.")
    # External zero-pressure-gradient flat plate correlations, used only as starting estimates.
    layer = min(length, (0.37 * reynolds ** -.2 if turbulent else 5 * reynolds ** -.5) * length)
    core = min(length / 20, layer / 2, min(box.length, box.height, box.depth if not box.planar else math.inf) / 8)
    wall = min(layer / 10, core)
    y_first = None
    if turbulent and reynolds >= 5e5:
        friction = .0592 * reynolds ** -.2
        y_first = goal * nu / (speed * math.sqrt(friction / 2))
    counts = tuple(max(2, math.ceil(d / core)) for d in (box.length, box.height, box.depth))
    return reynolds, core, wall, (*counts[:2], 1 if box.planar else counts[2]), y_first
