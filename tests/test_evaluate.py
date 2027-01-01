"""Test della prova e dell'approvazione di una LoRA."""

import json
from pathlib import Path

import pytest

from manga.characters.sheet import load_sheet
from manga.training.evaluate import approve, evaluation_requests

POSES = Path(__file__).resolve().parent.parent / "assets/poses"
AIKO = """\
id: aiko
name: Aiko
appearance: [1girl, solo, black hair]  # tratti fissi
outfits:
  scuola: [school uniform]
  kendo: [hakama]
negative: [glasses]
"""


@pytest.fixture
def project(tmp_path):
    """Progetto con un personaggio e un oggetto."""
    for folder in ("characters", "props"):
        (tmp_path / folder).mkdir()
    (tmp_path / "characters/aiko.yaml").write_text(AIKO)
    (tmp_path / "props/shinai.yaml").write_text("id: shinai\nname: Shinai\nappearance: [shinai, bamboo sword]\n")
    return tmp_path


def test_requests_character(project):
    """4 pose della libreria con la LoRA e il trigger; i tratti non si scrivono, così si vede se li ha imparati."""
    requests = evaluation_requests("prova", load_sheet(project, "aiko"), "base", 2, POSES)
    assert len(requests) == 4
    assert len({r.controlnet.image for r in requests}) == 4
    assert all(r.controlnet.image.is_file() and r.ipadapter is None for r in requests)
    for r in requests:
        tags = r.prompt.split(", ")
        assert tags.count("solo") == 1
        assert "aiko" in tags and "1girl" in tags and "black hair" not in tags
        assert [(x.name, x.weight) for x in r.loras] == [("aiko_v2", 1.0)]
        assert "glasses" in r.negative and r.style is None
    # Entrambi gli outfit: la LoRA non deve averne imparato uno solo.
    assert {tag for r in requests for tag in ("school uniform", "hakama") if tag in r.prompt} == {
        "school uniform", "hakama",
    }  # fmt: skip


def test_outfit_matches_framing(project):
    """I capi fuori campo non devono forzare una figura intera nei due mezzi busti."""
    sheet = load_sheet(project, "aiko")
    sheet.data.outfits["scuola"] = ["black hoodie", "hood down", "light blue jeans", "black shoes"]
    sheet.data.outfits["kendo"] = ["jeans jacket", "black skirt", "brown boots"]
    front, profile, standing, running = evaluation_requests("prova", sheet, "base", 1, POSES)
    # Ogni outfit torna nella prova a figura intera, senza perdere tag.
    for bust, full, visible, hidden in (
        (front, standing, ["black hoodie", "hood down"], ["light blue jeans", "black shoes"]),
        (profile, running, ["jeans jacket"], ["black skirt", "brown boots"]),
    ):
        assert set(visible) <= set(bust.prompt.split(", "))
        assert set(hidden).isdisjoint(bust.prompt.split(", "))
        assert set(visible + hidden) <= set(full.prompt.split(", "))


def test_requests_same_seeds_for_every_version(project):
    """Le versioni si confrontano a parità di tutto il resto."""
    sheet = load_sheet(project, "aiko")
    v1, v2 = (evaluation_requests("prova", sheet, "base", v, POSES) for v in (1, 2))
    assert [r.model_copy(update={"loras": []}) for r in v1] == [r.model_copy(update={"loras": []}) for r in v2]
    assert len({r.seed for r in v1}) == 4


def test_requests_prop(project):
    """Un oggetto si prova da 4 angolazioni, senza scheletro."""
    requests = evaluation_requests("prova", load_sheet(project, "shinai"), "base", 1, POSES)
    assert len({r.prompt for r in requests}) == 4
    assert all(r.controlnet is None and "shinai" in r.prompt and "bamboo sword" not in r.prompt for r in requests)


def test_approve(project, cfg):
    """La versione approvata si scrive nella scheda, che conserva il resto; approvarne un'altra la sostituisce."""
    loras = cfg.models_dir / "loras"
    loras.mkdir(parents=True)
    for v in (1, 2):
        (loras / f"aiko_v{v}.safetensors").touch()
        (loras / f"aiko_v{v}.json").write_text(json.dumps({"project": project.name}))
    for v in (2, 1):
        approve(project, load_sheet(project, "aiko"), cfg.models_dir, v)
        lora = load_sheet(project, "aiko").data.lora
        assert (lora.name, lora.version, lora.trigger, lora.weight) == ("aiko", v, "aiko", 1.0)
    assert (project / "characters/aiko.yaml").read_text().startswith(AIKO)


def test_approve_other_project(project, cfg):
    """La LoRA di un personaggio omonimo di un altro progetto non entra nella scheda."""
    loras = cfg.models_dir / "loras"
    loras.mkdir(parents=True)
    (loras / "aiko_v1.safetensors").touch()
    (loras / "aiko_v1.json").write_text(json.dumps({"project": "altro"}))
    with pytest.raises(ValueError, match="progetto altro"):
        approve(project, load_sheet(project, "aiko"), cfg.models_dir, 1)
    assert (project / "characters/aiko.yaml").read_text() == AIKO


def test_approve_missing_version(project, cfg):
    """Una versione senza file non si può approvare."""
    with pytest.raises(ValueError, match="aiko_v3.safetensors"):
        approve(project, load_sheet(project, "aiko"), cfg.models_dir, 3)
    assert (project / "characters/aiko.yaml").read_text() == AIKO
