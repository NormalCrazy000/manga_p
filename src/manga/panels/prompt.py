"""Prompt di una vignetta, composto dalle schede in ordine fisso."""

from collections import Counter
from dataclasses import dataclass

from manga.characters.sheet import NEGATIVE, QUALITY
from manga.project import MangaProject
from manga.schema.page import Panel, PanelCharacter
from manga.schema.prop import Prop
from manga.training.caption import COUNT

SHOTS = {
    "close-up": ["close-up"],
    "medium": ["upper body"],
    "wide": ["wide shot"],
    "full-body": ["full body"],
    # Danbooru non ha un tag per questa inquadratura: "over shoulder" è un oggetto portato in spalla.
    "over-shoulder": ["upper body", "from behind"],
}
# Con più personaggi "from behind" li girerebbe tutti di spalle.
FACING = ["upper body", "facing another"]
# eye-level è l'inquadratura normale: non serve un tag.
ANGLES = {"eye-level": [], "from-above": ["from above"], "from-below": ["from below"], "dutch": ["dutch angle"]}

# Il dataset è a colori, le vignette no; i balloon li disegna l'impaginazione.
PANEL_NEGATIVE = [t for t in NEGATIVE if t not in ("monochrome", "greyscale")] + ["speech bubble"]


@dataclass
class PanelPrompts:
    """Prompt della vignetta; con più personaggi, anche (positivo, negativo) di ciascuno, nell'ordine della pagina."""

    prompt: str
    negative: str
    characters: list[tuple[str, str]]


def _join(tags: list[str]) -> str:
    """Unisce i tag senza ripetizioni, tenendo la prima."""
    return ", ".join(dict.fromkeys(tags))


def _split(text: str) -> list[str]:
    """Tag di un campo di testo separato da virgole."""
    return [t.strip() for t in text.split(",") if t.strip()]


def _look(sheet: Prop) -> list[str]:
    """Trigger della LoRA, se approvata, e tratti fissi della scheda."""
    return ([sheet.lora.trigger] if sheet.lora else []) + sheet.appearance + sheet.marks


def _character(project: MangaProject, pc: PanelCharacter, poses: set[str]) -> list[str]:
    """Tag di un personaggio: aspetto, outfit, espressione e posa a testo libero."""
    sheet = project.characters[pc.id]
    tags = _look(sheet) + (sheet.outfits[pc.outfit] if pc.outfit else [])
    if pc.expression:
        tags += _split(pc.expression)
    # Una posa della libreria la dà lo scheletro: il suo nome non è un tag.
    if pc.pose and pc.pose not in poses:
        tags += _split(pc.pose)
    return tags


def _count(sheets: list[Prop]) -> list[str]:
    """Tag con il numero di personaggi: "1girl" e "1boy", "2girls", …"""
    kinds = Counter(t for s in sheets for t in s.appearance if COUNT.fullmatch(t) and t != "solo")
    # Danbooru si ferma a "6+girls".
    return [t if n == 1 else f"{'6+' if n > 5 else n}{t.removeprefix('1')}s" for t, n in kinds.items()]


def panel_prompts(project: MangaProject, panel: Panel, poses: set[str]) -> PanelPrompts:
    """Compone i prompt della vignetta; poses sono i nomi della libreria di pose.

    I tag dello stile bianco e nero li aggiunge in testa il motore.
    """
    many = len(panel.characters) > 1
    shot = FACING if many and panel.shot == "over-shoulder" else SHOTS[panel.shot]
    frame = QUALITY + shot + ANGLES[panel.angle]
    props = [project.props[p] for p in panel.props]
    # Ciò che vale per tutta la vignetta, quindi anche per ogni regione.
    scene = (project.locations[panel.location].tags if panel.location else []) + _split(panel.prompt_extra)
    objects = [t for p in props for t in _look(p)]
    negative = PANEL_NEGATIVE + [t for p in props for t in p.negative] + _split(panel.negative_extra)
    sheets = [project.characters[pc.id] for pc in panel.characters]
    looks = [_character(project, pc, poses) for pc in panel.characters]
    if many:
        # Il tag "solo" di una scheda qui sarebbe falso.
        looks = [[t for t in look if t != "solo"] for look in looks]
        # Gli oggetti stanno solo nel prompt comune: ripeterli li darebbe in mano a tutti.
        return PanelPrompts(
            _join(frame + _count(sheets) + objects + scene),
            _join(negative),
            [(_join(frame + look + scene), _join(negative + s.negative)) for look, s in zip(looks, sheets)],
        )
    who = ["solo", *looks[0]] if looks else ["no humans"]
    return PanelPrompts(
        _join(frame + who + objects + scene), _join(negative + [t for s in sheets for t in s.negative]), []
    )
