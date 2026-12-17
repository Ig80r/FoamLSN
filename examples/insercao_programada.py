"""Importe em Física → Inserção de partículas → Importar Python.

Coordenadas em metros, velocidade em m/s. Use step (inteiro) OU time_s.
O código roda uma vez e a agenda resultante fica salva dentro do projeto.
"""


def insertion(project):
    box = project.geometry
    # Dez partículas por segundo. Edite livremente o tempo e a posição.
    for index in range(10):
        yield {"time_s": index / 10,
               "position": (box.length * .2, box.height * .75, box.depth / 2),
               "velocity": (.1, 0., 0.)}
