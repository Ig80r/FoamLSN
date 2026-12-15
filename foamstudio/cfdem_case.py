"""Build consistent CFD and DEM inputs for rectangular settling and channel cases."""

import math
import re
from dataclasses import dataclass, replace

from .geometry import FACE_NAMES, BoundaryRoles, foam_vector
from .mesh import block_mesh_dict, dictionary_header
from .project import Box, Flow, Project, Resolution
from .turbulence import ras_fields


@dataclass(frozen=True)
class CoupledBox:
    box: Box
    mesh: Resolution
    axis: int
    speed: float
    turbulent: bool

    @property
    def dimensions(self):
        return self.box.length, self.box.height, self.box.depth

    @property
    def cells(self):
        return self.mesh.nx, self.mesh.ny, 1 if self.box.planar else self.mesh.nz

    def validate(self, diameter):
        if self.axis not in (0, 1) or not math.isfinite(self.speed) or self.speed < 0:
            raise ValueError("Informe uma velocidade de entrada finita e não negativa.")
        if self.turbulent and self.speed == 0:
            raise ValueError("Para usar k-ε, informe uma velocidade de entrada maior que zero.")
        if self.cells[1] < 2:
            raise ValueError("Use pelo menos duas células em Y para os dois processos MPI.")
        if diameter is None or not math.isfinite(diameter) or not 0 < diameter < min(self.dimensions):
            raise ValueError("O diâmetro da partícula deve ser menor que a menor dimensão do domínio.")


def configure_box(case, setup, diameter, dem):
    """Apply geometry, flow and wall changes together on the temporary case."""
    cfd = case / "CFD"
    roles = ["wall"] * 6
    inlet = setup.axis * 2
    roles[inlet:inlet + 2] = ("inlet", "outlet")
    geometry = Project("CFD–DEM", setup.box, replace(setup.mesh, method="uniform"),
                       boundaries=BoundaryRoles(roles))
    (cfd / "system/blockMeshDict").write_text(block_mesh_dict(geometry), encoding="ascii")
    patches = list(zip(FACE_NAMES, roles))
    if setup.box.planar:
        patches = patches[:4] + [("frontAndBack", "empty")]

    velocity = foam_vector(tuple(setup.speed if axis == setup.axis else 0.0 for axis in range(3)))
    for path in (cfd / "0").iterdir():
        if not path.is_file():
            continue
        data = path.read_text(encoding="utf-8")
        base = re.split(r"(?m)^[ \t]*boundaryField\b", data, maxsplit=1)
        if len(base) != 2:
            continue
        field = base[0]
        conditions = {role: "zeroGradient" for _, role in patches}
        if path.name == "U":
            conditions.update(inlet=f"fixedValue; value uniform {velocity}", wall="fixedValue; value uniform (0 0 0)")
        if path.name == "p":
            conditions["outlet"] = "fixedValue; value uniform 0"
        conditions["empty"] = "empty"
        boundaries = "\n".join(f"    {patch} {{ type {conditions[role]}; }}" for patch, role in patches)
        path.write_text(field + f"boundaryField\n{{\n{boundaries}\n}}\n", encoding="utf-8", newline="\n")

    if setup.turbulent:
        flow = Flow(inlet_speed=setup.speed, regime="ke_transient", turbulent_length=0.07 * min(setup.dimensions))
        for relative, data in ras_fields(flow, patches).items():
            (cfd / relative).write_text(data, encoding="ascii")
        turbulence = dictionary_header("turbulenceProperties") + (
            "simulationType RAS;\nRAS\n{\n    RASModel kEpsilon;\n    turbulence on;\n    printCoeffs off;\n}\n"
        )
        (cfd / "constant/turbulenceProperties").write_text(turbulence, encoding="ascii")

    if setup.box.planar:
        coupling = cfd / "constant/couplingProperties"
        data = coupling.read_text(encoding="utf-8")
        data, count = re.subn(r"(?m)^([ \t]*voidFractionModel\s+)\w+", r"\g<1>centre", data)
        if count != 1:
            raise ValueError("Não foi possível configurar a fração de fluido do caso 2D.")
        if not re.search(r"(?m)^[ \t]*centreProps\b", data):
            data += "\ncentreProps\n{\n    alphaMin 0.1;\n}\n"
        coupling.write_text(data, encoding="utf-8", newline="\n")

    dimensions = setup.dimensions
    bounds = " ".join(f"0 {value:.15g}" for value in dimensions)
    center = " ".join(f"{value / 2:.15g}" for value in dimensions)
    walls = []
    for axis, dimension in enumerate(dimensions):
        for side, position in enumerate((0, dimension)):
            if roles[2 * axis + side] == "wall":
                plane = "xyz"[axis] + "plane"
                walls.append(f"fix wall{axis}{side} all wall/gran model hertz tangential history "
                             f"primitive type 1 {plane} {position:.15g}")

    dem = re.sub(r"(?m)^region[ \t]+reg\b.*$", f"region reg block {bounds} units box", dem)
    dem = re.sub(r"(?m)^create_atoms\b.*$", f"create_atoms 1 single {center} units box", dem)
    dem = re.sub(r"(?m)^fix[ \t]+\w+[ \t]+all[ \t]+wall/gran.*(?:\nfix[ \t]+\w+[ \t]+all[ \t]+wall/gran[^\n]*)*",
                 "\n".join(walls), dem)
    dem = re.sub(r"(?m)^neighbor[ \t]+\S+", f"neighbor {diameter:.15g}", dem)
    dem = re.sub(r"(?m)\bbinsize[ \t]+\S+", f"binsize {max(2 * diameter, min(dimensions) / 4):.15g}", dem)
    (case / "DEM/in.liggghts_run").write_text(dem, encoding="utf-8", newline="\n")
