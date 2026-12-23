"""Elementi da scegliere in projects/<nome>/build/ e le loro varianti."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, TypeAdapter, ValidationError

Mode = Literal["pick-one", "pick-many"]

# Cartelle di build/ le cui immagini sono varianti da scegliere, nell'ordine in cui si mostrano.
# Il percorso della cartella rispetto a build/ è l'id dell'elemento.
ELEMENTS: dict[str, Mode] = {
    "panels/*/*": "pick-one",  # panels/<pagina>/<cella>
    "characters/*/candidates": "pick-one",
    "characters/*/dataset": "pick-many",
    # Prova di una LoRA: si guardano tutte insieme, e si approva con `manga lora approve`.
    "characters/*/lora/*": "pick-many",
    "props/*/candidates": "pick-one",
    "props/*/dataset": "pick-many",
    "props/*/lora/*": "pick-many",
}


class Verdict(BaseModel):
    """Esito dell'auto-review su una variante; gli altri campi (es. checks) non servono qui e si ignorano."""

    discarded: bool
    reason: str = ""


# Contenuto di review.json: nome del file della variante → esito.
_REVIEW = TypeAdapter(dict[str, Verdict])


@dataclass
class Variant:
    """Immagine generata; request è la richiesta completa salvata dal motore."""

    file: str
    key: str
    request: dict
    discarded: bool
    reason: str

    @property
    def seed(self) -> int:
        """Seed con cui è stata generata."""
        return self.request["seed"]


@dataclass
class Element:
    """Vignetta, ritratto o dataset con le sue varianti; la variante n è variants[n - 1]."""

    id: str
    mode: Mode
    folder: Path
    variants: list[Variant]


def _load_review(folder: Path) -> dict[str, Verdict]:
    """Legge review.json, se c'è."""
    path = folder / "review.json"
    if not path.exists():
        return {}
    try:
        return _REVIEW.validate_json(path.read_bytes())
    except ValidationError as e:
        details = "; ".join(f"{'.'.join(map(str, err['loc'])) or '(file)'}: {err['msg']}" for err in e.errors())
        raise ValueError(f"{path}: {details}") from e


def _load_variants(folder: Path) -> list[Variant]:
    """Varianti complete della cartella, in ordine di generazione: rigenerare non cambia i numeri esistenti."""
    review = _load_review(folder)
    found = []
    for image in folder.glob("*.png"):
        path = image.with_suffix(".json")
        try:
            metadata = json.loads(path.read_text(encoding="utf-8"))
            order = path.stat().st_mtime_ns
        except (FileNotFoundError, json.JSONDecodeError):
            continue  # generazione in corso o interrotta: i metadati si scrivono per ultimi
        verdict = review.get(image.name, Verdict(discarded=False))
        variant = Variant(image.name, metadata["key"], metadata["request"], verdict.discarded, verdict.reason)
        found.append((order, image.name, variant))
    return [variant for *_, variant in sorted(found, key=lambda x: x[:2])]


def _natural(text: str) -> str:
    """Chiave di ordinamento in cui panels/p001/2 viene prima di panels/p001/10."""
    return re.sub(r"\d+", lambda m: m[0].zfill(8), text)


def list_elements(root: Path, target: str | None = None) -> list[Element]:
    """Elementi del progetto con almeno una variante; target è un id o l'inizio di più id (es. panels/p001)."""
    build = root / "build"
    elements = []
    for pattern, mode in ELEMENTS.items():
        ids = sorted((p.relative_to(build).as_posix() for p in build.glob(pattern) if p.is_dir()), key=_natural)
        for id_ in ids:
            if target is not None and not f"{id_}/".startswith(f"{target.rstrip('/')}/"):
                continue
            variants = _load_variants(build / id_)
            if variants:
                elements.append(Element(id_, mode, build / id_, variants))
    return elements


def find_element(root: Path, element_id: str) -> Element:
    """L'elemento con quell'id; ValueError se non ha varianti."""
    for element in list_elements(root, element_id):
        if element.id == element_id:
            return element
    raise ValueError(f"nessuna variante per {element_id} in {root / 'build'}")
