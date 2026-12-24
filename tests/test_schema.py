"""Test dei singoli schemi YAML: valori validi, non validi e default."""

import pytest
from pydantic import ValidationError

from manga.schema.character import Character
from manga.schema.layout import Layout
from manga.schema.location import Location
from manga.schema.page import Page
from manga.schema.project import PageFormat, Project
from manga.schema.prop import Prop

# --- project.yaml ----------------------------------------------------------------


def test_project_defaults():
    """Con il solo titolo valgono i default del piano: bw, rtl, B6 600 dpi, 4 varianti."""
    p = Project.model_validate({"title": "Prova"})
    assert p.style == "bw" and p.reading_direction == "rtl"
    assert (p.page.width_mm, p.page.height_mm, p.page.dpi) == (128, 182, 600)
    assert p.variants == 4 and p.auto_review is False
    assert p.checkpoint == "noobai-xl-1.1"
    assert set(p.fonts.model_dump()) == {"speech", "thought", "shout", "narration"}


def test_numbers_accepted_as_text():
    """Un numero in un campo di testo (titolo, battuta) diventa testo invece di un errore."""
    assert Project.model_validate({"title": 1984}).title == "1984"
    panel = {**PANEL, "dialogues": [{"speaker": "aiko", "text": 100}]}
    page = Page.model_validate({"layout": "splash", "panels": [panel]})
    assert page.panels[0].dialogues[0].text == "100"


def test_project_color_not_supported():
    """`color` è previsto dallo schema ma rifiutato finché non è supportato."""
    with pytest.raises(ValidationError, match="non ancora supportato"):
        Project.model_validate({"title": "Prova", "style": "color"})


@pytest.mark.parametrize(
    "data",
    [
        {},  # titolo mancante
        {"title": "P", "reading_direction": "ttb"},
        {"title": "P", "variants": 0},
        {"title": "P", "titolo": "refuso"},  # campo sconosciuto
    ],
)
def test_project_invalid(data):
    """Campi mancanti, valori fuori elenco e campi sconosciuti sono errori."""
    with pytest.raises(ValidationError):
        Project.model_validate(data)


@pytest.mark.parametrize("page", [{"margin_mm": 64}, {"margin_mm": -1}, {"border_mm": -1}])
def test_page_format_invalid(page):
    """Margini che non lasciano spazio alle vignette e misure negative sono errori."""
    with pytest.raises(ValidationError):
        PageFormat.model_validate(page)


def test_page_format_size_px():
    """B6 a 600 dpi: 128×182 mm → 3024×4299 px."""
    assert PageFormat().size_px() == (3024, 4299)


# --- personaggi e oggetti ------------------------------------------------------------

CHARACTER = {
    "id": "aiko",
    "name": "Aiko",
    "appearance": ["1girl", "black hair", "blue eyes"],
    "outfits": {"scuola": ["school uniform"], "casa": ["hoodie"]},
    "marks": ["mole under eye"],
    "negative": ["glasses"],
    "lora": {"name": "aiko", "version": 2, "trigger": "aiko", "weight": 0.8},
    "canonical_image": "build/characters/aiko/selected/canonical.png",
}


def test_character_full():
    """Una scheda completa si carica con tutti i campi."""
    c = Character.model_validate(CHARACTER)
    assert c.outfits["scuola"] == ["school uniform"] and c.lora.version == 2


def test_character_minimal():
    """Senza LoRA (non ancora addestrata) e senza outfit la scheda è valida."""
    c = Character.model_validate({"id": "aiko", "name": "Aiko", "appearance": ["1girl"]})
    assert c.lora is None and c.outfits == {} and c.canonical_image is None


@pytest.mark.parametrize(
    "change",
    [
        {"id": "Aiko Rossi"},  # maiuscole e spazi: l'id diventa trigger e nome di file
        {"appearance": []},  # senza aspetto il personaggio non è riproducibile
        {"lora": {"name": "aiko", "version": 0, "trigger": "aiko"}},
        {"capelli": ["black"]},
    ],
)
def test_character_invalid(change):
    """Id non validi, aspetto vuoto, versioni LoRA < 1 e campi sconosciuti sono errori."""
    with pytest.raises(ValidationError):
        Character.model_validate({**CHARACTER, **change})


def test_prop_has_no_outfits():
    """L'oggetto è come il personaggio ma senza abiti."""
    data = {"id": "spada", "name": "Spada", "appearance": ["katana"]}
    assert Prop.model_validate(data).appearance == ["katana"]
    with pytest.raises(ValidationError):
        Prop.model_validate({**data, "outfits": {"x": ["y"]}})


# --- luoghi --------------------------------------------------------------------------


def test_location():
    """Il luogo ha tag e, facoltative, immagini di riferimento."""
    loc = Location.model_validate({"id": "aula", "name": "Aula", "tags": ["classroom"]})
    assert loc.references == []
    with pytest.raises(ValidationError):
        Location.model_validate({"id": "aula", "name": "Aula", "tags": []})


# --- layout --------------------------------------------------------------------------


def test_layout_cell_size_px():
    """Il formato della vignetta si ricava dal riquadro che contiene la cella."""
    layout = Layout.model_validate(
        {"cells": [{"polygon": [[0.0, 0.0], [0.5, 0.0], [0.5, 0.25], [0.0, 0.25]]}]}
    )
    assert layout.cells[0].size_px(PageFormat()) == (1512, 1075)


def test_layout_with_margin():
    """Il margine del progetto sostituisce quello del template; senza, il template resta com'è."""
    cells = [{"polygon": [[0.1, 0.2], [0.9, 0.2], [0.9, 0.4]]}, {"polygon": [[0.1, 0.5], [0.9, 0.5], [0.9, 0.8]]}]
    layout = Layout.model_validate({"cells": cells})
    assert layout.with_margin(PageFormat()) == layout
    moved = layout.with_margin(PageFormat(width_mm=100, height_mm=200, margin_mm=0))
    assert moved.cells[0].polygon == [(0, 0), (1, 0), (1, pytest.approx(1 / 3))]
    moved = layout.with_margin(PageFormat(width_mm=100, height_mm=200, margin_mm=20))
    assert moved.cells[1].polygon[2] == pytest.approx((0.8, 0.9))


def test_layout_oblique_cell_size_px():
    """Con un bordo obliquo conta il riquadro esterno della cella."""
    layout = Layout.model_validate(
        {"cells": [{"polygon": [[0.1, 0.1], [0.6, 0.1], [0.6, 0.3], [0.1, 0.4]]}]}
    )
    assert layout.cells[0].size_px(PageFormat()) == (1512, 1290)


@pytest.mark.parametrize(
    "cells",
    [
        [],  # nessuna cella
        [{"polygon": [[0, 0], [1, 0]]}],  # meno di 3 punti
        [{"polygon": [[0, 0], [1.2, 0], [1, 1]]}],  # fuori dalla pagina
    ],
)
def test_layout_invalid(cells):
    """Layout senza celle, poligoni degeneri o fuori pagina sono errori."""
    with pytest.raises(ValidationError):
        Layout.model_validate({"cells": cells})


# --- pagine --------------------------------------------------------------------------

PANEL = {
    "cell": 1,
    "shot": "medium",
    "characters": [{"id": "aiko", "outfit": "scuola", "expression": "smile", "pose": "standing"}],
    "dialogues": [{"speaker": "aiko", "text": "Ciao!"}],
}


def test_page_defaults():
    """Angolo, posizione e tipo di battuta hanno default; seed e anchor sono facoltativi."""
    page = Page.model_validate({"layout": "splash", "panels": [PANEL]})
    panel = page.panels[0]
    assert panel.angle == "eye-level" and panel.seed is None
    assert panel.characters[0].position == "center"
    assert panel.dialogues[0].type == "speech" and panel.dialogues[0].anchor is None


def test_narration_without_speaker():
    """La narrazione non ha chi parla."""
    panel = {**PANEL, "dialogues": [{"type": "narration", "text": "Intanto..."}]}
    Page.model_validate({"layout": "splash", "panels": [panel]})


@pytest.mark.parametrize(
    "change",
    [
        {"shot": "primo piano"},  # fuori elenco
        {"angle": "diagonale"},
        {"seed": -1},
        {"dialogues": [{"text": "Chi parla?"}]},  # speech senza speaker
        {"dialogues": [{"speaker": "aiko", "text": "x", "anchor": "middle"}]},
        {"characters": [{"id": "aiko", "position": "up"}]},
    ],
)
def test_page_invalid(change):
    """Valori fuori elenco, seed negativi e battute senza chi parla sono errori."""
    with pytest.raises(ValidationError):
        Page.model_validate({"layout": "splash", "panels": [{**PANEL, **change}]})
