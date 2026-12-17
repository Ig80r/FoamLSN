"""Initial estimates for unresolved CFDEM coupling and granular integration."""

import math
from dataclasses import dataclass


COUPLING_LABELS = {"auto": "Automático", "one_way": "Unidirecional · sem retorno ao fluido",
                   "two_way": "Bidirecional · partículas submalha", "resolved": "Fronteira imersa · partículas resolvidas"}


def coupling_regime(dem, fluid_density, cell_volume, *, occupancy=1, thickness=None):
    """Conservative initial screen, with independent size and loading criteria."""
    diameter = dem.diameter_um * 1e-6
    particle_volume = math.pi * diameter ** 3 / 6
    width = math.cbrt(cell_volume)
    if thickness and dem.coupling in ("auto", "resolved"):
        width = math.sqrt(cell_volume / thickness)
        volume_ratio = cell_volume / (math.pi * (diameter / 2) ** 2 * thickness)
        solids = occupancy / volume_ratio
        return "resolved", width / diameter, volume_ratio, solids, solids * dem.density / fluid_density
    if thickness:
        width = min(width, math.sqrt(cell_volume / thickness))
    volume_ratio = cell_volume / particle_volume
    solids = occupancy / volume_ratio
    loading = solids * dem.density / fluid_density
    if dem.coupling != "auto":
        regime = dem.coupling
    elif diameter >= width or volume_ratio < 3:
        regime = "resolved"
    elif solids <= 0.001 and loading <= 0.01:
        regime = "one_way"
    else:
        regime = "two_way"
    return regime, width / diameter, volume_ratio, solids, loading


@dataclass(frozen=True)
class DemSizing:
    rayleigh: float
    hertz: float
    relaxation: float
    estimated_speed: float
    step_limit: float
    substeps: int
    cell_ratio: float | None
    volume_ratio: float | None
    estimated_courant: float | None
    exchange_ratio: float
    exchange_limit: float


def dem_sizing(dem, *, cfd_dt, inlet_speed, kinematic_viscosity, fluid_density, min_cell_volume=None,
               cylinder_thickness=None, gravity_m_s2=9.81):
    diameter = dem.diameter_um * 1e-6
    radius = diameter / 2
    volume = math.pi * radius ** 2 * cylinder_thickness if cylinder_thickness else math.pi * diameter ** 3 / 6
    mu = kinematic_viscosity * fluid_density
    stokes_time = dem.density * diameter ** 2 / (18 * mu)
    # Include gravity in the speed scale even when the inlet is at rest.
    speed = max(abs(inlet_speed), math.sqrt(gravity_m_s2 * diameter), 1e-12)
    reynolds = speed * diameter / kinematic_viscosity
    relaxation = stokes_time / (1 + 0.15 * reynolds ** 0.687) if reynolds <= 1000 else (
        4 * dem.density * diameter / (3 * fluid_density * 0.44 * speed)
    )
    shear = dem.young_pa / (2 * (1 + dem.poisson))
    rayleigh = math.pi * radius * math.sqrt(dem.density / shear) / (0.1631 * dem.poisson + 0.8766)
    mass_effective = dem.density * volume / 2
    young_effective = dem.young_pa / (2 * (1 - dem.poisson ** 2))
    hertz = 2.87 * (mass_effective ** 2 / (radius / 2 * young_effective ** 2 * 2 * speed)) ** 0.2
    limit = 0.1 * min(rayleigh, hertz, relaxation)
    scale = math.cbrt(min_cell_volume) if min_cell_volume is not None and min_cell_volume > 0 else None
    exchange_limit = min(0.005 * relaxation, scale / speed) if scale else 0.005 * relaxation
    return DemSizing(rayleigh, hertz, relaxation, speed, limit, max(1, math.ceil(cfd_dt / limit)),
                     scale / diameter if scale else None, min_cell_volume / volume if scale else None,
                     speed * cfd_dt / scale if scale else None, cfd_dt / relaxation, exchange_limit)
