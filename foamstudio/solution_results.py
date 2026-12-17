"""Read solution fields and residual histories from OpenFOAM."""

import csv
import math
import re
from pathlib import Path

from .geometry import FACE_NAMES
from .quality import NUMBER


FIELD_ORDER = ("Ux", "Uy", "Uz", "p", "k", "omega", "epsilon",'nuTilda','kt','kl','q','zeta',
               'gammaInt','ReThetat','phit','f','v2','flm','fmm','Rxx','Rxy','Rxz','Ryy','Ryz','Rzz')
FIELD_PATTERN='|'.join(FIELD_ORDER)
TIME = re.compile(rf"^Time\s*=\s*({NUMBER})\s*$", re.I)
RESIDUAL = re.compile(rf"Solving for ({FIELD_PATTERN}),\s*Initial residual\s*=\s*({NUMBER})\s*,", re.I)
CONTINUITY = re.compile(
    rf"time step continuity errors\s*:\s*sum local\s*=\s*({NUMBER}),"
    rf"\s*global\s*=\s*({NUMBER}),\s*cumulative\s*=\s*({NUMBER})", re.I,
)
COURANT = re.compile(rf"Courant Number mean:\s*\S+\s+max:\s*({NUMBER})", re.I)
COURANT_VALUES = re.compile(rf"Courant Number mean:\s*({NUMBER})\s+max:\s*({NUMBER})", re.I)
FINAL_RESIDUAL = re.compile(
    rf"Solving for ({FIELD_PATTERN}),.*?Final residual\s*=\s*({NUMBER})\s*,", re.I,
)
SURFACE_VALUES = re.compile(
    rf"^(areaAverage|sum)\s*\(\s*([^)]*)\s*\)\s*of\s+(p|phi)\s*=\s*({NUMBER})(?:\s|$)", re.I,
)
SURFACE_HEADER = re.compile(r"^surfaceFieldValue\s+(?:pressure|flow)_(fsMonitorInlet|fsMonitorOutlet)\s+write:", re.I)
MONITOR_REGIONS = ("fsmonitorinlet", "fsmonitoroutlet")


def solver_failure_hint(path):
    first_courant = last_courant = None
    numeric_failure = read_fatal_detail = False
    with path.open(encoding="utf-8", errors="replace") as log:
        for line in log:
            line = line.strip()
            if read_fatal_detail and line:
                return f" OpenFOAM: {line}"
            if line.startswith("--> FOAM FATAL"):
                read_fatal_detail = True
            elif match := COURANT.search(line):
                last_courant = float(match[1])
                if first_courant is None:
                    first_courant = last_courant
            elif any(word in line.casefold() for word in ("sigfpe", "floating point exception")) and not line.startswith("trapFpe"):
                numeric_failure = True
    if numeric_failure and last_courant is not None:
        return f" Falha numérica com Courant máximo de {first_courant:.4g} no início e {last_courant:.4g} no último registro."
    return ""


class ResidualHistory:
    def __init__(self):
        self.time = None
        self.rows = {}

    def add(self, line):
        if match := TIME.match(line.strip()):
            current = float(match[1])
            self.time = current if math.isfinite(current) else None
        if self.time is not None and (match := RESIDUAL.search(line)):
            residual = float(match[2])
            if math.isfinite(residual):
                self.rows.setdefault(self.time, {}).setdefault(match[1], residual)
                return True
        return False


class SolverHistory(ResidualHistory):
    """Monitor records keyed by the OpenFOAM time or SIMPLE iteration."""

    def __init__(self, density=1000.0, accumulate=False):
        super().__init__()
        self.density = density
        self.accumulate = accumulate
        self.final = {}
        self.courant = {}
        self.continuity = {}
        self.pressure = {}
        self.flux = {}
        self.imbalance = {}
        self._pressure_boundaries = {}
        self._pending_courant = None
        self._continuity_offset = 0.0
        self._surface_region = None

    def surface_value(self, time, operation, region, field, value):
        if not math.isfinite(value):
            return False
        inlet = region.casefold() == "fsmonitorinlet"
        if operation.casefold() == "areaaverage" and field == "p":
            row = self._pressure_boundaries.setdefault(time, {})
            row[inlet] = value
            if len(row) == 2:
                self.pressure[time] = {"Δp": (row[True] - row[False]) * self.density}
                return True
        elif operation.casefold() == "sum" and field == "phi":
            row = self.flux.setdefault(time, {})
            row["Entrada" if inlet else "Saída"] = -value if inlet else value
            if len(row) == 2:
                incoming, outgoing = row["Entrada"], row["Saída"]
                denominator = max(abs(incoming), abs(outgoing))
                if denominator:
                    self.imbalance[time] = {"Desequilíbrio": 100 * (abs(outgoing - incoming) / denominator)}
                else:
                    self.imbalance.pop(time, None)
            return True
        return False

    def add(self, line):
        line = line.strip()
        if line.startswith("$ "):
            self._pending_courant = None
            self._surface_region = None
            if self.accumulate and self.continuity:
                self._continuity_offset = self.continuity[max(self.continuity)]["Acumulado"]
        if match := COURANT_VALUES.search(line):
            values = tuple(map(float, match.groups()))
            if all(map(math.isfinite, values)):
                self._pending_courant = dict(zip(("Médio", "Máximo"), values))
            return False
        changed = super().add(line)
        if self.time is None:
            return changed
        if TIME.match(line):
            self._surface_region = None
        if TIME.match(line) and self._pending_courant is not None:
            self.courant[self.time] = self._pending_courant
            self._pending_courant = None
            return True
        if match := FINAL_RESIDUAL.search(line):
            field, number = match.groups()
            value = float(number)
            if math.isfinite(value):
                self.final.setdefault(self.time, {})[field] = value
                return True
        if match := CONTINUITY.search(line):
            local, net, total = map(float, match.groups())
            if all(map(math.isfinite, (local, net, total))):
                self.continuity[self.time] = {"Local": local, "Global": net, "Acumulado": total + self._continuity_offset}
                return True
        if match := SURFACE_HEADER.match(line):
            self._surface_region = match[1]
        if match := SURFACE_VALUES.match(line):
            operation, region, field, value = match.groups()
            region = self._surface_region or region.strip()
            if region.casefold() in MONITOR_REGIONS:
                return self.surface_value(self.time, operation, region, field.casefold(), float(value))
        return changed


def load_solver_history(case, flow):
    monitor = SolverHistory(flow.density, flow.adaptive)
    log = case / f"{flow.solver}.log"
    if log.is_file():
        with log.open(encoding="utf-8", errors="replace") as lines:
            for line in lines:
                monitor.add(line)
    if not monitor.rows:
        monitor.rows = read_residuals(case / "residuals.csv")
    for operation, field, prefix in (
        ("areaAverage", "p", "pressure"), ("sum", "phi", "flow"),
    ):
        for region in ("fsMonitorInlet", "fsMonitorOutlet"):
            group = case / "postProcessing" / f"{prefix}_{region}"
            for table in group.glob("*/surfaceFieldValue.dat"):
                with table.open(encoding="ascii", errors="replace") as records:
                    for record in records:
                        values = record.split()
                        if len(values) == 2 and not values[0].startswith("#"):
                            try:
                                time, value = map(float, values)
                            except ValueError:
                                continue
                            if math.isfinite(time):
                                monitor.surface_value(time, operation, region, field, value)
    return monitor


def read_residuals(path: Path):
    if not path.is_file():
        return {}
    with path.open(encoding="ascii", newline="") as file:
        return {
            float(row["iteration"]): {field: float(row[field]) for field in FIELD_ORDER if row.get(field)}
            for row in csv.DictReader(file)
        }


def history(lines, accumulate=False):
    residuals = ResidualHistory()
    continuity = None
    offset = 0.0
    converged = False
    for line in lines:
        line = line.strip()
        if accumulate and line.startswith("$ ") and continuity:
            offset = continuity[2]
        residuals.add(line)
        if match := CONTINUITY.search(line):
            values = tuple(float(value) for value in match.groups())
            if all(math.isfinite(value) for value in values):
                continuity = values[0], values[1], values[2] + offset
        if re.search(r"^SIMPLE\b.*\bconverged in\b", line, re.I):
            converged = True
    return residuals.rows, continuity, converged


def read_values(entry: str, field_type: str, count: int, *, vectors=False):
    def parse(item):
        if field_type == "vector":
            values = tuple(float(token) for token in item.strip().removeprefix("(").removesuffix(")").split())
            if len(values) != 3 or not all(math.isfinite(value) for value in values):
                raise ValueError("Vetor inválido em um campo do OpenFOAM.")
            return values if vectors else math.hypot(*values)
        value = float(item)
        if not math.isfinite(value):
            raise ValueError("Valor não finito em um campo do OpenFOAM.")
        return value

    if match := re.fullmatch(r"uniform\s+(.+)", entry, re.S):
        value = parse(match[1])
        return [value] * count
    match = re.fullmatch(rf"nonuniform\s+List<{field_type}>\s+(\d+)\s*\((.*)\)\s*", entry, re.S)
    if not match or int(match[1]) != count:
        raise ValueError("Campo OpenFOAM com formato ou contagem incompatível com a malha.")
    items = re.findall(r"\([^()]*\)", match[2]) if field_type == "vector" else match[2].split()
    if len(items) != count:
        raise ValueError("Campo OpenFOAM com quantidade incorreta de valores.")
    return [parse(item) for item in items]


def internal_values(path: Path, field_type: str, count: int, *, vectors=False):
    data = path.read_text(encoding="ascii")
    match = re.search(r"^\s*internalField\s+([^;]+);", data, re.M)
    if not match:
        raise ValueError(f"Campo interno indisponível em {path}.")
    return read_values(match[1].strip(), field_type, count, vectors=vectors)


def patch_fluxes(path: Path, patch_sizes: dict) -> dict:
    if not path.is_file():
        return {}
    data = path.read_text(encoding="ascii")
    flux = {}
    for patch, n_faces in patch_sizes.items():
        match = re.search(rf"^\s*{re.escape(patch)}\s*\{{[^{{}}]*?\bvalue\s+([^;]+);", data, re.M)
        if match:
            flux[patch] = math.fsum(read_values(match[1].strip(), "scalar", n_faces))
    return flux


def summarize(case: Path, project, n_cells=None, boundary=None) -> dict:
    from .case_fields import CaseFields
    fields=CaseFields(case,decomposed=True if project.flow.decomposed_results else None)
    times=[t for t in fields.times if float(t)>0]
    if not times:
        raise RuntimeError("O solver terminou sem salvar os campos U e p após a inicialização.")
    latest=case/times[-1]
    nx, ny = project.mesh.nx, project.mesh.ny
    nz = 1 if project.geometry.planar else project.mesh.nz
    count = nx * ny * nz if n_cells is None else n_cells
    speed = fields.read(latest.name,'U','vector',count)
    pressure = fields.read(latest.name,'p','scalar',count)
    with (case / f"{project.flow.solver}.log").open(encoding="utf-8") as log:
        rows, continuity, converged = history(log, accumulate=project.flow.adaptive)
    with (case / "residuals.csv").open("w", encoding="ascii", newline="") as export:
        writer = csv.writer(export)
        writer.writerow(("iteration", *FIELD_ORDER))
        writer.writerows((f"{step:.17g}" if project.flow.transient else f"{step:g}",
                          *(values.get(field, "") for field in FIELD_ORDER))
                         for step, values in sorted(rows.items()))

    last_residuals = rows[max(rows)] if rows else {}
    metrics = {
        "Reynolds baseado na altura": project.flow.inlet_speed * project.geometry.height / project.flow.viscosity,
        "|U| mínimo (m/s)": min(speed),
        "|U| máximo (m/s)": max(speed),
        "p cinemática mínima (m²/s²)": min(pressure),
        "p cinemática máxima (m²/s²)": max(pressure),
    }
    if continuity:
        metrics.update(zip(("Continuidade local", "Continuidade global", "Continuidade acumulada"), continuity))
    roles = {name: role for name, role, _ in project.boundary_specs() if role in ("inlet", "outlet")}
    axis_face_counts = (ny * nz, nx * nz, nx * ny)
    names = tuple(roles)
    try:
        sizes = {name: axis_face_counts[FACE_NAMES.index(name) // 2] for name in names if name in FACE_NAMES}
        if boundary:
            data = boundary.read_text(encoding="ascii")
            for name in names:
                match = re.search(rf"(?m)^\s*{name}\s*\{{[^{{}}]*\bnFaces\s+(\d+)\s*;", data)
                if match:
                    sizes[name] = int(match[1])
        flux = fields.fluxes(latest.name,names) if fields.decomposed else patch_fluxes(latest / "phi", sizes)
    except (UnicodeError, ValueError):
        flux = {}
    if set(names) <= flux.keys():
        inlet = -math.fsum(flux[name] for name, role in roles.items() if role == "inlet")
        outlet = math.fsum(flux[name] for name, role in roles.items() if role == "outlet")
        metrics.update({"Vazão de entrada (m³/s)": inlet, "Vazão de saída (m³/s)": outlet})
        scale = max(abs(inlet), abs(outlet))
        if scale:
            metrics["Desequilíbrio de vazão (%)"] = 100 * abs(outlet - inlet) / scale
    if project.flow.adaptive:
        metrics["Células no último quadro"] = count
    return {
        "time": latest.name,
        "regime": project.flow.regime,
        "transient": project.flow.transient,
        "converged": converged,
        "metrics": metrics,
        "residuals": last_residuals,
    }
