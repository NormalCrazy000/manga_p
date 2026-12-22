"""Test di varianti, review.json e registro delle scelte (selections.yaml)."""

import json

import pytest

from conftest import write_variant
from manga.project import ProjectError
from manga.review.variants import find_element, list_elements
from manga.selections import annotate, choose, load_selections, set_chosen


# --- varianti ----------------------------------------------------------------------


def test_list_elements(root):
    """Elementi in ordine naturale con la loro modalità; varianti numerate in ordine di generazione."""
    elements = list_elements(root)
    assert [(e.id, e.mode) for e in elements] == [
        ("panels/p001/2", "pick-one"),
        ("panels/p001/10", "pick-one"),
        ("characters/aiko/dataset", "pick-many"),
    ]
    assert [(v.file, v.seed, v.key) for v in elements[0].variants] == [("bbb.png", 10, "bbb"), ("aaa.png", 11, "aaa")]


def test_list_elements_target(root):
    """target sceglie un elemento o tutti quelli sotto di esso, non chi ha solo lo stesso inizio."""
    assert [e.id for e in list_elements(root, "panels/p001")] == ["panels/p001/2", "panels/p001/10"]
    assert [e.id for e in list_elements(root, "panels/p001/2")] == ["panels/p001/2"]
    assert list_elements(root, "panels/p001/1") == []


def test_incomplete_and_other_folders_ignored(root):
    """Immagini senza metadati (o con metadati scritti a metà) e la cartella selected non si mostrano."""
    folder = root / "build/panels/p001/10"
    (folder / "zzz.png").write_bytes(b"x")
    (folder / "yyy.png").write_bytes(b"x")
    (folder / "yyy.json").write_text('{"key": ')
    write_variant(root / "build/characters/aiko/selected", "d1", 1)
    assert len(find_element(root, "panels/p001/10").variants) == 1
    assert "characters/aiko/selected" not in [e.id for e in list_elements(root)]


@pytest.mark.parametrize("element", ["panels/p009/1", "panels/p001", "../fuori"])
def test_find_element_unknown(root, element):
    """Un elemento senza varianti è un errore che lo nomina."""
    with pytest.raises(ValueError, match=element):
        find_element(root, element)


def test_review_json(root):
    """Le varianti scartate restano nell'elenco, con il motivo; campi in più (checks) non danno errore."""
    (root / "build/panels/p001/2/review.json").write_text(
        json.dumps({"bbb.png": {"discarded": True, "reason": "sei dita", "checks": {}}, "aaa.png": {"discarded": False}})
    )
    first, second = find_element(root, "panels/p001/2").variants
    assert (first.discarded, first.reason) == (True, "sei dita")
    assert (second.discarded, second.reason) == (False, "")


@pytest.mark.parametrize("text", ["{", "[]", '{"bbb.png": {"reason": "manca discarded"}}'])
def test_review_json_invalid(root, text):
    """Un review.json non valido è un errore che nomina il file."""
    (root / "build/panels/p001/2/review.json").write_text(text)
    with pytest.raises(ValueError, match="review.json"):
        list_elements(root)


# --- registro ----------------------------------------------------------------------


def test_missing_registry_is_empty(root):
    """Prima della prima scelta il file non esiste."""
    assert load_selections(root) == {}


def test_choose_one(root):
    """La scelta registra file, seed, chiave e data; una nuova scelta sostituisce la precedente."""
    element = find_element(root, "panels/p001/2")
    choose(root, element, ["bbb.png"])
    choose(root, element, ["aaa.png"])
    (choice,) = load_selections(root)["panels/p001/2"].chosen
    assert (choice.file, choice.seed, choice.key) == ("build/panels/p001/2/aaa.png", 11, "aaa")
    assert choice.date.tzinfo is not None


def test_choose_many_keeps_dates(root):
    """In pick-many l'elenco è sostituito, ma chi era già scelto conserva la sua data."""
    element = find_element(root, "characters/aiko/dataset")
    choose(root, element, ["d1.png"])
    path = root / "selections.yaml"
    date = load_selections(root)[element.id].chosen[0].date
    path.write_text(path.read_text().replace(str(date.year), "2001", 1))
    choose(root, element, ["d3.png", "d1.png"])
    chosen = load_selections(root)[element.id].chosen
    # Nell'ordine delle varianti, non dei clic: diff leggibili.
    assert [c.key for c in chosen] == ["d1", "d3"]
    assert chosen[0].date.year == 2001 and chosen[1].date.year == date.year


def test_choose_invalid(root):
    """Più file in pick-one o un file inesistente: errore, e il registro non cambia."""
    element = find_element(root, "panels/p001/2")
    with pytest.raises(ValueError, match="una sola"):
        choose(root, element, ["aaa.png", "bbb.png"])
    with pytest.raises(ValueError, match="nope.png"):
        choose(root, element, ["nope.png"])
    assert not (root / "selections.yaml").exists()


def test_set_chosen_one(root):
    """In pick-one scegliere sostituisce, togliere svuota."""
    element = find_element(root, "panels/p001/2")
    for file in ("bbb.png", "aaa.png"):
        set_chosen(root, element, file, True)
        assert [c.key for c in load_selections(root)[element.id].chosen] == [file.removesuffix(".png")]
    set_chosen(root, element, "aaa.png", False)
    assert load_selections(root) == {}


def test_unchoose_one_keeps_another_choice(root):
    """Togliere una variante che nel frattempo non è più la scelta non cancella quella attuale."""
    element = find_element(root, "panels/p001/2")
    choose(root, element, ["bbb.png"])
    set_chosen(root, element, "aaa.png", False)
    assert [c.key for c in load_selections(root)[element.id].chosen] == ["bbb"]


def test_set_chosen_keeps_missing_images(root):
    """build/ non è versionata: una scelta la cui immagine manca resta nel registro, col suo seed."""
    element = find_element(root, "characters/aiko/dataset")
    choose(root, element, ["d1.png", "d2.png"])
    (element.folder / "d1.png").unlink()
    element = find_element(root, element.id)
    set_chosen(root, element, "d3.png", True)
    assert [(c.key, c.seed) for c in load_selections(root)[element.id].chosen] == [("d1", 1), ("d2", 2), ("d3", 3)]
    set_chosen(root, element, "d2.png", False)
    assert [c.key for c in load_selections(root)[element.id].chosen] == ["d1", "d3"]
    # `manga select` invece elenca tutte le scelte: ciò che non nomina si toglie.
    choose(root, element, ["d2.png"])
    assert [c.key for c in load_selections(root)[element.id].chosen] == ["d2"]


def test_annotate(root):
    """La nota sopravvive alle scelte e viceversa; un elemento senza nulla sparisce dal registro."""
    element = find_element(root, "panels/p001/2")
    note = "più luce: \"sì\"\n# rifare gli occhi"
    annotate(root, element, note)
    choose(root, element, ["aaa.png"])
    entry = load_selections(root)[element.id]
    assert entry.note == note and len(entry.chosen) == 1
    choose(root, element, [])
    assert load_selections(root)[element.id].note == note
    annotate(root, element, "")
    assert load_selections(root) == {}


def test_registry_invalid(root):
    """Un registro modificato a mano male è un errore con file e riga, e non viene sovrascritto."""
    text = "panels/p001/2:\n  chosenn: []\n"
    (root / "selections.yaml").write_text(text)
    with pytest.raises(ProjectError, match="selections.yaml:2"):
        choose(root, find_element(root, "panels/p001/2"), ["aaa.png"])
    assert (root / "selections.yaml").read_text() == text
