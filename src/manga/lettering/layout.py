"""Posizione dei balloon in una cella: lontano dai volti e dai bordi, in ordine di lettura."""

from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np
from PIL import Image, ImageDraw

from manga.lettering.detect import Box
from manga.schema.page import Anchor

# Pesi dei difetti di una posizione. Coprire un volto è peggio che uscire dall'ordine di lettura, ed
# entrambi contano più di ogni preferenza: si accettano solo se non c'è altro posto.
_COVERED, _MISORDERED = 100.0, 10.0
# Stare a meno di gap da un volto non è un difetto, ma conta più delle preferenze.
_CLOSE = 5.0
# Preferenze, in frazioni della cella: in alto, poi dal lato da cui si legge e vicino a chi parla.
_TOP, _SIDE, _NEAR = 1.0, 0.3, 1.0
# Costo di ogni forma successiva alla preferita.
_RESHAPE = 0.1


@dataclass(frozen=True)
class Request:
    """Balloon da posizionare: dimensioni possibili (dalla preferita), anchor e punto verso cui sta chi parla."""

    sizes: Sequence[tuple[int, int]]
    anchor: Anchor | None = None
    target: tuple[float, float] | None = None


@dataclass(frozen=True)
class Placement:
    """Posizione trovata: riquadro, indice della dimensione usata e difetto da segnalare."""

    box: Box
    size: int
    problem: str | None = None


def inset(polygon: list[tuple[int, int]], margin: int) -> Image.Image:
    """Maschera del riquadro della cella: bianco ciò che è dentro il poligono, a più di margin dai lati."""
    left, top = min(x for x, _ in polygon), min(y for _, y in polygon)
    points = [(x - left, y - top) for x, y in polygon]
    mask = Image.new("L", (max(x for x, _ in points), max(y for _, y in points)))
    draw = ImageDraw.Draw(mask)
    draw.polygon(points, fill=255)
    # Un bordo nero di spessore doppio toglie il margine anche lungo i lati obliqui.
    draw.line([*points, *points[:2]], fill=0, width=2 * margin, joint="curve")
    return mask


class _Cell:
    """Interno della cella, a quadretti di lato step, per provare in fretta tutte le posizioni."""

    def __init__(self, polygon: list[tuple[int, int]], step: int, margin: int):
        """margin: distanza minima dai lati della cella."""
        self.step = step
        self.left, self.top = min(x for x, _ in polygon), min(y for _, y in polygon)
        mask = inset(polygon, margin)
        self.width, self.height = mask.size
        outside = np.asarray(mask.reduce(step)) < 255
        # Somme cumulate: quanti quadretti di un riquadro sono fuori si ricava da quattro valori.
        self.sums = np.pad(outside.cumsum(0).cumsum(1), ((1, 0), (1, 0)))

    def positions(self, width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
        """Angolo in alto a sinistra (x, y nella pagina) di tutte le posizioni interne alla cella."""
        w, h = -(-width // self.step), -(-height // self.step)
        s = self.sums
        if h >= s.shape[0] or w >= s.shape[1]:
            return np.empty(0), np.empty(0)
        count = s[h:, w:] - s[:-h, w:] - s[h:, :-w] + s[:-h, :-w]
        rows, columns = np.nonzero(count == 0)
        return self.left + columns * self.step, self.top + rows * self.step


def _overlap(x: np.ndarray, y: np.ndarray, width: int, height: int, box: Box, gap: int) -> np.ndarray:
    """Area di box, allargato di gap, coperta dal balloon in ciascuna posizione."""
    across = np.minimum(x + width, box[2] + gap) - np.maximum(x, box[0] - gap)
    down = np.minimum(y + height, box[3] + gap) - np.maximum(y, box[1] - gap)
    return np.maximum(across, 0) * np.maximum(down, 0)


def _follows(a: Sequence, b: Sequence, rtl: bool) -> np.ndarray:
    """b si legge dopo a: sta tutto più in basso, oppure più avanti e non più in alto."""
    beside = b[2] <= a[0] if rtl else b[0] >= a[2]
    return (b[1] >= a[3]) | (beside & (b[1] >= a[1]))


def defects(placed: list[Placement | None]) -> tuple[int, int]:
    """Balloon senza posto e balloon con un difetto: perderne uno è peggio di qualunque numero di difetti."""
    return sum(p is None for p in placed), sum(p is not None and p.problem is not None for p in placed)


def place(
    polygon: list[tuple[int, int]],
    faces: list[Box],
    requests: list[Request],
    rtl: bool,
    step: int,
    margin: int,
    gap: int,
) -> list[Placement | None]:
    """Posizione di ogni balloon, dati in ordine di lettura; None se non c'è posto.

    I balloon non si toccano mai: gap è la distanza minima tra loro e dai volti. Con anchor conta solo
    la vicinanza al punto indicato: è una scelta dell'utente, e può coprire un volto.
    """
    cell = _Cell(polygon, step, margin)
    placed = _place(cell, faces, requests, rtl, gap)
    if any(defects(placed)):
        # Si posiziona un balloon alla volta: seguire chi parla può togliere il posto ai successivi.
        # Senza quella preferenza si dispongono in righe compatte. A parità di difetti, min tiene i primi.
        compact = _place(cell, faces, [replace(r, target=None) for r in requests], rtl, gap)
        placed = min(placed, compact, key=defects)
    return placed


def _place(cell: _Cell, faces: list[Box], requests: list[Request], rtl: bool, gap: int) -> list[Placement | None]:
    """Un tentativo di place: ogni balloon va nel posto migliore tra quelli lasciati dai precedenti."""
    placed: dict[int, Placement] = {}
    # Prima quelli con anchor: gli altri si adattano. sorted conserva l'ordine di lettura.
    for i in sorted(range(len(requests)), key=lambda i: requests[i].anchor is None):
        request, best = requests[i], None
        for n, (width, height) in enumerate(request.sizes):
            x, y = cell.positions(width, height)
            free = np.ones(len(x), dtype=bool)
            for other in placed.values():
                free &= _overlap(x, y, width, height, other.box, gap) == 0
            x, y = x[free], y[free]
            if not len(x):
                continue
            covered, misordered = np.zeros(len(x)), np.zeros(len(x))
            close = np.zeros(len(x), dtype=bool)
            if request.anchor:
                across = 0 if "left" in request.anchor else 1 if "right" in request.anchor else 0.5
                down = 0 if "top" in request.anchor else 1 if "bottom" in request.anchor else 0.5
                cost = np.hypot(
                    (x - cell.left - across * (cell.width - width)) / cell.width,
                    (y - cell.top - down * (cell.height - height)) / cell.height,
                )
            else:
                for face in faces:
                    covered += _overlap(x, y, width, height, face, 0) / (width * height)
                    close |= _overlap(x, y, width, height, face, gap) > 0
                box = (x, y, x + width, y + height)
                for j, other in placed.items():
                    misordered += ~(_follows(other.box, box, rtl) if j < i else _follows(box, other.box, rtl))
                side = cell.left + cell.width - x - width if rtl else x - cell.left
                cost = _TOP * (y - cell.top) / cell.height + _SIDE * side / cell.width
                if request.target:
                    away = np.hypot(x + width / 2 - request.target[0], y + height / 2 - request.target[1])
                    cost = cost + _NEAR * away / np.hypot(cell.width, cell.height)
                cost = cost + _COVERED * ((covered > 0) + covered) + _MISORDERED * misordered + _CLOSE * close
            cost = cost + _RESHAPE * n
            # A parità di costo argmin prende la prima posizione: il risultato è sempre lo stesso.
            k = int(np.argmin(cost))
            if best is None or cost[k] < best[0]:
                left, top = int(x[k]), int(y[k])
                problem = "copre un volto" if covered[k] else "è fuori dall'ordine di lettura" if misordered[k] else None
                best = cost[k], Placement((left, top, left + width, top + height), n, problem)
        if best:
            placed[i] = best[1]
    return [placed.get(i) for i in range(len(requests))]
