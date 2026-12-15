"""Project parameters, validation, and atomic persistence."""

import json
import math
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .geometry import FACE_NAMES, PATCH_TYPES, BoundaryRoles, Part, Profile, Solid, inward
from .fluids import validate_rheology
from .planar import edges, inside, intersections
from .surfaces import section
from .periodic import validate_pairs

GMSH_ALGORITHMS = {"auto": ("Automático", 2), "delaunay": ("Delaunay", 5),
                   "frontal": ("Frontal-Delaunay", 6), "adapt": ("MeshAdapt", 1),
                   "bamg": ("BAMG", 7), "quads": ("Frontal para quadrângulos", 8)}
MESH_METHODS = {"gmsh": "Gmsh 2D", "gmsh3d": "Gmsh 3D · tetraedros", "uniform": "Cartesiana uniforme", "graded": "Hexaédrica graduada",
                "local": "Refino local 2D · perto dos objetos",
                "snappy2d": "snappyHexMesh · seção 2D",
                "ogrid": "O-grid 2D · ajustada ao contorno", "snappy": "snappyHexMesh 3D",
                "external": "Gmsh · arquivo importado"}


LEGACY_PLANAR_METHODS = ("local", "ogrid")
BODY_FITTED_ADAPTIVE_METHODS = ("gmsh", "snappy2d")
ADAPTIVE_METHODS = ("uniform", "graded", *BODY_FITTED_ADAPTIVE_METHODS)


def mesh_methods(planar, *, imported=False, legacy=None):
    if imported:
        return {"external": MESH_METHODS["external"]}
    keys = (*BODY_FITTED_ADAPTIVE_METHODS, "uniform", "graded") if planar else ("gmsh3d", "uniform", "graded", "snappy")
    if planar and legacy in LEGACY_PLANAR_METHODS:
        keys += (legacy,)
    return {key: MESH_METHODS[key] for key in keys}


FLOW_MODELS = {
    "laminar": "Laminar", "sst": "k-ω SST", "ke": "k-ε padrão", "realizable": "k-ε realizável",
    "rng": "k-ε RNG", "ko": "k-ω padrão",
}
RAS_MODELS = {"sst": "kOmegaSST", "ke": "kEpsilon", "realizable": "realizableKE", "rng": "RNGkEpsilon", "ko": "kOmega"}
FLOW_REGIMES = {"steady", "transient", *RAS_MODELS, *(model + "_transient" for model in RAS_MODELS)}
@dataclass(frozen=True)
class Box:
    length: float = 1.0
    height: float = 0.2
    depth: float = 0.02
    planar: bool = True

    def __post_init__(self):
        if type(self.planar) is not bool:
            raise ValueError("Selecione uma geometria 2D ou 3D.")
        for value in (self.length, self.height, self.depth):
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError("As dimensões em metros devem ser finitas e positivas.")


@dataclass(frozen=True)
class Resolution:
    nx: int = 60
    ny: int = 20
    nz: int = 1
    method: str = "uniform"
    gx: float = 1.0
    gy: float = 1.0
    gz: float = 1.0
    refinement: int = 1
    radial_cells: int = 16
    radial_grading: float = 3.0
    refine_band: float = 0.025
    gmsh_algorithm: str = "delaunay"
    gmsh_size: float = 0.0
    gmsh_wall_size: float = 0.0
    gmsh_quads: bool = False

    def __post_init__(self):
        if any(type(value) is not int or value < 1 for value in (self.nx, self.ny, self.nz)):
            raise ValueError("O número de células por eixo deve ser um inteiro positivo.")
        if self.method not in MESH_METHODS:
            raise ValueError("Selecione um método de malha.")
        if any(type(value) not in (int, float) or not math.isfinite(value) or value <= 0
               for value in (self.gx, self.gy, self.gz)):
            raise ValueError("As razões de graduação devem ser finitas e positivas.")
        if type(self.refinement) is not int or self.refinement < 0:
            raise ValueError("Informe um nível de refinamento inteiro não negativo.")
        if type(self.radial_cells) is not int or self.radial_cells < 1:
            raise ValueError("Informe um número inteiro positivo de camadas radiais.")
        if (type(self.radial_grading) not in (int, float) or not math.isfinite(self.radial_grading)
            or self.radial_grading < 1):
            raise ValueError("A concentração junto à parede deve ser maior ou igual a 1.")
        if self.method == "ogrid" and 2 * (self.nx + self.ny) * self.radial_cells > 2_147_483_647:
            raise ValueError("A contagem do O-grid excede o intervalo de índices de 32 bits.")
        if type(self.refine_band) not in (int, float) or not math.isfinite(self.refine_band) or self.refine_band <= 0:
            raise ValueError("A largura da faixa de refino deve ser positiva e finita.")
        if self.method == "local" and self.refinement < 1:
            raise ValueError("Informe pelo menos um nível de refino local.")
        if self.gmsh_algorithm not in GMSH_ALGORITHMS or type(self.gmsh_quads) is not bool:
            raise ValueError("Escolha um algoritmo Gmsh válido.")
        if any(type(n) not in (int, float) or not math.isfinite(n) or n < 0
               for n in (self.gmsh_size, self.gmsh_wall_size)):
            raise ValueError("No Gmsh, use tamanhos positivos ou zero para automático.")


RECONSTRUCTION_MODES = {"all": "Todos os tempos", "sample": "Quantidade de quadros", "latest": "Somente o último"}


@dataclass(frozen=True)
class Flow:
    inlet_speed: float = 0.1
    outlet_pressure: float = 0.0
    viscosity: float = 0.001
    iterations: int = 500
    tolerance: float = 1e-6
    regime: str = "steady"
    delta_t: float = 0.01
    intensity: float = 0.05
    turbulent_length: float = 0.01
    cores: int = 1
    use_gpu: bool = False
    adaptive: bool = False
    adapt_interval: int = 5
    adapt_passes: int = 3
    adapt_threshold: float = 0.05
    adapt_gradient: float = 30.0
    outer_correctors: int = 1
    pressure_correctors: int = 2
    non_orthogonal: int = 1
    fluid: str = "Personalizado"
    density: float = 1000.0
    temperature: float = 20.0
    rheology: str = "Newtonian"
    rheology_coeffs: tuple = ()
    max_courant: float = 0.5
    reconstruction: str = "all"
    reconstruction_frames: int = 10
    adapt_coarsen_gradient: float | None = None
    adapt_refine_percent: float = 10.0

    def __post_init__(self):
        if (not isinstance(self.fluid, str) or not self.fluid.strip() or
                type(self.density) not in (int, float) or not math.isfinite(self.density) or self.density <= 0 or
                type(self.temperature) not in (int, float) or not math.isfinite(self.temperature) or
                self.temperature <= -273.15):
            raise ValueError("Informe um fluido, densidade positiva e temperatura de referência acima do zero absoluto.")
        object.__setattr__(self, "rheology_coeffs", validate_rheology(self.rheology, self.rheology_coeffs))
        values = (self.inlet_speed, self.outlet_pressure, self.viscosity, self.tolerance)
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in values):
            raise ValueError("Os parâmetros do escoamento devem ser números finitos.")
        if self.inlet_speed <= 0 or self.viscosity <= 0:
            raise ValueError("A velocidade de entrada e a viscosidade devem ser positivas.")
        if not 0 < self.tolerance < 1:
            raise ValueError("A tolerância deve estar entre zero e um.")
        if type(self.iterations) is not int or not 1 <= self.iterations <= 2_147_483_647:
            raise ValueError("Informe um número inteiro positivo de iterações, no intervalo de 32 bits.")
        if self.regime not in FLOW_REGIMES:
            raise ValueError("Selecione um regime de escoamento.")
        if type(self.cores) is not int or self.cores < 1 or type(self.use_gpu) is not bool:
            raise ValueError("Informe um número de núcleos inteiro e positivo.")
        if any(type(value) not in (int, float) or not math.isfinite(value) or value <= 0
               for value in (self.delta_t, self.intensity, self.turbulent_length)):
            raise ValueError("Passo de tempo, intensidade e escala de turbulência devem ser positivos e finitos.")
        if self.transient and not math.isfinite(self.iterations * self.delta_t):
            raise ValueError("O tempo total da simulação deve ser finito.")
        if (type(self.max_courant) not in (int, float) or not math.isfinite(self.max_courant)
                or self.max_courant < 0):
            raise ValueError("O limite de Courant deve ser positivo ou zero para usar passo fixo.")
        if not isinstance(self.reconstruction, str) or self.reconstruction not in RECONSTRUCTION_MODES:
            raise ValueError("Escolha um modo de reconstrução.")
        if type(self.reconstruction_frames) is not int or not 1 <= self.reconstruction_frames <= 2_147_483_647:
            raise ValueError("A quantidade de quadros para reconstrução deve ser um inteiro positivo.")
        if self.intensity > 1:
            raise ValueError("Informe a intensidade turbulenta como fração entre 0 e 1.")
        if any(type(n) is not int or n < minimum for n, minimum in
               ((self.outer_correctors, 1), (self.pressure_correctors, 1), (self.non_orthogonal, 0))):
            raise ValueError("Correctores externos e de pressão devem ser positivos, e os não ortogonais ≥ 0.")
        if (type(self.adaptive) is not bool or type(self.adapt_interval) is not int or self.adapt_interval < 1
            or type(self.adapt_passes) is not int or self.adapt_passes < 1
            or any(type(value) not in (int, float) or not math.isfinite(value) or value <= 0
                   for value in (self.adapt_threshold, self.adapt_gradient))):
            raise ValueError("Informe intervalo, limite de passagens e limiar positivos para a malha adaptativa.")
        if self.adaptive and self.regime != "transient":
            raise ValueError("A malha adaptativa requer o regime laminar transiente.")
        if (type(self.adapt_refine_percent) not in (int, float)
                or not 0 < self.adapt_refine_percent <= 100):
            raise ValueError("Informe um limite de células a refinar maior que 0% e de até 100%.")
        lower = self.adapt_coarsen_gradient
        if lower is not None and (type(lower) not in (int, float) or not 0 <= lower < self.adapt_gradient):
            raise ValueError("O limiar de desrefino deve ser menor que o de refino. Use zero para desativá-lo.")

    @property
    def solver(self):
        return "pimpleFoam" if self.transient else "simpleFoam"

    @property
    def transient(self):
        return self.regime == "transient" or self.regime.endswith("_transient")

    @property
    def courant_controlled(self):
        return self.transient and self.ras_model is not None and self.max_courant > 0

    @property
    def selected_reconstruction(self):
        return self.transient and self.cores > 1 and self.reconstruction != "all"

    @property
    def ras_model(self):
        return RAS_MODELS.get(self.regime.removesuffix("_transient"))

    @property
    def turbulence_dissipation(self):
        return "omega" if self.ras_model in ("kOmega", "kOmegaSST") else "epsilon"


@dataclass(frozen=True)
class DemSettings:
    diameter_um: float = 100.0
    density: float = 3000.0
    substeps: int = 100
    particles: int = 1
    young_pa: float = 5e6
    poisson: float = 0.45
    positions_m: tuple = ()
    exit_patches: tuple[str, ...] | None = None
    use_positions: bool = True
    coupling: str = "auto"

    def __post_init__(self):
        if not all(math.isfinite(value) and value > 0 for value in (self.diameter_um, self.density)):
            raise ValueError("Diâmetro e densidade da partícula devem ser positivos e finitos.")
        if type(self.substeps) is not int or self.substeps < 1:
            raise ValueError("Informe um número inteiro positivo de passos DEM por troca.")
        if type(self.particles) is not int or self.particles < 1:
            raise ValueError("Informe uma quantidade inteira positiva de partículas.")
        if not math.isfinite(self.young_pa) or self.young_pa <= 0 or not 0 <= self.poisson < 0.5:
            raise ValueError("Informe módulo de Young positivo e Poisson entre 0 e 0,5 (exclusivo).")
        points = tuple(tuple(point) for point in self.positions_m)
        if any(len(point) not in (2, 3) or any(type(v) not in (int, float) or not math.isfinite(v) for v in point)
               for point in points):
            raise ValueError("Cada posição precisa de X Y ou X Y Z em metros, com coordenadas finitas.")
        object.__setattr__(self, "positions_m", points)
        if type(self.use_positions) is not bool:
            raise ValueError("Selecione o modo de inserção das partículas.")
        if self.coupling not in ("auto", "one_way", "two_way", "resolved"):
            raise ValueError("Selecione um regime de acoplamento CFD–DEM válido.")
        if not points:
            object.__setattr__(self, "use_positions", True)
        if self.positions_for_insertion:
            object.__setattr__(self, "particles", len(points))
        if self.exit_patches is not None:
            names = tuple(self.exit_patches)
            if any(not isinstance(name, str) or not name.strip() for name in names):
                raise ValueError("Use nomes válidos de fronteiras para as saídas DEM.")
            object.__setattr__(self, "exit_patches", tuple(sorted(set(names))))

    @property
    def positions_for_insertion(self):
        return self.positions_m if self.use_positions else ()


@dataclass(frozen=True)
class Project:
    name: str
    geometry: Box = field(default_factory=Box)
    mesh: Resolution = field(default_factory=Resolution)
    flow: Flow = field(default_factory=Flow)
    solids: tuple[Solid, ...] = ()
    boundaries: BoundaryRoles = field(default_factory=BoundaryRoles)
    profile: Profile | None = None
    parts: tuple[Part, ...] = ()
    volume_roles: tuple = ()
    external: dict | None = None
    patch_pairs: tuple = ()
    dem: DemSettings | None = None

    def __post_init__(self):
        object.__setattr__(self, "patch_pairs", validate_pairs(self.patch_pairs))
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Informe um nome para o projeto.")
        if self.mesh.method == "external":
            if (not isinstance(self.external, dict) or self.external.get("dimension") != (2 if self.geometry.planar else 3)
                    or self.solids or self.parts or self.profile):
                raise ValueError("A malha importada precisa de um arquivo Gmsh compatível com a dimensão.")
            if (not isinstance(self.external.get("name"), str) or not isinstance(self.external.get("data"), str)
                    or type(self.external.get("scale")) not in (int, float)
                    or not math.isfinite(self.external["scale"]) or self.external["scale"] <= 0
                    or not isinstance(self.external.get("roles", {}), dict)
                    or any(role not in ("inlet", "outlet", "wall", "slip", "cyclic")
                           for role in self.external.get("roles", {}).values())):
                raise ValueError("Arquivo Gmsh importado ou atribuições de grupos inválidos.")
        elif self.external is not None:
            raise ValueError("Selecione o método de importação Gmsh para usar o arquivo do projeto.")
        nz = 1 if self.geometry.planar else self.mesh.nz
        if self.mesh.nx * self.mesh.ny * nz > 2_147_483_647:
            raise ValueError("A contagem de células excede o intervalo de índices de 32 bits.")
        for solid in self.solids:
            solid.check_domain(self.geometry)
        roles = tuple(tuple(item) for item in self.volume_roles)
        if (len(roles) != len(dict(roles)) or any(type(tag) is not int or tag < 1 or role not in
                ("inlet", "outlet", "wall", "slip", "cyclic") for tag, role in roles)):
            raise ValueError("Condições inválidas na montagem 3D.")
        object.__setattr__(self, "volume_roles", roles)
        paired = {name for a,b,_ in self.patch_pairs for name in (a,b)}
        patch_roles = self.external.get("roles", {}) if self.external else {f"cad_{tag}":role for tag,role in roles}
        if self.patch_pairs and self.mesh.method not in ("gmsh3d", "external"):
            raise ValueError("Pares de patches são usados por CAD 3D e malhas Gmsh importadas.")
        if paired != {name for name,role in patch_roles.items() if role == "cyclic"}:
            raise ValueError("Configure as duas parceiras para cada fronteira periódica do Gmsh.")
        if self.profile:
            if not self.geometry.planar or self.mesh.method != "gmsh":
                raise ValueError("O contorno desenhado requer Gmsh 2D.")
            x, y = self.geometry.length, self.geometry.height
            contour = self.profile.samples[0]
            tolerance = max(x, y) * 1e-12
            if any(not (-tolerance <= a <= x + tolerance and -tolerance <= b <= y + tolerance) for a, b in contour):
                raise ValueError("Mantenha o contorno dentro das dimensões da prancheta.")
            for solid in self.solids:
                loop = section(solid)
                if (not all(inside(p, contour) for p in loop) or any(
                    intersections(a, b, c, d, max(x, y) * 1e-10) for a, b in edges(loop) for c, d in edges(contour)
                )):
                    raise ValueError(f"{solid.name} deve ficar dentro do contorno desenhado.")
        if self.mesh.method != "gmsh" and any(s.kind == "polygon" or s.edge_roles for s in self.solids):
            raise ValueError("Polígonos editáveis e fronteiras internas personalizadas requerem Gmsh 2D.")
        if self.flow.adaptive and not self.geometry.planar:
            raise ValueError("A malha adaptativa deste fluxo requer uma geometria 2D.")
        if self.flow.adaptive and self.mesh.method not in ADAPTIVE_METHODS:
            raise ValueError("A adaptação requer Gmsh 2D, seção snappyHexMesh 2D ou malha cartesiana.")

    @classmethod
    def load(cls, path: Path):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["schema"] != 1:
                raise ValueError("Versão de projeto incompatível.")
            return cls(data["name"], Box(**data["geometry"]), Resolution(**data["mesh"]), Flow(**data.get("flow", {})),
                       tuple(Solid(**item) for item in data.get("solids", [])),
                       BoundaryRoles(**data.get("boundaries", {})),
                       Profile(**data["profile"]) if data.get("profile") else None,
                       tuple(Part(Solid(**item["shape"]), item["role"]) for item in data.get("parts", ())),
                       tuple(data.get("volume_roles", ())), data.get("external"), tuple(data.get("patch_pairs", ())),
                       DemSettings(**data["dem"]) if data.get("dem") is not None else None)
        except (KeyError, TypeError, UnicodeError, json.JSONDecodeError) as error:
            raise ValueError(f"Arquivo de projeto inválido: {path.name}") from error

    def save(self, path: Path):
        data = asdict(self)
        if self.dem is None:
            del data["dem"]
        write_json(path, {"schema": 1, **data})

    def same_mesh(self, other) -> bool:
        types = tuple(PATCH_TYPES[role] for role in self.boundaries.active(self.geometry.planar))
        old_types = tuple(PATCH_TYPES[role] for role in other.boundaries.active(other.geometry.planar))
        return (self.geometry == other.geometry and self.mesh == other.mesh and self.solids == other.solids
                and self.patch_pairs == other.patch_pairs and types == old_types and self.profile == other.profile and self.external == other.external
                and (self.mesh.method not in ("gmsh3d", "snappy") or
                     (self.parts, self.volume_roles) == (other.parts, other.volume_roles)))

    def boundary_specs(self):
        if self.profile:
            specs = self.profile.boundary_specs()
        else:
            specs = [(name, role, tuple((1 if i % 2 == 0 else -1) if axis == i // 2 else 0 for axis in range(3)))
                     for i, (name, role) in enumerate(zip(FACE_NAMES, self.boundaries.active(self.geometry.planar)))]
        if self.mesh.method == "gmsh":
            for i, solid in enumerate(self.solids, 1):
                groups = solid.groups(i)
                normals = ([tuple(-v for v in inward(a, b)) for a, b in edges(section(solid))]
                           if len(groups) > 1 else [None])
                specs.extend(zip(groups, solid.edge_roles or ("wall",) * len(groups), normals))
        return specs

    def periodic_translations(self):
        if self.patch_pairs:
            return list(self.patch_pairs)
        if self.external:
            return []
        if self.profile:
            return list(self.profile.translations())
        return [(FACE_NAMES[i], FACE_NAMES[i + 1], shift)
                for i, shift in ((0, (self.geometry.length, 0)), (2, (0, self.geometry.height)))
                if self.boundaries.faces[i] == "cyclic"]


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as file:
        pending = Path(file.name)
        try:
            json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write("\n")
            file.close()
            os.replace(pending, path)
        finally:
            pending.unlink(missing_ok=True)
