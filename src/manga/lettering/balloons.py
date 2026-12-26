"""Balloon con il testo: a capo, forme, coda e pagina finale."""

import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from manga.compose.page import cell_points, chosen_images, crop_box
from manga.lettering.detect import Box, left_to_right, speaker_faces
from manga.lettering.layout import Placement, Request, defects, inset, place
from manga.project import MangaProject
from manga.schema.page import Dialogue, Panel

Point = tuple[float, float]

# Corpo del testo in punti, dal preferito al minimo ancora leggibile in stampa. Vale per tutta la vignetta.
SIZES_PT = (9, 8.5, 8, 7.5, 7, 6.5)
SHOUT_SCALE = 1.25
# In rapporto al corpo del testo.
LINE_HEIGHT, PADDING, BUMP, SPIKE = 1.15, 0.4, 0.5, 0.9

# Misure di stampa, in millimetri.
STROKE_MM = 0.3
# Dal bordo della vignetta.
MARGIN_MM = 1.5
# Tra balloon, e dai volti: ci deve stare una coda corta.
GAP_MM = 2.0
STEP_MM = 1.0
TAIL_WIDTH_MM = 2.5
TAIL_LENGTH_MM = 8.0

# Proporzione preferita di un balloon, e quante alternative provare per farlo stare accanto ai volti.
RATIO, SHAPES = 1.4, 8


def _px(project: MangaProject, mm: float) -> int:
    """Millimetri in pixel alla risoluzione di stampa, almeno 1."""
    return max(1, round(mm / 25.4 * project.project.page.dpi))


def wraps(text: str, font: ImageFont.FreeTypeFont) -> list[list[str]]:
    """Modi di andare a capo: per ogni numero di righe quello più stretto, senza spezzare le parole."""
    words = text.split()
    widths, space = [font.getlength(w) for w in words], font.getlength(" ")

    def wrap(limit: float) -> list[list[str]]:
        """Riempie righe larghe al massimo limit."""
        lines, used = [[words[0]]], widths[0]
        for word, width in zip(words[1:], widths[1:]):
            if used + space + width <= limit:
                lines[-1].append(word)
                used += space + width
            else:
                lines.append([word])
                used = width
        return lines

    options = []
    for count in range(1, len(words) + 1):
        # Ricerca binaria della larghezza minima con cui il testo sta in count righe.
        low, high = math.ceil(max(widths)), math.ceil(sum(widths) + space * len(words))
        while low < high:
            middle = (low + high) // 2
            if len(wrap(middle)) <= count:
                high = middle
            else:
                low = middle + 1
        lines = [" ".join(line) for line in wrap(low)]
        if lines not in options:
            options.append(lines)
    return options


def inner_axes(widths: list[float], line: float) -> tuple[float, float]:
    """Semiassi dell'ovale più piccolo, con le proporzioni del testo, che contiene righe centrate alte line."""
    half_width, half_height = max(widths) / 2, len(widths) * line / 2
    # La prima e l'ultima riga sono spesso più corte: conta la distanza dell'angolo più esterno.
    reach = max(
        math.hypot(w / 2 / half_width, max(abs(i * line - half_height), abs((i + 1) * line - half_height)) / half_height)
        for i, w in enumerate(widths)
    )
    return half_width * reach, half_height * reach


def body(kind: str, a: float, b: float, extra: float) -> list[Point]:
    """Contorno del balloon intorno a (0, 0): a e b sono i semiassi interni, extra quanto sporgono gobbe e punte."""
    if kind == "narration":
        return [(-a, -b), (a, -b), (a, b), (-a, b)]
    if kind == "shout":
        # Punte alterne, una lunga e una corta: con punte tutte uguali sembrerebbe un sole.
        count = 28
        outward = [(0, extra, 0, 0.6 * extra)[i % 4] for i in range(2 * count)]
    else:
        count = 180
        bumps = 11 if kind == "thought" else 0
        outward = [extra * abs(math.sin(bumps * math.pi * i / (2 * count))) for i in range(2 * count)]
    angles = [math.pi * i / count for i in range(2 * count)]
    return [((a + out) * math.cos(t), (b + out) * math.sin(t)) for t, out in zip(angles, outward)]


@dataclass(frozen=True)
class Shape:
    """Un modo di impaginare una battuta: righe, semiassi interni e sporgenza del contorno."""

    lines: list[str]
    a: float
    b: float
    extra: float

    def size(self, stroke: int) -> tuple[int, int]:
        """Larghezza e altezza del balloon, contorno compreso."""
        return tuple(math.ceil(2 * (half + self.extra + stroke)) for half in (self.a, self.b))


def _shapes(dialogue: Dialogue, font: ImageFont.FreeTypeFont) -> list[Shape]:
    """Forme possibili del balloon di una battuta, dalla preferita."""
    padding = 2 * PADDING * font.size
    extra = {"thought": BUMP, "shout": SPIKE}.get(dialogue.type, 0) * font.size
    shapes = []
    for lines in wraps(dialogue.text, font):
        widths, line = [font.getlength(text) for text in lines], LINE_HEIGHT * font.size
        if dialogue.type == "narration":
            a, b = (max(widths) + padding) / 2, (len(lines) * line + padding) / 2
        else:
            a, b = inner_axes(widths, line)
            a, b = a + padding / 2, b + padding / 2
        shapes.append(Shape(lines, a, b, extra))
    return sorted(shapes, key=lambda s: abs(math.log(s.a / s.b / RATIO)))[:SHAPES]


def _fonts(project: MangaProject, fonts_dir: Path, points: float) -> dict[str, ImageFont.FreeTypeFont]:
    """Font di ogni tipo di battuta, al corpo indicato in punti."""
    fonts = {}
    for kind, file in project.project.fonts.model_dump().items():
        size = points / 72 * project.project.page.dpi * (SHOUT_SCALE if kind == "shout" else 1)
        try:
            # BASIC: il motore alternativo c'è solo su alcuni sistemi, e darebbe pagine diverse.
            fonts[kind] = ImageFont.truetype(fonts_dir / file, size, layout_engine=ImageFont.Layout.BASIC)
        except OSError as e:
            raise ValueError(f"font {kind} non leggibile: {fonts_dir / file} (fonts in project.yaml)") from e
    return fonts


def tail(
    kind: str,
    center: Point,
    shape: Shape,
    target: Point,
    obstacles: list[Box],
    inside: Callable[[float, float], bool],
    width: int,
    length: int,
    stroke: int,
) -> list[list[Point]]:
    """Contorni della coda verso target: una punta, o fino a tre bollini per un pensiero; niente se non c'è spazio.

    Si ferma prima di obstacles (volti e altri balloon) e di uscire dalla cella, e non è mai più lunga di length.
    """
    dx, dy = target[0] - center[0], target[1] - center[1]
    distance = math.hypot(dx, dy)
    if not distance:
        return []
    dx, dy = dx / distance, dy / distance
    # Distanza dal centro al bordo interno del balloon in quella direzione.
    edge = 1 / math.hypot(dx / shape.a, dy / shape.b)
    start = edge + shape.extra
    end, clear = start, width / 5
    for reach in range(math.ceil(start), math.floor(min(distance, start + length))):
        x, y = center[0] + dx * reach, center[1] + dy * reach
        if not inside(x, y):
            break
        if any(x0 - clear < x < x1 + clear and y0 - clear < y < y1 + clear for x0, y0, x1, y1 in obstacles):
            break
        end = reach
    if kind == "thought":
        # Raggi col contorno. Se lo spazio è poco si tolgono i più grandi: rimpicciolirli tutti farebbe una macchia.
        radii = [0.44 * width, 0.32 * width, 0.22 * width]
        free = end - start - stroke
        while radii and free < 2 * sum(radii) + stroke * len(radii):
            radii.pop(0)
        dots, reach = [], start + stroke
        for radius in radii:
            reach += (free - 2 * sum(radii)) / len(radii) + radius
            x, y = center[0] + dx * reach, center[1] + dy * reach
            dots.append([(x + px, y + py) for px, py in body("speech", radius - stroke, radius - stroke, 0)])
            reach += radius
        return dots
    if end - start < width / 2:
        return []
    # La base sta dentro il balloon: il riempimento bianco la fonde con lui.
    x, y = center[0] + dx * edge * 0.7, center[1] + dy * edge * 0.7
    side_x, side_y = -dy * width / 2, dx * width / 2
    return [[(x + side_x, y + side_y), (center[0] + dx * end, center[1] + dy * end), (x - side_x, y - side_y)]]


def _faces_on_page(
    panel: Panel, image: Path, points: list[tuple[int, int]], detect: Callable[[Path], list[Box]]
) -> tuple[list[Box], dict[str, Point]]:
    """Volti visibili nella cella e punto verso cui sta ogni personaggio, in pixel della pagina."""
    left, top = min(x for x, _ in points), min(y for _, y in points)
    right, bottom = max(x for x, _ in points), max(y for _, y in points)
    with Image.open(image) as opened:
        size = opened.size
    # Lo stesso ritaglio fatto in impaginazione.
    x0, y0, x1, y1 = crop_box(size, (right - left, bottom - top), panel.focus)
    scale = (right - left) / (x1 - x0)

    def move(x: float, y: float) -> Point:
        """Dall'immagine alla pagina; ciò che è stato tagliato finisce sul bordo della cella."""
        return (
            min(max(left + (x - x0) * scale, left), right),
            min(max(top + (y - y0) * scale, top), bottom),
        )

    found = detect(image)
    boxes = [(*move(*f[:2]), *move(*f[2:])) for f in found]
    speakers = speaker_faces(panel, found, size[0])
    people = left_to_right(panel)
    targets = {}
    for i, id_ in enumerate(people):
        if id_ in speakers:
            f = speakers[id_]
            targets[id_] = move((f[0] + f[2]) / 2, (f[1] + f[3]) / 2)
        else:
            # Volto non trovato: il personaggio è comunque nella sua fascia, e la testa sta nella metà alta.
            targets[id_] = move((i + 0.5) / len(people) * size[0], 0.4 * size[1])
    return [b for b in boxes if b[2] > b[0] and b[3] > b[1]], targets


def _letter_panel(
    project: MangaProject,
    panel: Panel,
    points: list[tuple[int, int]],
    faces: list[Box],
    targets: dict[str, Point],
    fonts_dir: Path,
    draw: ImageDraw.ImageDraw,
) -> list[Placement | None]:
    """Disegna i balloon di una vignetta e ne restituisce le posizioni; None per chi non entra."""
    dialogues = panel.dialogues
    stroke, gap = _px(project, STROKE_MM), _px(project, GAP_MM)
    border = project.project.page.border_mm
    left, top = min(x for x, _ in points), min(y for _, y in points)
    # La punta della coda può avvicinarsi al bordo più del balloon, ma il suo contorno non deve toccarlo.
    allowed = inset(points, _px(project, border) + 2 * stroke)

    def inside(x: float, y: float) -> bool:
        """Il punto della pagina è dentro la cella, bordo escluso."""
        return allowed.getpixel((x - left, y - top)) > 0

    # Chi è fuori campo e la narrazione non hanno un punto da indicare.
    aims = [None if d.type == "narration" else targets.get(d.speaker) for d in dialogues]
    best = None
    for size in SIZES_PT:
        fonts = _fonts(project, fonts_dir, size)
        shapes = [_shapes(d, fonts[d.type]) for d in dialogues]
        requests = [
            Request([s.size(stroke) for s in options], d.anchor, aim)
            for d, options, aim in zip(dialogues, shapes, aims)
        ]
        rtl = project.project.reading_direction == "rtl"
        placed = place(points, faces, requests, rtl, _px(project, STEP_MM), _px(project, MARGIN_MM + border), gap)
        # Si rimpicciolisce solo se serve a qualcosa: a parità di difetti resta il corpo più grande.
        if best is None or defects(placed) < defects(best[2]):
            best = fonts, shapes, placed
        if not any(defects(placed)):
            break
    fonts, shapes, placed = best
    for i, (dialogue, options, position, aim) in enumerate(zip(dialogues, shapes, placed, aims)):
        if position is None:
            continue
        shape, font = options[position.size], fonts[dialogue.type]
        x0, y0, x1, y1 = position.box
        x, y = (x0 + x1) / 2, (y0 + y1) / 2
        outlines = [[(x + px, y + py) for px, py in body(dialogue.type, shape.a, shape.b, shape.extra)]]
        if aim:
            others = [p.box for j, p in enumerate(placed) if p and j != i]
            limits = _px(project, TAIL_WIDTH_MM), _px(project, TAIL_LENGTH_MM)
            outlines += tail(dialogue.type, (x, y), shape, aim, faces + others, inside, *limits, stroke)
        # Prima tutti i contorni e poi tutti i riempimenti: balloon e coda diventano una forma sola.
        for outline in outlines:
            draw.line([*outline, *outline[:2]], fill=0, width=2 * stroke, joint="curve")
        for outline in outlines:
            draw.polygon(outline, fill=255)
        line = LINE_HEIGHT * font.size
        for n, text in enumerate(shape.lines):
            draw.text((x, y + (n - (len(shape.lines) - 1) / 2) * line), text, fill=0, font=font, anchor="mm")
    return placed


def letter_page(
    project: MangaProject, page_name: str, detect: Callable[[Path], list[Box]], fonts_dir: Path
) -> tuple[Path, list[str]]:
    """Aggiunge i balloon alla pagina composta e scrive build/pages/<pagina>.png; restituisce file e avvisi.

    detect trova i volti di un'immagine, in pixel dell'immagine.
    """
    images = chosen_images(project, page_name)
    folder = project.root / "build/pages"
    art = folder / f"{page_name}_art.png"
    if not art.is_file():
        raise ValueError(f"{art} mancante: manga compose {project.root.name} {page_name}")
    with Image.open(art) as opened:
        sheet = opened.convert("L")
    if sheet.size != project.project.page.size_px():
        raise ValueError(f"{art} ha un altro formato di pagina: manga compose {project.root.name} {page_name}")
    draw, warnings = ImageDraw.Draw(sheet), []
    for panel in project.pages[page_name].panels:
        if not panel.dialogues:
            continue
        points = cell_points(project, page_name, panel.cell)
        faces, targets = _faces_on_page(panel, images[panel.cell], points, detect)
        placed = _letter_panel(project, panel, points, faces, targets, fonts_dir, draw)
        for n, (dialogue, position) in enumerate(zip(panel.dialogues, placed), 1):
            problem = position.problem if position else "non entra nella vignetta e non è stata disegnata"
            if problem:
                who = dialogue.speaker or dialogue.type
                warnings.append(
                    f"{page_name}, vignetta {panel.cell}, battuta {n} ({who}: «{dialogue.text}»): {problem}"
                )
    path = folder / f"{page_name}.png"
    dpi = project.project.page.dpi
    sheet.save(path, dpi=(dpi, dpi))
    return path, warnings
