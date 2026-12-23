"""Didascalie del dataset: tag WD14 senza i tratti fissi, preceduti dal trigger della LoRA."""

import csv
import re
from collections.abc import Callable
from pathlib import Path

import numpy as np
from PIL import Image

from manga.characters.sheet import Sheet
from manga.config import Config, ModelEntry
from manga.models import model_path

# Probabilità minima di un tag: il valore usato dalla demo ufficiale del modello.
THRESHOLD = 0.35

# "1girl", "2boys", "solo": non sono tratti, dicono quante persone ci sono.
COUNT = re.compile(r"solo|\d\+?(girl|boy|other)s?")

# Tratti di un personaggio riconoscibili dall'ultima parola: anche quelli che la scheda non elenca
# (es. la frangia) devono legarsi al trigger.
_TRAIT_NOUNS = {
    "hair", "eyes", "eye", "bangs", "sidelocks", "ponytail", "twintails", "braid", "braids", "bun", "ahoge",
    "cut", "skin", "pupils", "ears", "tail", "horns", "wings", "breasts", "freckles", "beard", "mustache",
}  # fmt: skip
_TRAITS = {
    "flat chest", "muscular", "muscular male", "muscular female", "abs", "curvy", "plump", "petite",
    "dark-skinned female", "dark-skinned male", "tan", "mole", "scar", "heterochromia", "thick eyebrows",
    "one side up", "two side up", "hair intakes", "animal ear fluff", "fang", "fangs",
}  # fmt: skip
_TRAIT_PREFIXES = ("mole ", "scar ")
# Le stesse ultime parole descrivono anche espressioni, gesti e stati del momento, che si devono poter cambiare.
_CHANGING = {
    "closed", "half-closed", "covered", "covering", "narrowed", "rolling", "averting", "rubbing", "empty", "wet",
    "floating", "adjusting", "holding", "tying", "brushing", "own", "another's", "between", "under", "one",
    "hands", "crazy", "blank", "sparkling", "constricted", "heart-shaped", "fake", "spread",
}  # fmt: skip
# Eccezioni a _CHANGING: contengono una di quelle parole ma descrivono la pettinatura.
_HAIRSTYLES = {"hair between eyes", "hair over one eye"}


def _is_trait(sheet: Sheet, tag: str) -> bool:
    """Il tag descrive l'aspetto fisso del personaggio o dell'oggetto."""
    if COUNT.fullmatch(tag):
        return False
    words = set(tag.split())
    # Anche una descrizione più generica della scheda: "scar" per "small scar on cheek".
    if any(words <= set(trait.lower().split()) for trait in [*sheet.data.appearance, *sheet.data.marks]):
        return True
    if sheet.kind != "characters":
        return False
    if tag in _TRAITS | _HAIRSTYLES or tag.startswith(_TRAIT_PREFIXES):
        return True
    return tag.split()[-1] in _TRAIT_NOUNS and not words & _CHANGING


def build_caption(sheet: Sheet, tags: list[str]) -> str:
    """Didascalia di un'immagine: trigger, poi i tag di ciò che può cambiare."""
    # Un tratto presente nelle immagini ma non nel testo si lega all'unica parola sempre uguale: il trigger.
    return ", ".join([sheet.data.id, *(t for t in tags if not _is_trait(sheet, t))])


def write_captions(root: Path, sheet: Sheet, tagger: Callable[[Path], list[str]]) -> int:
    """Scrive <immagine>.txt accanto a ogni immagine di selected/, canonico compreso; ne restituisce il numero."""
    folder = root / "build" / sheet.element / "selected"
    images = dataset_images(root, sheet)
    for old in folder.glob("*.txt"):
        old.unlink()
    for image in images:
        image.with_suffix(".txt").write_text(build_caption(sheet, tagger(image)) + "\n", encoding="utf-8")
    return len(images)


def dataset_images(root: Path, sheet: Sheet) -> list[Path]:
    """Immagini da cui si addestra: il canonico e quelle scelte; ValueError se non ci sono scelte."""
    images = sorted((root / "build" / sheet.element / "selected").glob("*.png"))
    # Il numero minimo lo garantisce già il comando che le copia.
    if all(i.name == "canonical.png" for i in images):
        raise ValueError(
            f"nessuna immagine scelta per {sheet.data.id}: completa prima manga character dataset "
            f"{root.name} {sheet.data.id}"
        )
    return images


def _session(model: Path):
    """Sessione onnxruntime sulla GPU, o sulla CPU se CUDA non è disponibile (più lenta, stessi tag)."""
    # Import qui: carica librerie pesanti, che servono solo a questo comando.
    import onnxruntime

    # Le librerie CUDA arrivano come pacchetti Python: senza questa chiamata non verrebbero trovate.
    onnxruntime.preload_dlls()
    return onnxruntime.InferenceSession(model, providers=["CUDAExecutionProvider", "CPUExecutionProvider"])


class Tagger:
    """Tagger WD14: immagine → tag Danbooru, dal più probabile."""

    def __init__(self, model: Path, tags: Path):
        """model: file .onnx; tags: il .csv con un tag per ogni uscita del modello."""
        self.session = _session(model)
        with tags.open(encoding="utf-8") as f:
            self.rows = list(csv.DictReader(f))

    def __call__(self, image: Path) -> list[str]:
        """Tag generali sopra la soglia; valutazioni e nomi di personaggi noti non servono."""
        entry = self.session.get_inputs()[0]
        scores = self.session.run(None, {entry.name: _pixels(image, entry.shape[1])})[0][0]
        found = [(s, r["name"]) for s, r in zip(scores, self.rows) if r["category"] == "0" and s > THRESHOLD]
        # Le faccine (es. ^_^) contengono "_": quasi tutte sono i soli tag di al massimo 3 caratteri.
        return [n if len(n) <= 3 else n.replace("_", " ") for _, n in sorted(found, reverse=True)]


def _pixels(path: Path, size: int) -> np.ndarray:
    """Immagine nella forma attesa dal modello: quadrata con bordi bianchi, BGR, valori 0-255."""
    with Image.open(path) as image:
        image = image.convert("RGB")
    side = max(image.size)
    square = Image.new("RGB", (side, side), (255, 255, 255))
    square.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
    square = square.resize((size, size), Image.Resampling.BICUBIC)
    return np.asarray(square, dtype=np.float32)[None, :, :, ::-1]


def load_tagger(cfg: Config, models: list[ModelEntry]) -> Tagger:
    """Tagger di models.yaml: tra i file della cartella tagger, il .onnx e il .csv."""
    paths = {}
    for suffix in (".onnx", ".csv"):
        entry = next((m for m in models if m.folder == "tagger" and m.file.endswith(suffix)), None)
        if entry is None:
            raise ValueError(f"nessun modello tagger {suffix} in models.yaml")
        paths[suffix] = model_path(cfg, entry)
        if not paths[suffix].is_file():
            raise ValueError(f"{paths[suffix]} mancante: manga models download --only {entry.name}")
    return Tagger(paths[".onnx"], paths[".csv"])
