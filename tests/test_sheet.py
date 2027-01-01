"""Test del model sheet: piano delle inquadrature, canonico, scelte del dataset e libreria di pose."""

import json
import struct
from pathlib import Path

import pytest

from conftest import write_variant
from manga.characters.sheet import (
    DATASET_SIZE,
    candidate_requests,
    dataset_requests,
    fix_canonical,
    load_sheet,
    select_dataset,
)
from manga.generate import derive_seed
from manga.project import ProjectError
from manga.review.variants import find_element
from manga.selections import choose

POSES = Path(__file__).resolve().parent.parent / "assets/poses"
CANONICAL = Path("selected/canonical.png")

AIKO = """\
# Scheda di Aiko
id: aiko
name: Aiko
appearance: [1girl, black hair]  # tratti fissi
outfits:
  scuola: [school uniform]
  kendo: [hakama]
marks: [scar on cheek]
negative: [glasses]
"""
SHINAI = "id: shinai\nname: Shinai\nappearance: [shinai, bamboo sword]\n"


@pytest.fixture
def project(tmp_path):
    """Progetto con un personaggio (due outfit) e un oggetto."""
    for folder, id_, text in (("characters", "aiko", AIKO), ("props", "shinai", SHINAI)):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / f"{id_}.yaml").write_text(text)
    return tmp_path


def pick(root, element_id, *files):
    """Sceglie delle varianti, come fa l'utente nella pagina."""
    choose(root, find_element(root, element_id), list(files))


# --- scheda ------------------------------------------------------------------------


def test_load_sheet(project):
    """L'id si cerca tra i personaggi e tra gli oggetti."""
    assert load_sheet(project, "aiko").element == "characters/aiko"
    assert load_sheet(project, "shinai").element == "props/shinai"


def test_load_sheet_errors(project):
    """Id non valido, inesistente, ambiguo o diverso dal nome del file: errore leggibile."""
    with pytest.raises(ValueError, match="id non valido"):
        load_sheet(project, "../aiko")
    with pytest.raises(ValueError, match="ren"):
        load_sheet(project, "ren")
    (project / "props/aiko.yaml").write_text(SHINAI)
    with pytest.raises(ValueError, match="sia"):
        load_sheet(project, "aiko")
    (project / "props/ren.yaml").write_text(SHINAI)
    with pytest.raises(ProjectError, match="nome del file"):
        load_sheet(project, "ren")


# --- piano delle inquadrature ------------------------------------------------------


def test_candidates_character(project):
    """12 ritratti a colori su sfondo bianco, che differiscono solo per il seed."""
    requests = candidate_requests("prova", load_sheet(project, "aiko"), "base")
    assert len(requests) == 12
    # Gli stessi seed di "Rigenera" nella pagina, che così prosegue la serie.
    assert [r.seed for r in requests] == [derive_seed("prova", "characters/aiko/candidates", 0, i) for i in range(12)]
    assert len({r.prompt for r in requests}) == 1
    r = requests[0]
    for tag in ("1girl", "black hair", "scar on cheek", "school uniform", "solo", "white background"):
        assert tag in r.prompt.split(", ")
    assert "hakama" not in r.prompt
    assert {"glasses", "monochrome"} <= set(r.negative.split(", "))
    assert r.style is None and r.checkpoint == "base" and r.ipadapter is None


def test_dataset_character(project):
    """40 immagini: tutte le viste, le 6 espressioni e le pose, guidate da canonico e scheletro."""
    requests = dataset_requests("prova", load_sheet(project, "aiko"), "base", CANONICAL, POSES)
    assert len(requests) == 40
    assert len({r.seed for r in requests}) == 40
    assert all(r.ipadapter.image == CANONICAL and r.controlnet.type == "openpose" for r in requests)
    assert all(r.style is None and "white background" in r.prompt for r in requests)
    poses = {r.controlnet.image.stem for r in requests}
    assert {
        "busto-fronte", "profilo-sx", "profilo-dx", "tre-quarti-sx", "tre-quarti-dx", "retro", "figura-intera",
    } <= poses  # fmt: skip
    for expression in ("expressionless", "happy", "angry", "sad", "surprised", "embarrassed"):
        assert sum(expression in r.prompt.split(", ") for r in requests) == 2


def test_dataset_noobai_reference_weight(project):
    """Il peso ridotto riguarda solo i personaggi con NoobAI-XL 1.1."""
    for subject, checkpoint, weight in [
        ("aiko", "noobai-xl-1.1", 0.2),
        ("shinai", "noobai-xl-1.1", 0.6),
        ("aiko", "base", 0.6),
    ]:
        requests = dataset_requests("prova", load_sheet(project, subject), checkpoint, CANONICAL, POSES)
        assert all(r.ipadapter.weight == weight for r in requests)


def test_dataset_footwear_only_in_full_body(project):
    """Le scarpe restano nelle figure intere anche dopo i primi piani dello stesso outfit."""
    sheet = load_sheet(project, "aiko")
    sheet.data.outfits = {"sera": ["denim jacket", "white sneakers", "black shoes"]}
    requests = dataset_requests("prova", sheet, "noobai-xl-1.1", CANONICAL, POSES)
    for request in requests:
        assert "denim jacket" in request.prompt
        for tag in ("white sneakers", "black shoes"):
            assert (tag in request.prompt) == ("full body" in request.prompt)


def test_dataset_alternates_outfits(project):
    """Ogni inquadratura compare con entrambi gli outfit, mai insieme."""
    requests = dataset_requests("prova", load_sheet(project, "aiko"), "base", CANONICAL, POSES)
    by_outfit = [
        {(r.prompt.replace(tag, ""), r.controlnet.image) for r in requests if tag in r.prompt}
        for tag in ("school uniform", "hakama")
    ]
    assert len(by_outfit[0]) == 20 and by_outfit[0] == by_outfit[1]


def test_prop_requests(project):
    """Un oggetto ha 12 candidati e 20 immagini da più angolazioni, senza persone né scheletri."""
    sheet = load_sheet(project, "shinai")
    candidates = candidate_requests("prova", sheet, "base")
    dataset = dataset_requests("prova", sheet, "base", CANONICAL, POSES)
    assert (len(candidates), len(dataset)) == (12, 20)
    assert all("no humans" in r.prompt and "solo" not in r.prompt for r in candidates + dataset)
    assert len({r.prompt for r in dataset}) == 10
    assert all(r.ipadapter.image == CANONICAL and r.controlnet is None for r in dataset)


# --- canonico ----------------------------------------------------------------------


def test_fix_canonical(project):
    """Il ritratto scelto va in selected/ e nella scheda, che conserva commenti e altri campi."""
    write_variant(project / "build/characters/aiko/candidates", "aaa", 1)
    pick(project, "characters/aiko/candidates", "aaa.png")
    path = fix_canonical(project, load_sheet(project, "aiko"))
    assert path == project / "build/characters/aiko/selected/canonical.png"
    assert path.read_bytes() == b"png-aaa"
    sheet_file = project / "characters/aiko.yaml"
    assert sheet_file.read_text() == AIKO + "canonical_image: build/characters/aiko/selected/canonical.png\n"
    assert load_sheet(project, "aiko").data.canonical_image == "build/characters/aiko/selected/canonical.png"


def test_fix_canonical_twice_leaves_sheet_alone(project):
    """Se la scheda indica già il canonico non viene riscritta; l'immagine segue la nuova scelta."""
    folder = project / "build/characters/aiko/candidates"
    write_variant(folder, "aaa", 1)
    write_variant(folder, "bbb", 2)
    pick(project, "characters/aiko/candidates", "aaa.png")
    fix_canonical(project, load_sheet(project, "aiko"))
    sheet_file = project / "characters/aiko.yaml"
    before = sheet_file.stat().st_mtime_ns
    pick(project, "characters/aiko/candidates", "bbb.png")
    assert fix_canonical(project, load_sheet(project, "aiko")).read_bytes() == b"png-bbb"
    assert sheet_file.stat().st_mtime_ns == before


def test_fix_canonical_errors(project):
    """Senza scelta, o con l'immagine scelta non più su disco, l'errore dice cosa fare."""
    write_variant(project / "build/characters/aiko/candidates", "aaa", 1)
    sheet = load_sheet(project, "aiko")
    with pytest.raises(ValueError, match="scegli"):
        fix_canonical(project, sheet)
    pick(project, "characters/aiko/candidates", "aaa.png")
    (project / "build/characters/aiko/candidates/aaa.png").unlink()
    with pytest.raises(ValueError, match="manga character candidates.*Rigenera"):
        fix_canonical(project, sheet)
    assert (project / "characters/aiko.yaml").read_text() == AIKO


# --- scelte del dataset ------------------------------------------------------------


@pytest.mark.parametrize("element, minimum", [("characters/aiko", 15), ("props/shinai", 10)])
def test_select_dataset(project, element, minimum):
    """Le scelte si copiano solo se bastano; la copia segue sempre la scelta attuale."""
    sheet = load_sheet(project, element.split("/")[1])
    folder, selected = project / "build" / element / "dataset", project / "build" / element / "selected"
    keys = [f"k{i:02}" for i in range(minimum + 1)]
    for i, key in enumerate(keys):
        write_variant(folder, key, i)
    selected.mkdir()
    (selected / "canonical.png").write_bytes(b"canonico")
    assert select_dataset(project, sheet, set(keys)) == 0

    pick(project, f"{element}/dataset", *(f"{k}.png" for k in keys))
    assert select_dataset(project, sheet, set(keys)) == minimum + 1
    pick(project, f"{element}/dataset", *(f"{k}.png" for k in keys[1:]))
    assert select_dataset(project, sheet, set(keys)) == minimum
    assert {p.name for p in selected.iterdir()} == {"canonical.png", *(f"{k}.png" for k in keys[1:])}

    pick(project, f"{element}/dataset", *(f"{k}.png" for k in keys[2:]))
    with pytest.raises(ValueError, match=f"{minimum - 1}.*almeno {minimum}"):
        select_dataset(project, sheet, set(keys))
    # Un dataset incompleto non resta a disposizione dell'addestramento.
    assert [p.name for p in selected.iterdir()] == ["canonical.png"]


def test_select_dataset_ignores_old_plan(project):
    """Le immagini fatte con un canonico o una scheda precedenti non entrano nel dataset."""
    keys = [f"k{i:02}" for i in range(16)]
    for i, key in enumerate(keys):
        write_variant(project / "build/characters/aiko/dataset", key, i)
    pick(project, "characters/aiko/dataset", *(f"{k}.png" for k in keys))
    sheet = load_sheet(project, "aiko")
    assert select_dataset(project, sheet, set(keys[:15])) == 15
    with pytest.raises(ValueError, match="2 .*precedent"):
        select_dataset(project, sheet, set(keys[:14]))
    # Dopo un cambio di canonico nessuna scelta vale più: è come non aver ancora scelto.
    assert select_dataset(project, sheet, {"nuova"}) == 0


# --- libreria di pose --------------------------------------------------------------


def test_pose_library(project):
    """Ogni posa del piano esiste, e ogni PNG ha il suo JSON OpenPose e la dimensione del dataset."""
    requests = dataset_requests("prova", load_sheet(project, "aiko"), "base", CANONICAL, POSES)
    names = {p.stem for p in POSES.glob("*.png")}
    assert {r.controlnet.image.stem for r in requests} <= names
    assert names == {p.stem for p in POSES.glob("*.json")}
    for name in names:
        # Larghezza e altezza stanno nell'intestazione del PNG.
        assert struct.unpack(">II", (POSES / f"{name}.png").read_bytes()[16:24]) == DATASET_SIZE
        pose = json.loads((POSES / f"{name}.json").read_text())
        assert (pose["canvas_width"], pose["canvas_height"]) == DATASET_SIZE
        assert len(pose["people"][0]["pose_keypoints_2d"]) == 18 * 3
