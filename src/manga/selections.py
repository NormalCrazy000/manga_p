"""Registro delle scelte dell'utente (projects/<nome>/selections.yaml), versionato: rende ripetibili le pagine."""

from datetime import datetime
from pathlib import Path

from pydantic import RootModel
from ruamel.yaml import YAML

from manga.project import ProjectError, load_yaml
from manga.review.variants import Element
from manga.schema import SchemaModel


class Choice(SchemaModel):
    """Variante scelta, con ciò che serve a ritrovarla o rigenerarla."""

    # Relativo alla cartella del progetto.
    file: str
    seed: int
    # Chiave di cache del motore di generazione.
    key: str
    date: datetime


class Entry(SchemaModel):
    """Scelte e nota di un elemento; in pick-one c'è al massimo una scelta."""

    chosen: list[Choice] = []
    note: str = ""


class _Registry(RootModel[dict[str, Entry]]):
    """Contenuto di selections.yaml: id dell'elemento → scelte."""


def load_selections(root: Path) -> dict[str, Entry]:
    """Legge il registro del progetto; vuoto se non esiste ancora, ProjectError se non è valido."""
    path = root / "selections.yaml"
    if not path.exists():
        return {}
    errors: list[str] = []
    registry, _ = load_yaml(path, _Registry, errors)
    if registry is None:
        raise ProjectError(errors)
    return registry.root


def _save(root: Path, selections: dict[str, Entry]) -> None:
    """Scrive il registro in ordine di id, così i diff mostrano solo ciò che è cambiato."""
    data = {
        id_: entry.model_dump(mode="json", exclude_defaults=True)
        for id_, entry in sorted(selections.items())
        if entry.chosen or entry.note
    }
    yaml = YAML(typ="safe")
    yaml.default_flow_style = False
    yaml.sort_base_mapping_type_on_output = False
    yaml.width = 4096  # non spezza i percorsi lunghi
    # Scrittura in due passi: un'interruzione a metà non perde le scelte già fatte.
    tmp = root / "selections.yaml.tmp"
    with tmp.open("w", encoding="utf-8") as f:
        f.write("# Scritto da `manga review` e `manga select`: i commenti aggiunti a mano vanno persi.\n")
        yaml.dump(data, f)
    tmp.replace(root / "selections.yaml")


def choose(root: Path, element: Element, files: list[str], keep_missing: bool = False) -> None:
    """Registra files come scelte dell'elemento, al posto delle precedenti; vuoto toglie la scelta.

    keep_missing conserva le scelte precedenti la cui immagine non è su disco.
    """
    if element.mode == "pick-one" and len(files) > 1:
        raise ValueError(f"{element.id}: si può scegliere una sola variante")
    unknown = set(files) - {v.file for v in element.variants}
    if unknown:
        raise ValueError(f"{element.id}: varianti inesistenti: {', '.join(sorted(unknown))}")
    selections = load_selections(root)
    entry = selections.setdefault(element.id, Entry())
    # Chi era già scelto conserva la sua data.
    previous = {c.key: c for c in entry.chosen}
    now = datetime.now().astimezone().replace(microsecond=0)
    keys = {v.key for v in element.variants}
    missing = [c for c in entry.chosen if keep_missing and c.key not in keys]
    entry.chosen = missing + [
        previous.get(v.key)
        or Choice(file=f"build/{element.id}/{v.file}", seed=v.seed, key=v.key, date=now)
        for v in element.variants
        if v.file in files
    ]
    _save(root, selections)


def set_chosen(root: Path, element: Element, file: str, chosen: bool) -> None:
    """Sceglie una variante o le toglie la scelta, partendo dal registro attuale.

    Le altre scelte restano, tranne quando in pick-one se ne sceglie una nuova. Restano anche
    quelle senza immagine: build/ non è versionata e il loro seed si trova solo nel registro.
    """
    keys = {c.key for c in load_selections(root).get(element.id, Entry()).chosen}
    keep = element.mode == "pick-many" or not chosen
    files = {v.file for v in element.variants if v.key in keys} if keep else set()
    if chosen:
        files.add(file)
    else:
        files.discard(file)
    choose(root, element, list(files), keep_missing=keep)


def annotate(root: Path, element: Element, note: str) -> None:
    """Registra la nota dell'elemento; vuota la toglie."""
    selections = load_selections(root)
    selections.setdefault(element.id, Entry()).note = note
    _save(root, selections)
