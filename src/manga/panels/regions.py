"""Divisione della vignetta tra i personaggi e adattamento degli scheletri alla loro zona."""

from manga.poses import CANVAS, RADIUS, Point


def bands(width: int, n: int) -> list[tuple[int, int]]:
    """Divide la larghezza in n fasce contigue: (x, larghezza) di ciascuna, da sinistra."""
    # Multipli di 8: un blocco del modello non resta a cavallo di due fasce.
    edges = [round(width * i / n / 8) * 8 for i in range(n + 1)]
    return [(a, b - a) for a, b in zip(edges, edges[1:])]


def place_pose(points: list[Point], band: tuple[int, int], height: int, position: str) -> list[Point]:
    """Porta uno scheletro della libreria dentro una fascia alta height, dal lato indicato, senza deformarlo."""
    x, width = band
    xs = [p[0] for p in points if p]
    left, right = min(xs), max(xs)
    # La tela occupa tutta l'altezza, così un busto resta un busto; si rimpicciolisce solo se
    # la persona, senza i margini vuoti ai lati, è più larga della fascia. Il tratto non si scala.
    scale = min(height / CANVAS[1], (width - 2 * RADIUS) / max(right - left, 1))
    space = width - CANVAS[0] * scale
    if space < 0:
        # I margini vuoti escono dalla fascia: al centro va la persona.
        dx = x + width / 2 - (left + right) / 2 * scale
    else:
        dx = x + {"left": 0, "center": space / 2, "right": space}[position]
    dy = (height - CANVAS[1] * scale) / 2
    return [p and (round(p[0] * scale + dx), round(p[1] * scale + dy)) for p in points]
