"""Auto-review: riepilogo delle varianti da far controllare a Claude Code e salvataggio dei suoi esiti."""

import json
from pathlib import Path

from pydantic import ConfigDict, TypeAdapter, ValidationError, model_validator

from manga.characters.sheet import load_sheet
from manga.project import load_project
from manga.review.variants import Element, Verdict, find_element, list_elements
from manga.schema import SchemaModel
from manga.schema.page import Panel
from manga.schema.prop import Prop


class Checks(SchemaModel):
    """Controlli su una variante: false = errore evidente."""

    # Capelli, occhi, abiti e segni particolari come nelle schede.
    traits: bool
    # Mani e arti.
    anatomy: bool
    # Nessun personaggio mancante o in più.
    characters: bool
    # Niente colore nelle vignette in bianco e nero.
    color: bool
    # Niente scritte o filigrane.
    text: bool


class CheckedVerdict(Verdict):
    """Esito completo, come lo scrive l'auto-review: la pagina di scelta ne legge solo una parte."""

    model_config = ConfigDict(extra="forbid")

    checks: Checks

    @model_validator(mode="after")
    def _consistent(self) -> "CheckedVerdict":
        """Si scarta se e solo se un controllo è fallito, e sempre dicendo perché."""
        if self.discarded == all(self.checks.model_dump().values()):
            raise ValueError("discarded e checks si contraddicono: è true se e solo se un controllo è false")
        if self.discarded and not self.reason.strip():
            raise ValueError("reason obbligatorio per una variante scartata")
        return self


_VERDICTS = TypeAdapter(dict[str, CheckedVerdict])


def _saved(folder: Path) -> dict[str, dict]:
    """Esiti già presenti in review.json."""
    path = folder / "review.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _look(root: Path, sheet: Prop) -> dict:
    """Aspetto atteso di un personaggio o oggetto, col ritratto canonico se è su disco."""
    canonical = root / sheet.canonical_image if sheet.canonical_image else None
    return {
        "id": sheet.id,
        "appearance": sheet.appearance,
        "marks": sheet.marks,
        # build/ non è versionata: la scheda può indicare un ritratto che qui non c'è.
        "canonical_image": str(canonical.resolve()) if canonical and canonical.is_file() else None,
    }


def _summary(element: Element, expected: dict, with_prompt: bool) -> dict:
    """Riepilogo di un elemento, con le sole varianti non ancora controllate."""
    saved = _saved(element.folder)
    return {
        "element": element.id,
        "expected": expected,
        "variants": [
            {"n": n, "file": v.file, "path": str((element.folder / v.file).resolve())}
            | ({"prompt": v.request["prompt"]} if with_prompt else {})
            for n, v in enumerate(element.variants, 1)
            if v.file not in saved
        ],
    }


def _prepare_dataset(root: Path, target: str) -> dict:
    """Riepilogo del dataset di un personaggio o oggetto."""
    kind, id_, _ = target.split("/")
    element = find_element(root, target)
    look = _look(root, load_sheet(root, id_).data)
    expected = {"style": "color", "characters": [], "props": []} | {kind: [look]}
    # Abito, espressione e inquadratura cambiano a ogni immagine: li dice il suo prompt.
    return _summary(element, expected, with_prompt=True)


def _prepare_page(root: Path, page_name: str, layouts_dir: Path) -> list[dict]:
    """Riepilogo di ogni vignetta della pagina che ha varianti."""
    project = load_project(root, layouts_dir)
    if page_name not in project.pages:
        raise ValueError(f"pagina {page_name} inesistente in {root / 'pages'}")

    def expected(panel: Panel) -> dict:
        """Ciò che si deve vedere nella vignetta, dalla pagina e dalle schede."""
        return {
            "style": project.project.style,
            "shot": panel.shot,
            "angle": panel.angle,
            "characters": [
                _look(root, project.characters[pc.id])
                | {"outfit": project.characters[pc.id].outfits[pc.outfit] if pc.outfit else []}
                | {"expression": pc.expression, "pose": pc.pose, "position": pc.position}
                for pc in panel.characters
            ],
            "props": [_look(root, project.props[p]) for p in panel.props],
            "location": project.locations[panel.location].tags if panel.location else [],
            "prompt_extra": panel.prompt_extra,
        }

    elements = {e.id: e for e in list_elements(root, f"panels/{page_name}")}
    summaries = [
        _summary(elements[id_], expected(panel), with_prompt=False)
        for panel in project.pages[page_name].panels
        if (id_ := f"panels/{page_name}/{panel.cell}") in elements
    ]
    if not summaries:
        raise ValueError(f"nessuna variante di {page_name}: manga render {root.name} {page_name}")
    return summaries


def prepare(root: Path, target: str, layouts_dir: Path) -> list[dict]:
    """Elementi con varianti ancora da controllare: aspetto atteso e percorsi delle immagini.

    target è il nome di una pagina oppure l'id di un dataset, es. characters/aiko/dataset.
    """
    if "/" not in target:
        summaries = _prepare_page(root, target, layouts_dir)
    elif target.count("/") == 2 and target.endswith("/dataset"):
        summaries = [_prepare_dataset(root, target)]
    else:
        raise ValueError(f"{target}: indica una pagina (p001) o un dataset (characters/<id>/dataset)")
    return [s for s in summaries if s["variants"]]


def write_review(root: Path, element_id: str, text: str) -> tuple[int, int]:
    """Valida gli esiti (JSON: file → esito) e li aggiunge a review.json; restituisce (scartate, varianti)."""
    element = find_element(root, element_id)
    try:
        verdicts = _VERDICTS.validate_json(text)
    except ValidationError as e:
        details = "; ".join(f"{'.'.join(map(str, err['loc'])) or 'JSON'}: {err['msg']}" for err in e.errors())
        raise ValueError(f"esiti non validi: {details}") from e
    files = {v.file for v in element.variants}
    if unknown := sorted(verdicts.keys() - files):
        raise ValueError(f"{element_id}: varianti inesistenti: {', '.join(unknown)}")
    saved = _saved(element.folder) | _VERDICTS.dump_python(verdicts, exclude_unset=True)
    # Scrittura in due passi: la pagina di scelta può leggere il file nello stesso momento.
    tmp = element.folder / "review.json.tmp"
    tmp.write_text(json.dumps(saved, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(element.folder / "review.json")
    return sum(saved[f]["discarded"] for f in files & saved.keys()), len(files)
