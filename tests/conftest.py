"""Fixture condivise dai test."""

import pytest

from manga.config import ComfyUIConfig, Config


@pytest.fixture
def cfg(tmp_path) -> Config:
    """Config con ComfyUI e cartella modelli dentro tmp_path."""
    return Config(
        comfyui=ComfyUIConfig(path=tmp_path / "ComfyUI"),
        models_dir=tmp_path / "models",
    )
