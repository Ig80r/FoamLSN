"""Meio poroso 2D com círculos aleatórios e periodicidade em Y."""

from dataclasses import replace
from math import hypot, isfinite, pi
from random import Random

from foamstudio.geometry import BoundaryRoles, Solid
from foamstudio.project import Box


DIAMETRO = 1.0e-3           # m
COMPRIMENTO = 16.0e-3       # m, eixo X
ALTURA = 8.0e-3             # m, eixo Y
ESPESSURA_2D = 0.1e-3       # m, uma camada extrudada no eixo Z
POROSIDADE_ALVO = 0.70      # fração de área fluida
SEMENTE = 42
MAX_TENTATIVAS = 100_000


def distancia_periodica_y(p, q, altura):
    """Menor distância entre centros entre as imagens periódicas em Y."""
    dx = p[0] - q[0]
    dy = abs(p[1] - q[1])
    return hypot(dx, min(dy, altura - dy))


def distribuir_centros(comprimento, altura, diametro, quantidade, semente, max_tentativas):
    """Amostra candidatos uniformes e aceita apenas os que respeitam a folga."""
    folga = diametro / 10
    raio = diametro / 2
    separacao = diametro + folga
    margem_x = raio + diametro / 4
    margem_y = raio + folga
    if comprimento <= 2 * margem_x or altura <= 2 * margem_y:
        raise ValueError("O domínio é pequeno para o diâmetro e o afastamento das bordas.")

    sorteio = Random(semente)
    centros = []
    for _ in range(max_tentativas):
        candidato = (sorteio.uniform(margem_x, comprimento - margem_x),
                     sorteio.uniform(margem_y, altura - margem_y))
        if all(distancia_periodica_y(candidato, p, altura) >= separacao for p in centros):
            centros.append(candidato)
            if len(centros) == quantidade:
                return centros
    raise ValueError(
        f"Foram posicionados {len(centros)} de {quantidade} grãos após {max_tentativas} tentativas. "
        "Aumente a porosidade-alvo ou ajuste o tamanho do domínio e o diâmetro."
    )


def build(project):
    """Retorna um projeto novo e mantém os dados físicos do projeto aberto."""
    dimensoes = (COMPRIMENTO, ALTURA, ESPESSURA_2D, DIAMETRO)
    if not all(isfinite(valor) and valor > 0 for valor in dimensoes):
        raise ValueError("As dimensões devem ser positivas e finitas.")
    if not 0 < POROSIDADE_ALVO < 1:
        raise ValueError("A porosidade-alvo deve estar entre zero e um.")
    raio = DIAMETRO / 2
    area_grao = pi * raio**2
    area_total = COMPRIMENTO * ALTURA
    quantidade = round((1 - POROSIDADE_ALVO) * area_total / area_grao)
    if quantidade < 1:
        raise ValueError("A combinação de diâmetro e porosidade-alvo resulta em menos de um grão.")

    geometry = Box(length=COMPRIMENTO, height=ALTURA, depth=ESPESSURA_2D, planar=True)
    centros = distribuir_centros(COMPRIMENTO, ALTURA, DIAMETRO, quantidade, SEMENTE, MAX_TENTATIVAS)
    solids = tuple(
        Solid(kind="circle", name=f"Grão {i:03d}", x=x, y=y, z=ESPESSURA_2D / 2,
              a=raio, c=ESPESSURA_2D)
        for i, (x, y) in enumerate(centros, start=1)
    )
    boundaries = BoundaryRoles().update(2, "cyclic")
    mesh = replace(project.mesh, method="gmsh", nz=1, gmsh_algorithm="delaunay", gmsh_quads=False,
                   gmsh_size=DIAMETRO / 4, gmsh_wall_size=DIAMETRO / 30, refine_band=DIAMETRO / 2)
    porosidade = 1 - len(centros) * area_grao / area_total
    print(f"{len(centros)} grãos | porosidade realizada = {porosidade:.4%} | semente = {SEMENTE}")
    print(f"Folga exigida = {DIAMETRO / 10:.5g} m | Y- e Y+ periódicos")
    if len(centros) > 1:
        distancia = min(
            distancia_periodica_y(p, q, ALTURA)
            for i, p in enumerate(centros)
            for q in centros[:i]
        )
        print(f"Menor folga realizada = {distancia - DIAMETRO:.5g} m")
    return replace(project, geometry=geometry, mesh=mesh, solids=solids, boundaries=boundaries,
                   profile=None, parts=(), volume_roles=(), external=None,
                   flow=replace(project.flow, adaptive=False))
