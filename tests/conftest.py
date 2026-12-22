"""Fixture condivise dai test."""

import json
import os

import pytest

from manga.config import ComfyUIConfig, Config


@pytest.fixture
def cfg(tmp_path) -> Config:
    """Config con ComfyUI e cartella modelli dentro tmp_path."""
    return Config(
        comfyui=ComfyUIConfig(path=tmp_path / "ComfyUI"),
        models_dir=tmp_path / "models",
    )


def write_variant(folder, key, order, seed=1):
    """Scrive una variante come fa il motore (immagine e metadati); order ne decide il numero."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{key}.png").write_bytes(b"png-" + key.encode())
    metadata = folder / f"{key}.json"
    metadata.write_text(json.dumps({"key": key, "request": {"prompt": "x", "checkpoint": "base", "seed": seed}}))
    os.utime(metadata, (order, order))


@pytest.fixture
def root(tmp_path):
    """Progetto con due vignette e un dataset; nomi scelti perché l'ordine alfabetico sia sbagliato."""
    build = tmp_path / "build"
    write_variant(build / "panels/p001/2", "bbb", 1, seed=10)
    write_variant(build / "panels/p001/2", "aaa", 2, seed=11)
    write_variant(build / "panels/p001/10", "ccc", 1)
    for i, key in enumerate(("d1", "d2", "d3"), 1):
        write_variant(build / "characters/aiko/dataset", key, i, seed=i)
    return tmp_path
