"""Volti nelle vignette (YOLOv8 anime face) e loro abbinamento ai personaggi della pagina."""

from pathlib import Path

import numpy as np
from PIL import Image

from manga.config import Config, ModelEntry
from manga.models import model_path
from manga.schema.page import Panel

# Riquadro: sinistra, alto, destra, basso, in pixel.
Box = tuple[float, float, float, float]

# Sicurezza minima di un volto: il valore consigliato dagli autori per questa versione del modello.
THRESHOLD = 0.307
# Due riquadri che coincidono più di così sono lo stesso volto.
SAME_FACE = 0.5
# Lato lungo dell'immagine data al modello, quello con cui è stato addestrato.
SIZE = 640


def _iou(a: Box, b: Box) -> float:
    """Quanto due riquadri coincidono, da 0 a 1."""
    shared = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    areas = [(x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in (a, b)]
    return shared / (sum(areas) - shared)


def decode(output: np.ndarray, scale: float) -> list[Box]:
    """Volti dall'uscita del modello, dal più sicuro; scale è la riduzione applicata all'immagine."""
    # Una colonna per candidato: centro x e y, larghezza, altezza, sicurezza.
    rows = output[0].T
    rows = rows[rows[:, 4] > THRESHOLD]
    boxes: list[Box] = []
    for x, y, w, h, _ in rows[np.argsort(-rows[:, 4], kind="stable")].tolist():
        box = tuple(v / scale for v in (x - w / 2, y - h / 2, x + w / 2, y + h / 2))
        # Il modello propone più riquadri per lo stesso volto: resta il più sicuro.
        if all(_iou(box, other) < SAME_FACE for other in boxes):
            boxes.append(box)
    return boxes


def _session(model: Path):
    """Sessione onnxruntime sulla CPU: basta per poche immagini, e il risultato non cambia da una volta all'altra."""
    # Import qui: carica librerie pesanti, che servono solo a questo comando.
    import onnxruntime

    return onnxruntime.InferenceSession(model, providers=["CPUExecutionProvider"])


class Detector:
    """Rilevatore di volti: immagine → riquadri nei suoi pixel."""

    def __init__(self, model: Path):
        """model: file .onnx."""
        self.session = _session(model)

    def __call__(self, image: Path) -> list[Box]:
        """Volti trovati nell'immagine, dal più sicuro."""
        with Image.open(image) as opened:
            picture = opened.convert("RGB")
        scale = SIZE / max(picture.size)
        width, height = (round(v * scale) for v in picture.size)
        # Il modello vuole lati multipli di 32: si aggiunge del grigio a destra e in basso.
        canvas = Image.new("RGB", (-(-width // 32) * 32, -(-height // 32) * 32), (114, 114, 114))
        canvas.paste(picture.resize((width, height), Image.Resampling.BILINEAR))
        pixels = np.asarray(canvas, dtype=np.float32).transpose(2, 0, 1)[None] / 255
        return decode(self.session.run(None, {"images": pixels})[0], scale)


def load_detector(cfg: Config, models: list[ModelEntry]) -> Detector:
    """Rilevatore di models.yaml: tra i file della cartella detect, il primo .onnx."""
    entry = next((m for m in models if m.folder == "detect" and m.file.endswith(".onnx")), None)
    if entry is None:
        raise ValueError("nessun modello detect .onnx in models.yaml")
    path = model_path(cfg, entry)
    if not path.is_file():
        raise ValueError(f"{path} mancante: manga models download --only {entry.name}")
    return Detector(path)


def left_to_right(panel: Panel) -> list[str]:
    """Id dei personaggi da sinistra a destra: a parità di position vale l'ordine della pagina, come nel disegno."""
    order = ["left", "center", "right"]
    return [pc.id for pc in sorted(panel.characters, key=lambda pc: order.index(pc.position))]


def speaker_faces(panel: Panel, faces: list[Box], width: int) -> dict[str, Box]:
    """Volto di ogni personaggio della vignetta; manca chi non ne ha uno riconoscibile. width: larghezza dell'immagine."""
    people = left_to_right(panel)
    if len(faces) == len(people):
        return dict(zip(people, sorted(faces, key=lambda f: f[0] + f[2])))
    # Volti mancanti (es. di spalle) o in più: ognuno è disegnato nella sua fascia, e lì si cerca il più grande.
    found = {}
    for i, id_ in enumerate(people):
        band = [f for f in faces if i <= (f[0] + f[2]) / 2 / width * len(people) < i + 1]
        if band:
            found[id_] = max(band, key=lambda f: (f[2] - f[0]) * (f[3] - f[1]))
    return found
