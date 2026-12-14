"""Read the observed checkMesh report without inventing quality metrics."""

import re
from dataclasses import dataclass


NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?"
METRICS = {
    "Razão de aspecto máxima": r"Max(?:imum)?\.? (?:cell )?aspect ratio\s*[:=]",
    "Não ortogonalidade máxima (°)": r"Mesh non-orthogonality\s+Max\s*:",
    "Não ortogonalidade média (°)": r"non-orthogonality\s+Max\s*:\s*" + NUMBER + r"\s+average\s*:",
    "Skewness máxima": r"Max(?:imum)?\s+skewness\s*[:=]",
    "Volume mínimo (m³)": r"Min(?:imum)? (?:cell |negative )?volume\s*[:=]",
    "Volume máximo (m³)": r"Max(?:imum)? (?:cell )?volume\s*[:=]",
    "Determinante mínimo": r"Cell determinant(?:\s*\([^)]*\))?\s*:\s*minimum\s*:",
    "Peso de face mínimo": r"Face interpolation weight\s*:\s*minimum\s*:",
    "Razão de volume mínima": r"Face volume ratio\s*:\s*minimum\s*:",
}
COUNTS = {"points": "Vértices", "faces": "Faces", "cells": "Células"}
PROBLEM_COUNTS = {
    "Células reportadas com volume não positivo": r"Number of negative volume cells\s*:",
    "Erros de não ortogonalidade": r"Number of non-orthogonality errors\s*:",
}
CELL_TYPES = (
    "hexahedra", "prisms", "wedges", "pyramids", "tet wedges", "tetrahedra", "polyhedra"
)
CELL_NAMES = (
    "Hexaedros", "Prismas", "Cunhas", "Pirâmides", "Cunhas tetraédricas", "Tetraedros", "Poliedros"
)


@dataclass(frozen=True)
class Quality:
    status: str
    metrics: dict[str, int | float]
    cell_types: dict[str, int]
    messages: tuple[str, ...]
    failed_checks: int | None


def parse_check_mesh(log: str, exit_code: int) -> Quality:
    metrics = {}
    for name, label in COUNTS.items():
        match = re.search(rf"^\s*{name}:\s*(\d+)\s*$", log, re.M)
        if match:
            metrics[label] = int(match[1])
    for label, pattern in PROBLEM_COUNTS.items():
        match = re.search(pattern + r"\s*(\d+)", log, re.I)
        if match:
            metrics[label] = int(match[1])
    for label, pattern in METRICS.items():
        match = re.search(pattern + rf"\s*({NUMBER})", log, re.I)
        if match:
            metrics[label] = float(match[1])
    types = {}
    for name, label in zip(CELL_TYPES, CELL_NAMES):
        match = re.search(rf"^\s*{name}:\s*(\d+)\s*$", log, re.M | re.I)
        if match:
            types[label] = int(match[1])

    messages = tuple(
        line.strip() for line in log.splitlines()
        if line.lstrip().startswith(("***", "*There", "--> FOAM"))
        and not re.match(r"^\s*--> FOAM Warning\s*:\s*allowSystemOperations\b", line)
    )
    terminal = re.search(r"^\s*(?:Failed\s+(\d+)\s+mesh checks?\.?|Mesh OK\.)\s*$", log, re.M | re.I)
    failed = int(terminal[1] or 0) if terminal else None
    if failed:
        status = "Reprovada"
    elif exit_code or re.search(r"FOAM FATAL", log, re.I) or terminal is None:
        status = "Indeterminada"
    elif messages or re.search(r"\b(?:severely non-orthogonal|highly skew)\b", log, re.I):
        status = "Aprovada com advertências"
    else:
        status = "Aprovada"
    return Quality(status, metrics, types, messages, failed)
