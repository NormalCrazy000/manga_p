"""Test della CLI `manga`: codici di uscita e collegamento dei comandi."""

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from manga import cli, doctor
from manga.comfy.client import ComfyError
from manga.generate import Generated

runner = CliRunner()
REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Cartella di lavoro con config.yaml e models.yaml minimi."""
    (tmp_path / "config.yaml").write_text(
        f"comfyui:\n  path: {tmp_path}/ComfyUI\nmodels_dir: {tmp_path}/models\n"
    )
    (tmp_path / "models.yaml").write_text(
        "models:\n  - {name: base, url: 'https://x', sha256: '"
        + "a" * 64
        + "', folder: checkpoints, file: base.safetensors}\n"
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_doctor_exit_code(project, monkeypatch):
    """doctor esce con 0 se tutto è OK e con 1 se un controllo fallisce."""
    monkeypatch.setattr(cli, "run_checks", lambda cfg, models, client: [doctor.Check("a", True, "ok")])
    assert runner.invoke(cli.app, ["doctor"]).exit_code == 0
    monkeypatch.setattr(
        cli, "run_checks", lambda cfg, models, client: [doctor.Check("a", False, "no", "x")]
    )
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 1 and "ERRORE  a: no" in result.output


def test_doctor_smoke_uses_first_checkpoint(project, monkeypatch):
    """--smoke usa il primo checkpoint di models.yaml e salva in build/smoke.png."""
    monkeypatch.setattr(cli, "run_checks", lambda cfg, models, client: [])
    called = {}

    def fake_smoke(url, ckpt, out, client):
        called.update(ckpt=ckpt, out=out)
        return 12.3

    monkeypatch.setattr(cli, "smoke", fake_smoke)
    result = runner.invoke(cli.app, ["doctor", "--smoke"])
    assert result.exit_code == 0, result.output
    assert called == {"ckpt": "base.safetensors", "out": project / "build/smoke.png"}
    assert "12.3" in result.output


def test_doctor_smoke_failure(project, monkeypatch):
    """Uno smoke test fallito si stampa come ERRORE ed esce con 1."""
    monkeypatch.setattr(cli, "run_checks", lambda cfg, models, client: [])

    def fail(*args):
        raise RuntimeError("ComfyUI spenta")

    monkeypatch.setattr(cli, "smoke", fail)
    result = runner.invoke(cli.app, ["doctor", "--smoke"])
    assert result.exit_code == 1 and "ComfyUI spenta" in result.output


def test_doctor_smoke_without_checkpoint(project, monkeypatch):
    """Senza checkpoint in models.yaml lo smoke test è un ERRORE leggibile, non un traceback."""
    monkeypatch.setattr(cli, "run_checks", lambda cfg, models, client: [])
    (project / "models.yaml").write_text("models: []\n")
    result = runner.invoke(cli.app, ["doctor", "--smoke"])
    assert result.exit_code == 1 and "ERRORE  smoke test" in result.output


def test_models_download(project, monkeypatch):
    """models download scarica e poi scrive extra_model_paths.yaml."""
    calls = []
    monkeypatch.setattr(
        cli, "download_models", lambda cfg, models, only, echo: calls.append(("dl", only))
    )
    monkeypatch.setattr(cli, "write_extra_model_paths", lambda cfg: calls.append(("paths",)))
    result = runner.invoke(cli.app, ["models", "download", "--only", "base"])
    assert result.exit_code == 0, result.output
    assert calls == [("dl", "base"), ("paths",)]


def test_config_error_is_readable(project):
    """Un config.yaml non valido stampa l'errore senza traceback."""
    (project / "config.yaml").write_text("comfyui: {}\n")
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 1 and "config.yaml" in result.output


# --- manga new / manga validate ----------------------------------------------------


@pytest.fixture
def repo_dir(tmp_path, monkeypatch):
    """Cartella di lavoro con i layout del repo, come la radice del repo."""
    shutil.copytree(REPO / "assets/layouts", tmp_path / "assets/layouts")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_new_then_validate(repo_dir):
    """`manga new` crea projects/<nome>, che `manga validate` accetta."""
    result = runner.invoke(cli.app, ["new", "prova"])
    assert result.exit_code == 0, result.output
    assert (repo_dir / "projects/prova/project.yaml").exists()
    result = runner.invoke(cli.app, ["validate", "prova"])
    assert result.exit_code == 0 and "OK" in result.output


def test_new_existing_project(repo_dir):
    """`manga new` su un progetto esistente è un errore, senza traceback."""
    (repo_dir / "projects/prova").mkdir(parents=True)
    result = runner.invoke(cli.app, ["new", "prova"])
    assert result.exit_code == 1 and "esiste già" in result.output


@pytest.mark.parametrize("command", ["new", "validate"])
def test_project_name_stays_in_projects(repo_dir, command):
    """Un nome con percorso (../x) è rifiutato: i progetti stanno solo in projects/."""
    result = runner.invoke(cli.app, [command, "../fuori"])
    assert result.exit_code == 1 and "nome" in result.output
    assert not (repo_dir / "fuori").exists()


def test_validate_prints_errors(repo_dir):
    """`manga validate` stampa ogni errore ed esce con 1."""
    runner.invoke(cli.app, ["new", "prova"])
    (repo_dir / "projects/prova/project.yaml").write_text("style: bw\n")
    result = runner.invoke(cli.app, ["validate", "prova"])
    assert result.exit_code == 1 and "ERRORE" in result.output and "title" in result.output


# --- manga gen ---------------------------------------------------------------------


@pytest.fixture
def gen_requests(project, monkeypatch):
    """Sostituisce il motore di generazione; restituisce le richieste ricevute."""
    requests = []

    def fake(request, cfg, models, out_dir, client):
        requests.append(request)
        return Generated(out_dir / "abc.png", cached=len(requests) > 1)

    monkeypatch.setattr(cli, "generate", fake)
    return requests


def test_gen(gen_requests):
    """`manga gen` passa prompt, seed e LoRA al motore e dice se l'immagine era già in cache."""
    args = ["gen", "--prompt", "1girl", "--seed", "5", "--lora", "aiko_v1:0.8", "--lora", "ren_v1:1"]
    result = runner.invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    assert "generata" in result.output and "abc.png" in result.output
    r = gen_requests[0]
    assert (r.prompt, r.seed, r.checkpoint) == ("1girl", 5, "base")
    assert [(x.name, x.weight) for x in r.loras] == [("aiko_v1", 0.8), ("ren_v1", 1.0)]
    assert "già presente" in runner.invoke(cli.app, args).output


@pytest.mark.parametrize("lora", ["aiko_v1", "aiko_v1:forte", ":1"])
def test_gen_bad_lora(gen_requests, lora):
    """Una LoRA non nella forma nome:peso è un errore leggibile."""
    result = runner.invoke(cli.app, ["gen", "--prompt", "x", "--seed", "1", "--lora", lora])
    assert result.exit_code == 1 and "nome:peso" in result.output and not gen_requests


@pytest.mark.parametrize("error", [ComfyError("ComfyUI spenta"), ValueError("LoRA mancante")])
def test_gen_error(gen_requests, monkeypatch, error):
    """Gli errori del motore si stampano ed escono con 1, senza traceback."""

    def fail(*_):
        raise error

    monkeypatch.setattr(cli, "generate", fail)
    result = runner.invoke(cli.app, ["gen", "--prompt", "x", "--seed", "1"])
    assert result.exit_code == 1 and f"ERRORE  {error}" in result.output
