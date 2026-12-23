"""Test dell'auto-review: riepilogo per Claude, controllo e salvataggio di review.json."""

import json
import shutil
from pathlib import Path

import pytest

from conftest import write_variant
from manga.review.autoreview import prepare, write_review
from manga.review.server import ReviewServer

REPO = Path(__file__).resolve().parent.parent
LAYOUTS = REPO / "assets/layouts"
OK = {"traits": True, "anatomy": True, "characters": True, "color": True, "text": True}
GOOD = {"discarded": False, "checks": OK}
BAD = {"discarded": True, "reason": "sei dita", "checks": OK | {"anatomy": False}}


@pytest.fixture
def project(tmp_path):
    """Progetto di esempio con due varianti della vignetta 1 di p001 e un'immagine del dataset di Aiko."""
    root = tmp_path / "esempio"
    shutil.copytree(REPO / "projects/esempio", root, ignore=shutil.ignore_patterns("build", "selections.yaml"))
    write_variant(root / "build/panels/p001/1", "aaa", 1)
    write_variant(root / "build/panels/p001/1", "bbb", 2)
    write_variant(root / "build/characters/aiko/dataset", "d1", 1)
    return root


# --- riepilogo ---------------------------------------------------------------------


def test_prepare_page(project):
    """Per ogni vignetta generata: cosa ci si aspetta, dalle schede, e le immagini da guardare."""
    (element,) = prepare(project, "p001", LAYOUTS)
    assert element["element"] == "panels/p001/1"
    expected = element["expected"]
    assert (expected["style"], expected["shot"], expected["angle"]) == ("bw", "wide", "from-above")
    (aiko,) = expected["characters"]
    assert "black hair" in aiko["appearance"] and aiko["marks"] == ["small scar on cheek"]
    assert aiko["outfit"] == ["kendogi", "hakama"] and aiko["pose"] == "kendo stance"
    assert "bamboo sword" in expected["props"][0]["appearance"] and "dojo" in expected["location"]
    assert [(v["n"], v["file"]) for v in element["variants"]] == [(1, "aaa.png"), (2, "bbb.png")]
    # Percorsi assoluti: Claude apre le immagini con i suoi strumenti.
    assert all(Path(v["path"]).is_absolute() and Path(v["path"]).is_file() for v in element["variants"])


def test_prepare_canonical(project):
    """Il ritratto canonico si indica solo se è su disco: build/ non è versionata."""
    sheet = project / "characters/aiko.yaml"
    sheet.write_text(sheet.read_text() + "canonical_image: build/characters/aiko/selected/canonical.png\n")
    assert prepare(project, "p001", LAYOUTS)[0]["expected"]["characters"][0]["canonical_image"] is None
    image = project / "build/characters/aiko/selected/canonical.png"
    image.parent.mkdir()
    image.write_bytes(b"png")
    found = prepare(project, "p001", LAYOUTS)[0]["expected"]["characters"][0]["canonical_image"]
    assert found == str(image.resolve())


def test_prepare_dataset(project):
    """Nel dataset abiti e inquadratura cambiano a ogni immagine: li dice il suo prompt."""
    (element,) = prepare(project, "characters/aiko/dataset", LAYOUTS)
    assert element["expected"]["style"] == "color"
    assert "black hair" in element["expected"]["characters"][0]["appearance"]
    assert element["variants"][0]["prompt"] == "x"


def test_prepare_prop_dataset(project):
    """Anche il dataset di un oggetto, dove non devono esserci personaggi."""
    write_variant(project / "build/props/shinai/dataset", "s1", 1)
    (element,) = prepare(project, "props/shinai/dataset", LAYOUTS)
    assert element["expected"]["characters"] == []
    assert "bamboo sword" in element["expected"]["props"][0]["appearance"]


def test_prepare_skips_reviewed(project):
    """Le varianti già controllate non si riguardano: restano quelle aggiunte dopo."""
    write_review(project, "panels/p001/1", json.dumps({"aaa.png": GOOD}))
    (element,) = prepare(project, "p001", LAYOUTS)
    assert [(v["n"], v["file"]) for v in element["variants"]] == [(2, "bbb.png")]
    write_review(project, "panels/p001/1", json.dumps({"bbb.png": GOOD}))
    assert prepare(project, "p001", LAYOUTS) == []


@pytest.mark.parametrize(
    "target, message",
    [("p009", "p009"), ("p002", "nessuna variante"), ("characters/aiko/candidates", "dataset"), ("characters/ren/dataset", "nessuna variante")],
)  # fmt: skip
def test_prepare_errors(project, target, message):
    """Pagina inesistente, niente di generato o elemento che l'auto-review non controlla."""
    with pytest.raises(ValueError, match=message):
        prepare(project, target, LAYOUTS)


# --- review.json -------------------------------------------------------------------


def test_write_review(project):
    """Gli esiti si aggiungono a quelli già salvati e sostituiscono quelli della stessa immagine."""
    assert write_review(project, "panels/p001/1", json.dumps({"aaa.png": GOOD})) == (0, 2)
    assert write_review(project, "panels/p001/1", json.dumps({"aaa.png": BAD, "bbb.png": BAD})) == (2, 2)
    saved = json.loads((project / "build/panels/p001/1/review.json").read_text())
    assert saved["aaa.png"] == BAD and set(saved) == {"aaa.png", "bbb.png"}


@pytest.mark.parametrize(
    "verdict, message",
    [
        ({"discarded": True, "checks": OK | {"text": False}}, "reason"),
        ({"discarded": True, "reason": "brutta", "checks": OK}, "checks"),
        ({"discarded": False, "checks": OK | {"text": False}}, "checks"),
        ({"discarded": False}, "checks"),
        ({"discarded": False, "checks": {"text": True}}, "traits"),
        (GOOD | {"voto": 3}, "voto"),
    ],
)
def test_write_review_invalid(project, verdict, message):
    """Scarto senza motivo, esito che contraddice i controlli, campi mancanti o in più: non si salva nulla."""
    with pytest.raises(ValueError, match=message):
        write_review(project, "panels/p001/1", json.dumps({"aaa.png": verdict}))
    assert not (project / "build/panels/p001/1/review.json").exists()


def test_write_review_unknown(project):
    """Immagine o elemento inesistente, e testo che non è JSON."""
    with pytest.raises(ValueError, match="zzz.png"):
        write_review(project, "panels/p001/1", json.dumps({"zzz.png": GOOD}))
    with pytest.raises(ValueError, match="panels/p001/7"):
        write_review(project, "panels/p001/7", json.dumps({"aaa.png": GOOD}))
    with pytest.raises(ValueError, match="JSON"):
        write_review(project, "panels/p001/1", "{")


def test_review_page_shows_verdicts(project):
    """La pagina di scelta mostra lo scarto e il motivo scritti dall'auto-review."""
    write_review(project, "panels/p001/1", json.dumps({"aaa.png": BAD, "bbb.png": GOOD}))
    server = ReviewServer(project, "panels/p001", 4, None)
    server.server_close()
    variants = server.state()["elements"][0]["variants"]
    assert [(v["discarded"], v["reason"]) for v in variants] == [(True, "sei dita"), (False, "")]
