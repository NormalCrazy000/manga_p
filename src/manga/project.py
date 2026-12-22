"""Caricamento e validazione di un intero progetto manga (projects/<nome>/)."""

import shutil
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ValidationError
from ruamel.yaml import YAML, YAMLError
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from manga.schema.character import Character
from manga.schema.layout import Layout
from manga.schema.location import Location
from manga.schema.page import Page
from manga.schema.project import Project
from manga.schema.prop import Prop

# File copiati da `manga new`.
TEMPLATE = Path(__file__).parent / "templates/nuovo_progetto"


class ProjectError(Exception):
    """Il progetto non è valido; errors elenca ogni errore come "file:riga: campo: messaggio"."""

    def __init__(self, errors: list[str]):
        super().__init__("\n".join(errors))
        self.errors = errors


@dataclass
class MangaProject:
    """Progetto caricato e validato; schede e pagine indicizzate per id / nome file."""

    root: Path
    project: Project
    characters: dict[str, Character]
    props: dict[str, Prop]
    locations: dict[str, Location]
    pages: dict[str, Page]
    layouts: dict[str, Layout]


def _line(data, loc: tuple) -> int:
    """Riga (da 1) del campo loc nel YAML caricato; per un campo mancante, quella del nodo che lo contiene."""
    line, node = 0, data
    for key in loc:
        if isinstance(node, CommentedMap) and key in node:
            line = node.lc.key(key)[0]
        elif isinstance(node, CommentedSeq) and isinstance(key, int) and key < len(node):
            line = node.lc.item(key)[0]
        else:
            break
        node = node[key]
    return line + 1


def _error(path: Path, data, loc: tuple, msg: str) -> str:
    """Formatta un errore come "file:riga: campo: messaggio"."""
    field = ".".join(map(str, loc)) or "(file)"
    return f"{path}:{_line(data, loc)}: {field}: {msg}"


def load_yaml[M: BaseModel](path: Path, model: type[M], errors: list[str]) -> tuple[M | None, object]:
    """Legge un file YAML e lo valida; restituisce (modello o None, dati grezzi) e accoda gli errori."""
    try:
        # Caricamento round-trip: conserva i numeri di riga per i messaggi d'errore.
        data = YAML().load(path)
    except YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f"{path}:{mark.line + 1}" if mark else str(path)
        errors.append(f"{where}: sintassi YAML: {getattr(e, 'problem', None) or e}")
        return None, None
    try:
        return model.model_validate(data), data
    except ValidationError as e:
        errors.extend(_error(path, data, err["loc"], err["msg"]) for err in e.errors())
        return None, data


def _load_sheets[M: Character | Prop | Location](
    folder: Path, model: type[M], errors: list[str]
) -> tuple[dict[str, M], set[str]]:
    """Carica le schede di una cartella; restituisce le valide per id e gli id di tutti i file.

    Gli id di tutti i file, anche quelli con errori, servono a non segnalare
    come "inesistente" una scheda che esiste ma ha un errore già riportato.
    """
    sheets: dict[str, M] = {}
    paths = sorted(folder.glob("*.yaml"))
    for path in paths:
        sheet, data = load_yaml(path, model, errors)
        if sheet is None:
            continue
        if sheet.id != path.stem:
            errors.append(_error(path, data, ("id",), f"{sheet.id} diverso dal nome del file ({path.stem})"))
            continue
        sheets[sheet.id] = sheet
    return sheets, {p.stem for p in paths}


def load_layouts(layouts_dir: Path, errors: list[str]) -> tuple[dict[str, Layout], set[str]]:
    """Carica i template di layout; restituisce i validi per nome e i nomi di tutti i file."""
    layouts = {}
    paths = sorted(layouts_dir.glob("*.yaml"))
    for path in paths:
        layout, _ = load_yaml(path, Layout, errors)
        if layout is not None:
            layouts[path.stem] = layout
    return layouts, {p.stem for p in paths}


def _check_page(
    path: Path,
    data,
    page: Page,
    characters: dict[str, Character],
    ids: dict[str, set[str]],
    layouts: dict[str, Layout],
    errors: list[str],
) -> None:
    """Verifica che i riferimenti della pagina (layout, celle, schede, outfit) esistano."""

    def err(loc: tuple, msg: str) -> None:
        errors.append(_error(path, data, loc, msg))

    if page.layout not in ids["layouts"]:
        err(("layout",), f"layout {page.layout} inesistente in assets/layouts")
    elif page.layout in layouts:
        # Ogni cella del layout deve avere esattamente una vignetta: niente riquadri vuoti per dimenticanza.
        n = len(layouts[page.layout].cells)
        seen: Counter[int] = Counter()
        for i, panel in enumerate(page.panels):
            seen[panel.cell] += 1
            if panel.cell > n:
                err(("panels", i, "cell"), f"cella {panel.cell} inesistente: il layout {page.layout} ne ha {n}")
            elif seen[panel.cell] == 2:
                err(("panels", i, "cell"), f"cella {panel.cell} usata da due vignette")
        for cell in range(1, n + 1):
            if cell not in seen:
                err(("layout",), f"cella {cell} senza vignetta")

    for i, panel in enumerate(page.panels):
        for j, pc in enumerate(panel.characters):
            loc = ("panels", i, "characters", j)
            if pc.id not in ids["characters"]:
                err((*loc, "id"), f"personaggio {pc.id} inesistente")
                continue
            if pc.id not in characters:
                continue  # scheda presente ma con errori, già segnalati
            outfits = characters[pc.id].outfits
            # Se la scheda ha outfit la vignetta deve dire quale: nessuna scelta implicita.
            if outfits and pc.outfit is None:
                err(loc, f"outfit obbligatorio per {pc.id} (uno tra: {', '.join(outfits)})")
            elif outfits and pc.outfit not in outfits:
                err((*loc, "outfit"), f"outfit {pc.outfit} inesistente per {pc.id}")
            elif not outfits and pc.outfit is not None:
                err((*loc, "outfit"), f"{pc.id} non ha outfit nella scheda")
        for k, prop in enumerate(panel.props):
            if prop not in ids["props"]:
                err(("panels", i, "props", k), f"oggetto {prop} inesistente")
        if panel.location is not None and panel.location not in ids["locations"]:
            err(("panels", i, "location"), f"luogo {panel.location} inesistente")
        for k, d in enumerate(panel.dialogues):
            if d.speaker is not None and d.speaker not in ids["characters"]:
                err(("panels", i, "dialogues", k, "speaker"), f"personaggio {d.speaker} inesistente")


def load_project(root: Path, layouts_dir: Path) -> MangaProject:
    """Carica e valida tutto il progetto in root; solleva ProjectError con tutti gli errori trovati."""
    if not layouts_dir.is_dir():
        # Altrimenti ogni pagina segnalerebbe "layout inesistente", nascondendo la causa vera.
        raise ProjectError([f"{layouts_dir} non trovata: lancia manga dalla radice del repo"])
    errors: list[str] = []
    project_file = root / "project.yaml"
    project = None
    if project_file.exists():
        project, _ = load_yaml(project_file, Project, errors)
    else:
        errors.append(f"{project_file}: file mancante")
    characters, character_ids = _load_sheets(root / "characters", Character, errors)
    props, prop_ids = _load_sheets(root / "props", Prop, errors)
    locations, location_ids = _load_sheets(root / "locations", Location, errors)
    layouts, layout_ids = load_layouts(layouts_dir, errors)
    ids = {
        "characters": character_ids,
        "props": prop_ids,
        "locations": location_ids,
        "layouts": layout_ids,
    }
    pages = {}
    for path in sorted((root / "pages").glob("*.yaml")):
        page, data = load_yaml(path, Page, errors)
        if page is not None:
            _check_page(path, data, page, characters, ids, layouts, errors)
            pages[path.stem] = page
    if errors:
        raise ProjectError(errors)
    return MangaProject(root, project, characters, props, locations, pages, layouts)


def new_project(root: Path) -> None:
    """Crea un progetto con i file di esempio commentati; non sovrascrive mai una cartella esistente."""
    if root.exists():
        raise FileExistsError(f"{root} esiste già")
    shutil.copytree(TEMPLATE, root)
    for folder in ("props", "locations"):
        (root / folder).mkdir()
