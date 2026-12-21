"""Test di verifica hash, download dei modelli ed extra_model_paths.yaml."""

import hashlib

import httpx
import pytest
from ruamel.yaml import YAML

from manga.config import ModelEntry
from manga.models import (
    download_models,
    model_path,
    sha256_file,
    write_extra_model_paths,
)

DATA = b"contenuto del modello"
SHA = hashlib.sha256(DATA).hexdigest()


def entry(name="base", sha=SHA) -> ModelEntry:
    """Voce di models.yaml di prova."""
    return ModelEntry(
        name=name,
        url=f"https://example.com/{name}",
        sha256=sha,
        folder="checkpoints",
        file=f"{name}.safetensors",
    )


def serving(data: bytes, calls: list | None = None) -> httpx.Client:
    """Client HTTP finto che risponde sempre con data, annotando gli URL chiesti."""

    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(str(request.url))
        return httpx.Response(200, content=data)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_sha256_file(tmp_path):
    """L'hash del file coincide con quello di hashlib."""
    f = tmp_path / "f"
    f.write_bytes(DATA)
    assert sha256_file(f) == SHA


def test_download_writes_file(cfg):
    """Il modello scaricato finisce in models_dir/folder/file."""
    download_models(cfg, [entry()], client=serving(DATA), echo=lambda _: None)
    assert model_path(cfg, entry()).read_bytes() == DATA


def test_download_skips_correct_file(cfg):
    """Un file già presente con l'hash giusto non viene riscaricato."""
    dest = model_path(cfg, entry())
    dest.parent.mkdir(parents=True)
    dest.write_bytes(DATA)
    calls: list = []
    download_models(cfg, [entry()], client=serving(DATA, calls), echo=lambda _: None)
    assert calls == []


def test_download_replaces_wrong_file(cfg):
    """Un file presente ma con hash sbagliato viene riscaricato."""
    dest = model_path(cfg, entry())
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"corrotto")
    download_models(cfg, [entry()], client=serving(DATA), echo=lambda _: None)
    assert dest.read_bytes() == DATA


def test_download_hash_mismatch_leaves_nothing(cfg):
    """Se l'hash scaricato non torna: errore, e nessun file lasciato in giro."""
    with pytest.raises(ValueError, match="sha256"):
        download_models(cfg, [entry()], client=serving(b"altro"), echo=lambda _: None)
    assert list((cfg.models_dir / "checkpoints").iterdir()) == []


def test_download_only(cfg):
    """--only scarica solo il modello indicato."""
    calls: list = []
    download_models(
        cfg, [entry("a"), entry("b")], only="b", client=serving(DATA, calls), echo=lambda _: None
    )
    assert calls == ["https://example.com/b"]


def test_download_only_unknown(cfg):
    """Un nome sconosciuto in --only è un errore che lo nomina."""
    with pytest.raises(ValueError, match="nessuno"):
        download_models(cfg, [entry()], only="nessuno", client=serving(DATA))


def test_extra_model_paths_new_file(cfg):
    """Crea extra_model_paths.yaml con la sezione manga."""
    cfg.comfyui.path.mkdir()
    write_extra_model_paths(cfg)
    data = YAML().load(cfg.comfyui.path / "extra_model_paths.yaml")
    assert data["manga"]["base_path"] == str(cfg.models_dir)
    assert data["manga"]["checkpoints"] == "checkpoints"
    assert data["manga"]["upscale_models"] == "upscale"
    assert data["manga"]["ultralytics_bbox"] == "detect"


def test_extra_model_paths_keeps_other_sections(cfg):
    """Le sezioni già scritte dall'utente restano intatte."""
    cfg.comfyui.path.mkdir()
    f = cfg.comfyui.path / "extra_model_paths.yaml"
    f.write_text("altro:\n  base_path: /x\n  loras: l\n")
    write_extra_model_paths(cfg)
    data = YAML().load(f)
    assert data["altro"]["loras"] == "l"
    assert "manga" in data
