"""Meio poroso 2D tipo queijo suíço (grãos circulares fixos).

FoamLSN: Scripts > Executar script de geometria > selecione este arquivo.
Depois salve o projeto e gere/verifique a malha Gmsh na aba Malha.
Dimensões em METROS; a porosidade refere-se somente ao bloco poroso.

X: entrada livre -> bloco poroso -> saída livre.
Y: periódico; um grão que cruza Y=0 continua em Y=ALTURA.
Todos os grãos são círculos nativos editáveis, armazenados uma única vez.
O FoamLSN atualizado cria e recorta suas imagens periódicas automaticamente.
Este script cria geometria e contornos; não executa o solver nem altera
diâmetro, inserção ou materiais das partículas DEM do projeto aberto.
"""

from dataclasses import replace
from math import hypot, isfinite, pi
from random import Random

from foamstudio.geometry import BoundaryRoles, Solid
from foamstudio.project import Box


# ---------------- PARÂMETROS PARA EDITAR ----------------
ENTRADA_LIVRE = 4.0e-3
COMPRIMENTO_POROSO = 16.0e-3
SAIDA_LIVRE = 8.0e-3
ALTURA = 8.0e-3
ESPESSURA_2D = 0.1e-3
DIAMETRO_GRAO = 1.0e-3
POROSIDADE_ALVO = 0.70
FOLGA_ENTRE_GRAOS = 0.10 * DIAMETRO_GRAO
SEMENTE = 42
GRAOS_NA_COSTURA = 2        # centros em Y=0: aparecem nas duas bordas
MAX_TENTATIVAS = 200_000

TAMANHO_MALHA = DIAMETRO_GRAO / 4
TAMANHO_NOS_GRAOS = DIAMETRO_GRAO / 12
FAIXA_REFINO = DIAMETRO_GRAO / 2
# -------------------------------------------------------


def distancia_periodica(a, b):
    dy = abs(a[1] - b[1])
    return hypot(a[0] - b[0], min(dy, ALTURA - dy))


def gerar_centros():
    dimensoes = (ENTRADA_LIVRE, COMPRIMENTO_POROSO, SAIDA_LIVRE, ALTURA,
                 ESPESSURA_2D, DIAMETRO_GRAO, TAMANHO_MALHA, TAMANHO_NOS_GRAOS, FAIXA_REFINO)
    if not all(isfinite(v) and v > 0 for v in dimensoes):
        raise ValueError("As dimensões e tamanhos de malha devem ser positivos e finitos.")
    if not isfinite(POROSIDADE_ALVO) or not 0 < POROSIDADE_ALVO < 1:
        raise ValueError("POROSIDADE_ALVO deve estar entre 0 e 1.")
    if not isfinite(FOLGA_ENTRE_GRAOS) or FOLGA_ENTRE_GRAOS <= 0:
        raise ValueError("Use folga positiva entre grãos, inclusive nas imagens periódicas.")
    if type(GRAOS_NA_COSTURA) is not int or GRAOS_NA_COSTURA < 0:
        raise ValueError("GRAOS_NA_COSTURA deve ser um inteiro não negativo.")
    if type(MAX_TENTATIVAS) is not int or MAX_TENTATIVAS < 1:
        raise ValueError("MAX_TENTATIVAS deve ser um inteiro positivo.")
    raio = DIAMETRO_GRAO / 2
    n = round((1 - POROSIDADE_ALVO) * COMPRIMENTO_POROSO * ALTURA / (pi * raio**2))
    if n < max(1, GRAOS_NA_COSTURA):
        raise ValueError("A porosidade solicitada não comporta a quantidade de grãos na costura.")
    if ALTURA <= DIAMETRO_GRAO + FOLGA_ENTRE_GRAOS:
        raise ValueError("A altura deve acomodar o grão e sua imagem periódica sem contato.")
    xmin = ENTRADA_LIVRE + raio
    xmax = ENTRADA_LIVRE + COMPRIMENTO_POROSO - raio
    if xmax <= xmin:
        raise ValueError("O bloco poroso precisa ser mais comprido que um grão.")
    centros = [(xmin + (xmax - xmin) * (i + 1) / (GRAOS_NA_COSTURA + 1), 0.0)
               for i in range(GRAOS_NA_COSTURA)]
    separacao = DIAMETRO_GRAO + FOLGA_ENTRE_GRAOS
    if any(distancia_periodica(a, b) < separacao for i, a in enumerate(centros) for b in centros[:i]):
        raise ValueError("Os grãos forçados na costura estão muito próximos; diminua sua quantidade.")
    sorteio = Random(SEMENTE)
    for _ in range(MAX_TENTATIVAS):
        if len(centros) == n:
            return tuple(centros)
        p = (sorteio.uniform(xmin, xmax), sorteio.uniform(0, ALTURA))
        # Evitar recortes quase tangentes à borda que criam curvas minúsculas.
        if abs(min(p[1], ALTURA - p[1]) - raio) < min(FOLGA_ENTRE_GRAOS / 2, raio / 4):
            continue
        if all(distancia_periodica(p, q) >= separacao for q in centros):
            centros.append(p)
    raise ValueError(f"Posicionados {len(centros)} de {n} grãos. Aumente a porosidade ou reduza a folga.")


def build(project):
    try:
        from foamstudio.periodic_geometry import crosses_periodic
    except ImportError as error:
        raise RuntimeError("Este script requer a atualização com obstáculos periódicos nativos. "
                           "Instale o FoamLSN 0.22.5 ou posterior e reabra o aplicativo.") from error
    centros = gerar_centros()
    raio = DIAMETRO_GRAO / 2
    comprimento = ENTRADA_LIVRE + COMPRIMENTO_POROSO + SAIDA_LIVRE
    graos = tuple(Solid("circle", f"Grão {i:03d}", x, y, ESPESSURA_2D / 2,
                        raio, raio, ESPESSURA_2D)
                  for i, (x, y) in enumerate(centros, 1))
    mesh = replace(project.mesh, method="gmsh", nz=1, gmsh_algorithm="delaunay", gmsh_quads=False,
                   gmsh_size=TAMANHO_MALHA, gmsh_wall_size=TAMANHO_NOS_GRAOS,
                   refine_band=FAIXA_REFINO, refine_obstacles=True, refine_outer_walls=False)
    flow = replace(project.flow, adaptive=False)
    if getattr(getattr(flow, "model", None), "three_dimensional", False):
        flow = replace(flow, regime="transient")
    changes = dict(name="Cheesecake 2D periódico", geometry=Box(comprimento, ALTURA, ESPESSURA_2D, True),
                   solids=graos, profile=None, mesh=mesh, flow=flow,
                   boundaries=BoundaryRoles(("inlet", "outlet", "cyclic", "cyclic", "wall", "wall")),
                   parts=(), volume_roles=(), external=None, patch_pairs=())
    if hasattr(project, "refinement_regions"):
        changes["refinement_regions"] = ()
    if hasattr(project, "gravity_settings") and project.gravity_settings.axis.endswith("Z"):
        changes["gravity"] = replace(project.gravity_settings, axis="-Y")
    resultado = replace(project, **changes)
    porosidade = 1 - len(centros) * pi * raio**2 / (COMPRIMENTO_POROSO * ALTURA)
    cortados = sum(y < raio or y > ALTURA - raio for x, y in centros)
    if cortados and not crosses_periodic(resultado):
        raise RuntimeError("O aplicativo não reconheceu os obstáculos que atravessam Y−/Y+.")
    print(f"{len(graos)} círculos nativos editáveis; {cortados} atravessam Y−/Y+ e retornam automaticamente.")
    print(f"Porosidade do bloco: {porosidade:.4%}; alvo: {POROSIDADE_ALVO:.2%}; semente: {SEMENTE}.")
    print(f"X: entrada livre {ENTRADA_LIVRE*1000:g} mm | bloco {COMPRIMENTO_POROSO*1000:g} mm | saída livre {SAIDA_LIVRE*1000:g} mm.")
    print("Y−/Y+ periódicos; X− entrada; X+ saída. Cada grão é um único objeto; as imagens são automáticas.")
    print("Salve o projeto e gere/verifique a malha. Revise os parâmetros físicos e as partículas DEM antes de simular.")
    return resultado
