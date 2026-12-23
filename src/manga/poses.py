"""Libreria di pose (assets/poses/): lettura, disegno degli scheletri ed estrazione da un'immagine."""

import json
import math
import re
import uuid
from pathlib import Path

from PIL import Image, ImageDraw

from manga.comfy.client import ComfyClient
from manga.schema import ID_PATTERN

# Punto del corpo in pixel; None se non è visibile.
Point = tuple[float, float] | None

WORKFLOW = Path(__file__).parent / "workflows/dwpose.json"

# Tela di ogni posa della libreria, e spazio lasciato attorno alla persona estratta.
CANVAS = (832, 1216)
MARGIN = 64

# Coppie di punti (COCO-18, da 1) e colori usati per addestrare i ControlNet OpenPose.
LIMBS = [
    (2, 3), (2, 6), (3, 4), (4, 5), (6, 7), (7, 8), (2, 9), (9, 10), (10, 11),
    (2, 12), (12, 13), (13, 14), (2, 1), (1, 15), (15, 17), (1, 16), (16, 18),
]  # fmt: skip
COLORS = [
    (255, 0, 0), (255, 85, 0), (255, 170, 0), (255, 255, 0), (170, 255, 0), (85, 255, 0),
    (0, 255, 0), (0, 255, 85), (0, 255, 170), (0, 255, 255), (0, 170, 255), (0, 85, 255),
    (0, 0, 255), (85, 0, 255), (170, 0, 255), (255, 0, 255), (255, 0, 170), (255, 0, 85),
]  # fmt: skip
# Metà spessore degli arti e raggio dei punti: 4 px × 3, la scala che il ControlNet di xinsir
# si aspetta per immagini con il lato maggiore tra 1000 e 2000 px.
RADIUS = 12


def _points(person: dict) -> list[Point]:
    """I 18 punti di una persona nel formato OpenPose; confidenza 0 = non visibile."""
    flat = person["pose_keypoints_2d"]
    return [(x, y) if c else None for x, y, c in zip(flat[::3], flat[1::3], flat[2::3])]


def load_pose(path: Path) -> list[Point]:
    """Punti di una posa della libreria."""
    return _points(json.loads(path.read_text())["people"][0])


def _limb(a: tuple, b: tuple) -> list[tuple]:
    """Contorno dell'ellisse che unisce due punti."""
    cx, cy = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    half, angle = math.dist(a, b) / 2, math.atan2(b[1] - a[1], b[0] - a[0])
    outline = []
    for degrees in range(0, 360, 5):
        x, y = half * math.cos(math.radians(degrees)), RADIUS * math.sin(math.radians(degrees))
        outline.append(
            (cx + x * math.cos(angle) - y * math.sin(angle), cy + x * math.sin(angle) + y * math.cos(angle))
        )
    return outline


def draw(people: list[list[Point]], size: tuple[int, int]) -> Image.Image:
    """Scheletri su fondo nero, nello stile dei ControlNet OpenPose."""
    image = Image.new("RGB", size)
    canvas = ImageDraw.Draw(image)
    for points in people:
        for (i, j), color in zip(LIMBS, COLORS):
            a, b = points[i - 1], points[j - 1]
            if a and b:
                # Arti al 60% di intensità, per distinguerli dai punti.
                canvas.polygon(_limb(a, b), fill=tuple(int(c * 0.6) for c in color))
        for point, color in zip(points, COLORS):
            if point:
                x, y = point
                canvas.ellipse((x - RADIUS, y - RADIUS, x + RADIUS, y + RADIUS), fill=color)
    return image


def render_png(path: Path) -> Path:
    """Disegna accanto al JSON di una posa il suo PNG."""
    png = path.with_suffix(".png")
    draw([load_pose(path)], CANVAS).save(png, optimize=True)
    return png


def fit_canvas(points: list[Point]) -> list[Point]:
    """Porta la persona al centro della tela, grande quanto ci sta, senza cambiarne le proporzioni."""
    xs, ys = zip(*(p for p in points if p))
    left, top, width, height = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
    # max(…, 1): punti tutti sulla stessa riga o colonna.
    scale = min((CANVAS[0] - 2 * MARGIN) / max(width, 1), (CANVAS[1] - 2 * MARGIN) / max(height, 1))
    dx, dy = (CANVAS[0] - width * scale) / 2, (CANVAS[1] - height * scale) / 2
    return [p and (round((p[0] - left) * scale + dx), round((p[1] - top) * scale + dy)) for p in points]


def _to_json(points: list[Point]) -> str:
    """Posa nel formato della libreria, un punto per riga così si ritocca a mano."""
    rows = ",\n".join(f"          {p[0]}, {p[1]}, 1" if p else "          0, 0, 0" for p in points)
    return (
        f'{{\n  "canvas_width": {CANVAS[0]},\n  "canvas_height": {CANVAS[1]},\n  "people": [\n    {{\n'
        f'      "pose_keypoints_2d": [\n{rows}\n      ]\n    }}\n  ]\n}}\n'
    )


def extract_pose(image: Path, name: str, poses_dir: Path, client: ComfyClient, force: bool = False) -> Path:
    """Aggiunge alla libreria la posa dell'unica persona dell'immagine; restituisce il suo JSON."""
    # Il nome diventa un percorso: non deve uscire dalla libreria.
    if not re.fullmatch(ID_PATTERN, name):
        raise ValueError(f"nome non valido: {name} (solo minuscole, cifre, - e _)")
    path = poses_dir / f"{name}.json"
    if path.exists() and not force:
        raise ValueError(f"posa {path} già presente: --force la sostituisce, ma le immagini che la usano andranno rigenerate")
    if not image.is_file():
        raise ValueError(f"immagine {image} mancante")
    # Un nome nuovo ogni volta: con la stessa foto ComfyUI userebbe la cache, e non ridarebbe i punti.
    upload = f"manga_{uuid.uuid4().hex}.png"
    workflow = json.loads(WORKFLOW.read_text())
    workflow["photo"]["inputs"]["image"] = upload
    # DWPose dà coordinate in pixel dell'immagine: basta scalarle.
    people = [_points(p) for p in client.run_pose(workflow, {upload: image.read_bytes()})["people"]]
    people = [points for points in people if any(points)]
    if not people:
        raise ValueError(f"nessuna persona trovata in {image}")
    if len(people) > 1:
        raise ValueError(f"{len(people)} persone in {image}: ritaglia quella con la posa da salvare")
    path.write_text(_to_json(fit_canvas(people[0])))
    render_png(path)
    return path
