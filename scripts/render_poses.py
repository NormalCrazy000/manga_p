# /// script
# dependencies = ["pillow"]
# ///
"""Disegna gli scheletri di assets/poses/: da ogni <nome>.json (formato OpenPose) il suo <nome>.png.

Da lanciare dopo aver aggiunto o modificato un JSON: uv run scripts/render_poses.py
"""

import json
import math
from pathlib import Path

from PIL import Image, ImageDraw

POSES = Path(__file__).resolve().parent.parent / "assets/poses"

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


def render(pose: dict) -> Image.Image:
    """Scheletro su fondo nero; un punto con confidenza 0 non è visibile e si salta."""
    image = Image.new("RGB", (pose["canvas_width"], pose["canvas_height"]))
    draw = ImageDraw.Draw(image)
    flat = pose["people"][0]["pose_keypoints_2d"]
    points = [(x, y) if c else None for x, y, c in zip(flat[::3], flat[1::3], flat[2::3])]
    for (i, j), color in zip(LIMBS, COLORS):
        a, b = points[i - 1], points[j - 1]
        if a and b:
            # Arti al 60% di intensità, per distinguerli dai punti.
            draw.polygon(_limb(a, b), fill=tuple(int(c * 0.6) for c in color))
    for point, color in zip(points, COLORS):
        if point:
            x, y = point
            draw.ellipse((x - RADIUS, y - RADIUS, x + RADIUS, y + RADIUS), fill=color)
    return image


if __name__ == "__main__":
    for path in sorted(POSES.glob("*.json")):
        render(json.loads(path.read_text())).save(path.with_suffix(".png"), optimize=True)
        print(path.with_suffix(".png"))
