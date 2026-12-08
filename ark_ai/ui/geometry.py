"""Geometría de la figura del asistente (icosaedro). Matemática pura: no depende de Qt."""
from __future__ import annotations

import math

PHI = (1 + math.sqrt(5)) / 2


def _build() -> tuple[list[tuple[float, float, float]], list[tuple[int, int]]]:
    raw = []
    for a in (-1, 1):
        for b in (-PHI, PHI):
            raw += [(0, a, b), (a, b, 0), (b, 0, a)]
    norm = math.sqrt(1 + PHI * PHI)
    verts = [(x / norm, y / norm, z / norm) for x, y, z in raw]
    dmin = min(math.dist(verts[i], verts[j]) for i in range(12) for j in range(i + 1, 12))
    edges = [(i, j) for i in range(12) for j in range(i + 1, 12)
             if abs(math.dist(verts[i], verts[j]) - dmin) < 1e-6]
    return verts, edges


VERTICES, EDGES = _build()  # 12 vértices, 30 aristas


def project(angle: float, scale: float, size: float) -> list[tuple[float, float, float]]:
    """Gira la figura y la proyecta con perspectiva suave. Devuelve (x, y, profundidad)."""
    ay, ax = angle, angle * 0.6
    cy, sy, cx, sx = math.cos(ay), math.sin(ay), math.cos(ax), math.sin(ax)
    c = size / 2
    out = []
    for x, y, z in VERTICES:
        x, z = x * cy + z * sy, -x * sy + z * cy
        y, z = y * cx - z * sx, y * sx + z * cx
        f = 4.0 / (4.0 - z)
        out.append((c + x * scale * f, c + y * scale * f, z))
    return out
