"""Validate translational periodic patches and order conformal faces for OpenFOAM."""
import math
import re
from collections import Counter, defaultdict
from itertools import product


def vector(face, points):
    polygon = [points[i] for i in face]
    return tuple(math.fsum((p[(k+1)%3]-q[(k+1)%3])*(p[(k+2)%3]+q[(k+2)%3])
                          for p,q in zip(polygon,polygon[1:]+polygon[:1]))/2 for k in range(3))


def translated_pair(mesh, first, second):
    if first == second or first not in mesh.patches or second not in mesh.patches:
        raise ValueError("Escolha duas fronteiras diferentes da malha.")
    tolerance = max(1e-12, math.dist(mesh.low,mesh.high)*1e-6)
    def describe(name):
        faces = [mesh.faces[i] for i in mesh.patches[name]]
        areas = [vector(face,mesh.points) for face in faces]
        total = math.fsum(math.hypot(*v) for v in areas)
        normal = tuple(math.fsum(v[k] for v in areas) for k in range(3))
        if total <= 0 or math.hypot(*normal) < total*(1-1e-7):
            raise ValueError("A periodicidade por translação requer fronteiras planas.")
        nodes = {i for face in faces for i in face}
        centre = tuple(math.fsum(mesh.points[i][k] for i in nodes)/len(nodes) for k in range(3))
        # Bounding-box centres are independent of the surface triangulation.
        centre = tuple((min(mesh.points[i][k] for i in nodes)+max(mesh.points[i][k] for i in nodes))/2 for k in range(3))
        edges = Counter(tuple(sorted((a,b))) for face in faces for a,b in zip(face,face[1:]+face[:1]))
        border = [(mesh.points[a],mesh.points[b]) for (a,b),count in edges.items() if count == 1]
        return total,normal,centre,border
    area_a,normal_a,centre_a,border_a = describe(first)
    area_b,normal_b,centre_b,border_b = describe(second)
    if abs(area_a-area_b) > max(area_a,area_b)*1e-5 or sum(a*b for a,b in zip(normal_a,normal_b)) > -area_a*area_b*(1-1e-5):
        raise ValueError("As fronteiras precisam ter a mesma área e normais opostas.")
    shift = tuple(b-a for a,b in zip(centre_a,centre_b))
    if math.hypot(*shift) <= tolerance:
        raise ValueError("Escolha faces separadas por uma translação não nula.")
    def point_segment(p,a,b):
        delta = tuple(y-x for x,y in zip(a,b))
        length = sum(v*v for v in delta)
        t = max(0,min(1,sum((v-x)*d for v,x,d in zip(p,a,delta))/length)) if length else 0
        return math.dist(p,tuple(x+t*d for x,d in zip(a,delta)))
    for source,target,offset in ((border_a,border_b,shift),(border_b,border_a,tuple(-v for v in shift))):
        if not source or not target:
            raise ValueError("Não foi possível identificar o contorno das fronteiras periódicas.")
        for edge in source:
            for point in (*edge,tuple((a+b)/2 for a,b in zip(*edge))):
                p = tuple(v+d for v,d in zip(point,offset))
                if min(point_segment(p,a,b) for a,b in target) > tolerance:
                    raise ValueError("Os contornos das fronteiras não coincidem por translação.")
    return shift


def order_faces(groups, points, pairs):
    """Pair actual vertices, not just patch areas or triangle counts."""
    if not pairs:
        return
    span = math.dist(tuple(map(min,zip(*points))),tuple(map(max,zip(*points))))
    tolerance = max(1e-12,span*1e-7)
    def centre(face):
        return tuple(sum(points[i][k] for i in face)/len(face) for k in range(3))
    def key(point):
        return tuple(round(v/tolerance) for v in point)
    for a,b,shift in pairs:
        if a not in groups or b not in groups or len(groups[a]) != len(groups[b]):
            raise ValueError(f"O par {a} / {b} não tem a mesma subdivisão. Regenere com restrições periódicas no Gmsh.")
        buckets=defaultdict(list)
        for index,(_,face) in enumerate(groups[b]):
            buckets[key(centre(face))].append(index)
        unused=set(range(len(groups[b])))
        ordered=[]
        for _,face in groups[a]:
            target=[tuple(v+d for v,d in zip(points[i],shift)) for i in face]
            cell=key(tuple(v+d for v,d in zip(centre(face),shift)))
            found=None
            for delta in product((-1,0,1),repeat=3):
                for index in buckets.get(tuple(v+d for v,d in zip(cell,delta)),()):
                    if index not in unused:
                        continue
                    owner,other=groups[b][index]
                    if len(other)==len(face) and all(any(math.dist(p,points[j])<=tolerance for j in other) for p in target):
                        # Anchor zero must correspond; retain the opposite outward normal.
                        start=min(range(len(other)),key=lambda j:math.dist(target[0],points[other[j]]))
                        found=index, (owner,other[start:]+other[:start])
                        break
                if found is not None:
                    break
            if found is None:
                raise ValueError(f"Malha não conforme no par {a} / {b}. Use superfícies periódicas no Gmsh e importe novamente.")
            index,row=found; unused.remove(index); ordered.append(row)
        groups[b]=ordered


def coupling_entry(name, pairs):
    for a,b,_ in pairs:
        if name == a or name == b:
            return f" neighbourPatch {b if name == a else a}; matchTolerance 1e-5;"
    return ""


def validate_pairs(pairs):
    normalized=[]; used=set()
    for row in pairs:
        if not isinstance(row,(list,tuple)) or len(row)!=3:
            raise ValueError("Par periódico inválido.")
        a,b,shift=row
        if (not all(isinstance(n,str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*",n) for n in (a,b))
                or a==b or a in used or b in used or not isinstance(shift,(list,tuple)) or len(shift)!=3
                or any(type(v) not in (int,float) or not math.isfinite(v) for v in shift) or not math.hypot(*shift)):
            raise ValueError("Cada fronteira deve ter uma única parceira e uma translação finita não nula.")
        used.update((a,b)); normalized.append((a,b,tuple(shift)))
    return tuple(normalized)
