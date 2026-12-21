"""Test del caricamento di config.yaml e models.yaml."""

from pathlib import Path

import pytest

from manga.config import ConfigError, load_config, load_models

REPO = Path(__file__).resolve().parent.parent


def test_load_config_expands_home_and_defaults(tmp_path):
    """I percorsi con ~ vengono espansi e python/url hanno un default."""
    f = tmp_path / "config.yaml"
    f.write_text("comfyui:\n  path: ~/ComfyUI\nmodels_dir: ~/manga-models\n")
    cfg = load_config(f)
    assert cfg.comfyui.path == Path.home() / "ComfyUI"
    assert cfg.comfyui.url == "http://127.0.0.1:8188"
    assert cfg.comfyui.python == Path.home() / "ComfyUI/.venv/bin/python"
    assert cfg.models_dir == Path.home() / "manga-models"


def test_load_config_relative_models_dir(tmp_path, monkeypatch):
    """Un models_dir relativo è calcolato dalla cartella di config.yaml, non da quella corrente."""
    f = tmp_path / "config.yaml"
    f.write_text("comfyui:\n  path: /c\nmodels_dir: models\n")
    monkeypatch.chdir("/")
    assert load_config(f).models_dir == tmp_path / "models"


def test_load_config_explicit_python(tmp_path):
    """Un python indicato esplicitamente prevale sul default."""
    f = tmp_path / "config.yaml"
    f.write_text("comfyui:\n  path: /c\n  python: /usr/bin/python3\nmodels_dir: /m\n")
    assert load_config(f).comfyui.python == Path("/usr/bin/python3")


def test_load_config_error_names_file_and_field(tmp_path):
    """Un campo mancante produce un errore che nomina file e campo."""
    f = tmp_path / "config.yaml"
    f.write_text("comfyui:\n  path: /c\n")
    with pytest.raises(ConfigError) as e:
        load_config(f)
    assert "config.yaml" in str(e.value) and "models_dir" in str(e.value)


def test_load_models(tmp_path):
    """Ogni voce di models.yaml diventa un ModelEntry."""
    f = tmp_path / "models.yaml"
    f.write_text(
        "models:\n"
        "  - name: base\n"
        "    url: https://example.com/a.safetensors\n"
        "    sha256: " + "A" * 64 + "\n"
        "    folder: checkpoints\n"
        "    file: a.safetensors\n"
    )
    [m] = load_models(f)
    assert m.name == "base" and m.folder == "checkpoints" and m.file == "a.safetensors"
    # Gli hash si confrontano in minuscolo, come li stampa hashlib.
    assert m.sha256 == "a" * 64


@pytest.mark.parametrize(
    "field, value",
    [("folder", "altro"), ("sha256", "abc")],
)
def test_load_models_rejects_bad_values(tmp_path, field, value):
    """Cartelle fuori elenco e hash non validi sono rifiutati."""
    entry = {
        "name": "base",
        "url": "https://example.com/a",
        "sha256": "a" * 64,
        "folder": "checkpoints",
        "file": "a",
    }
    entry[field] = value
    f = tmp_path / "models.yaml"
    f.write_text("models:\n  - " + "\n    ".join(f"{k}: {v}" for k, v in entry.items()) + "\n")
    with pytest.raises(ConfigError):
        load_models(f)


def test_load_models_rejects_duplicate_names(tmp_path):
    """Due modelli con lo stesso nome renderebbero ambiguo --only."""
    item = "  - {name: a, url: 'https://x/a', sha256: '" + "a" * 64 + "', folder: loras, file: a}\n"
    f = tmp_path / "models.yaml"
    f.write_text("models:\n" + item + item)
    with pytest.raises(ConfigError, match="duplicat"):
        load_models(f)


def test_repo_files_are_valid():
    """I config.yaml e models.yaml del repo si caricano senza errori."""
    load_config(REPO / "config.yaml")
    models = load_models(REPO / "models.yaml")
    assert any(m.folder == "checkpoints" for m in models)
