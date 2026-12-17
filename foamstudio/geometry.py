"""Primitives and boundary roles of the Cartesian case."""

import math
from dataclasses import dataclass
from functools import cached_property

from .paths import flatten
from .planar import checked_loop, delta, edges

FACE_NAMES = ("inlet", "outlet", "lower", "upper", "front", "back")
FACE_LABELS = ("X−", "X+", "Y−", "Y+", "Z−", "Z+")
ROLE_LABELS = {
    "inlet": "Entrada", "outlet": "Saída", "wall": "Parede",
    "slip": "Deslizamento", "cyclic": "Periódica",
}
PATCH_TYPES = {"inlet": "patch", "outlet": "patch", "wall": "wall", "slip": "wall", "cyclic": "cyclic"}
PRIMITIVES = {
    "rectangle": "Retângulo", "circle": "Círculo", "ellipse": "Elipse", "triangle": "Triângulo", "polygon": "Polígono",
    "box": "Caixa", "cylinder": "Cilindro", "sphere": "Esfera", "cone": "Cone",
    "prism": "Prisma triangular", "ellipsoid": "Elipsoide",
}
PLANAR_KINDS = ("rectangle", "circle", "ellipse", "triangle", "polygon")
PART_ROLES = {"fluid": "Fluido", "obstacle": "Obstáculo", "guide": "Construção"}
VOLUME_KINDS = ("box", "cylinder", "sphere", "cone", "prism", "ellipsoid")
LINEAR_KINDS = ("rectangle", "box", "triangle", "prism")


def foam_vector(values):
    return "(" + " ".join(f"{value:.15g}" for value in values) + ")"


@dataclass(frozen=True)
class BoundaryRoles:
    faces: tuple = ("inlet", "outlet", "wall", "wall", "wall", "wall")

    def __post_init__(self):
        object.__setattr__(self, "faces", tuple(self.faces))
        if len(self.faces) != 6 or any(role not in ROLE_LABELS for role in self.faces):
            raise ValueError("Tipos de fronteira inválidos.")
        for index in range(0, 6, 2):
            if (self.faces[index] == "cyclic") != (self.faces[index + 1] == "cyclic"):
                raise ValueError("Uma fronteira periódica exige duas faces opostas.")

    def active(self, planar):
        return self.faces[:4] if planar else self.faces

    def update(self, index, role):
        faces = list(self.faces)
        if role == "cyclic":
            faces[index ^ 1] = role
        elif faces[index ^ 1] == "cyclic":
            faces[index ^ 1] = "wall"
        faces[index] = role
        return BoundaryRoles(faces)


@dataclass(frozen=True)
class Profile:
    points: tuple
    roles: tuple = ()
    pairs: tuple = ()
    handles: tuple = ()

    def __post_init__(self):
        points = tuple(map(tuple, self.points))
        if len(points) < 3 or len(set(points)) != len(points):
            raise ValueError("Use pelo menos três nós distintos para fechar o domínio.")
        handles = tuple(tuple(map(tuple, item)) if item is not None else None for item in self.handles)
        if handles and (len(handles) != len(points) or any(
            item is not None and (len(item) != 2 or any(len(p) != 2 or
                not all(type(v) in (int, float) and math.isfinite(v) for v in p) for p in item))
            for item in handles
        )):
            raise ValueError("Alças Bézier inválidas no contorno.")
        handles = handles if any(handles) else ()
        if handles and any(len(p) != 2 or not all(type(v) in (int, float) and math.isfinite(v) for v in p) for p in points):
            raise ValueError("Coordenadas XY inválidas no contorno.")
        polygon, _ = flatten(points, handles) if handles else (points, ())
        reversed_path = checked_loop(polygon) != polygon
        if self.roles and reversed_path:
            raise ValueError("Um contorno com fronteiras atribuídas deve estar no sentido anti-horário.")
        contour = points[::-1] if reversed_path else points
        if reversed_path and handles:
            order = (*handles[-2::-1], handles[-1])
            handles = tuple(pair[::-1] if pair else None for pair in order)
        object.__setattr__(self, "points", contour)
        object.__setattr__(self, "handles", handles)
        roles = tuple(self.roles) if self.roles else ("wall",) * len(contour)
        pairs = tuple(map(tuple, self.pairs))
        if len(roles) != len(contour) or any(role not in ROLE_LABELS for role in roles):
            raise ValueError("Fronteiras inválidas no contorno desenhado.")
        indices = [i for pair in pairs for i in pair]
        if (any(len(pair) != 2 for pair in pairs) or len(set(indices)) != len(indices)
            or set(indices) != {i for i, role in enumerate(roles) if role == "cyclic"}):
            raise ValueError("Cada face periódica deve pertencer a um único par.")
        object.__setattr__(self, "roles", roles)
        object.__setattr__(self, "pairs", pairs)
        tuple(self.translations())

    def translations(self):
        segments = tuple(edges(self.points))
        for a, b in self.pairs:
            if self.handles and (self.handles[a] or self.handles[b]):
                raise ValueError("A periodicidade deste editor requer duas faces retas.")
            p, q = segments[a]
            r, s = segments[b]
            shift = delta(s, p)
            if math.dist(shift, delta(r, q)) > 1e-8 * max(math.dist(p, q), math.dist(r, s)):
                raise ValueError("O par periódico deve ter lados paralelos de mesmo comprimento e normais opostas.")
            yield f"face_{a + 1}", f"face_{b + 1}", shift

    def boundary_specs(self):
        return [(f"face_{i + 1}", role, inward(a, b))
                for i, (role, (a, b)) in enumerate(zip(self.roles, edges(self.points)))]

    @cached_property
    def samples(self):
        return flatten(self.points, self.handles) if self.handles else (self.points, tuple(range(len(self.points))))


def inward(a, b):
    x, y = delta(b, a)
    length = math.hypot(x, y)
    return -y / length, x / length, 0


@dataclass(frozen=True)
class Solid:
    kind: str
    name: str
    x: float
    y: float
    z: float
    a: float
    b: float = 1.0
    c: float = 1.0
    vertices: tuple = ()
    edge_roles: tuple = ()
    angle: float = 0.0

    def __post_init__(self):
        if self.kind not in PRIMITIVES or not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Informe o nome e o tipo do sólido.")
        if any(type(n) not in (int, float) or not math.isfinite(n) for n in (self.x, self.y, self.z, self.a, self.b, self.c, self.angle)):
            raise ValueError("As coordenadas e dimensões do sólido devem ser finitas.")
        object.__setattr__(self, "angle", self.angle % 360)
        if min(self.a, self.b, self.c) <= 0:
            raise ValueError("As dimensões do sólido devem ser positivas.")
        if self.kind == "polygon":
            object.__setattr__(self, "vertices", checked_loop(self.vertices))
        else:
            object.__setattr__(self, "vertices", tuple(self.vertices))
        roles = tuple(self.edge_roles)
        counts = {"polygon": (len(self.vertices),), "rectangle": (1, 4), "triangle": (1, 3)}
        if roles and (len(roles) not in counts.get(self.kind, (1,))
                      or any(role not in ("wall", "slip", "inlet", "outlet") for role in roles)):
            raise ValueError("Contornos internos inválidos.")
        object.__setattr__(self, "edge_roles", roles)

    def groups(self, index):
        count = len(self.vertices) if self.kind == "polygon" else len(self.edge_roles)
        if count > 1:
            return tuple(f"solid_{index}_face_{i + 1}" for i in range(count))
        return (f"solid_{index}",)

    @classmethod
    def polygon(cls, name, points, depth):
        contour = checked_loop(points)
        x, y = map(min, zip(*contour))
        a, b = (max(p) - min(p) for p in zip(*contour))
        return cls("polygon", name, x + a / 2, y + b / 2, depth / 2, a, b, depth,
                   tuple(((u - x) / a - .5, (v - y) / b - .5) for u, v in contour))

    def rotate_xy(self, point):
        """Rotate a world XY point around this shape's centre (degrees, CCW)."""
        angle = math.radians(self.angle)
        cosine, sine = math.cos(angle), math.sin(angle)
        x, y = point[0] - self.x, point[1] - self.y
        return self.x + cosine * x - sine * y, self.y + sine * x + cosine * y

    def bounds(self, box):
        if self.kind in LINEAR_KINDS or self.kind == "polygon":
            half = (self.a / 2, self.b / 2, self.c / 2)
        elif self.kind == "sphere":
            half = (self.a, self.a, self.a)
        elif self.kind == "ellipsoid":
            half = (self.a, self.b, self.c)
        elif self.kind == "ellipse":
            half = (self.a, self.b, self.c / 2)
        else:
            half = (self.a, self.a, self.c / 2)
        if self.angle or self.kind == "polygon":
            if self.kind in LINEAR_KINDS or self.kind == "polygon":
                from .surfaces import section
                points = section(self)
                xs, ys = zip(*points)
                low = min(xs), min(ys), self.z - half[2]
                high = max(xs), max(ys), self.z + half[2]
                return ((*low[:2], 0), (*high[:2], box.depth)) if box.planar else (low, high)
            if self.kind in ("ellipse", "ellipsoid"):
                angle = math.radians(self.angle)
                cosine, sine = math.cos(angle), math.sin(angle)
                half = (math.hypot(self.a*cosine, self.b*sine),
                        math.hypot(self.a*sine, self.b*cosine), half[2])
        low = tuple(v - h for v, h in zip((self.x, self.y, self.z), half))
        high = tuple(v + h for v, h in zip((self.x, self.y, self.z), half))
        if box.planar:
            return (*low[:2], 0), (*high[:2], box.depth)
        return low, high

    def check_domain(self, box, *, periodic=(False, False, False)):
        kinds = PLANAR_KINDS if box.planar else VOLUME_KINDS
        if self.kind not in kinds:
            raise ValueError(f"{self.name} não é compatível com a dimensão do domínio.")
        limits = (box.length, box.height) if box.planar else (box.length, box.height, box.depth)
        low, high = self.bounds(box)
        for lo, hi, limit, active in zip(low, high, limits, periodic):
            if active:
                if hi-lo >= limit:
                    raise ValueError(f"{self.name} deve ser menor que o período no eixo periódico.")
            elif lo <= 0 or hi >= limit:
                raise ValueError(f"{self.name} deve ficar no interior do domínio nas fronteiras não periódicas.")

    def topo_source(self, box, index):
        if ((self.angle and self.kind in ("rectangle", "box"))
                or self.kind not in ("rectangle", "box", "circle", "cylinder", "sphere")):
            return f"searchableSurfaceToCell; surfaceType triSurfaceMesh; surfaceName solid_{index}.stl;"
        low, high = self.bounds(box)
        if self.kind in ("rectangle", "box"):
            return f"boxToCell; min {foam_vector(low)}; max {foam_vector(high)};"
        if self.kind == "sphere":
            return f"sphereToCell; origin {foam_vector((self.x, self.y, self.z))}; radius {self.a:.15g};"
        return (
            f"cylinderToCell; point1 {foam_vector((self.x, self.y, low[2]))}; "
            f"point2 {foam_vector((self.x, self.y, high[2]))}; radius {self.a:.15g};"
        )


@dataclass(frozen=True)
class Part:
    shape: Solid
    role: str = "fluid"

    def __post_init__(self):
        if self.role not in PART_ROLES:
            raise ValueError("Função inválida para a montagem de formas.")
