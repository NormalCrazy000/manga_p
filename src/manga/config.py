"""Caricamento e validazione di config.yaml, models.yaml e custom_nodes.yaml."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from ruamel.yaml import YAML, YAMLError

# Sottocartelle di models_dir: l'elenco chiuso evita refusi che ComfyUI non troverebbe.
ModelFolder = Literal[
    "checkpoints", "loras", "controlnet", "ipadapter", "clip_vision", "upscale", "tagger", "detect"
]


class ConfigError(Exception):
    """File di configurazione illeggibile o non valido; il messaggio nomina il file."""


class ComfyUIConfig(BaseModel):
    """Dove si trova la ComfyUI già installata e come raggiungerla."""

    path: Path
    url: str = "http://127.0.0.1:8188"
    # Interprete dell'ambiente di ComfyUI; se manca, quello del suo .venv.
    python: Path | None = None

    @model_validator(mode="after")
    def _expand(self) -> "ComfyUIConfig":
        """Espande ~ nei percorsi e ricava il python predefinito."""
        self.path = self.path.expanduser()
        self.python = (self.python or self.path / ".venv/bin/python").expanduser()
        return self


class Config(BaseModel):
    """Contenuto di config.yaml."""

    comfyui: ComfyUIConfig
    models_dir: Path

    @field_validator("models_dir")
    @classmethod
    def _expand(cls, v: Path) -> Path:
        """Espande ~ in models_dir."""
        return v.expanduser()


class ModelEntry(BaseModel):
    """Un modello di models.yaml: da dove scaricarlo, il suo hash e dove metterlo."""

    name: str
    url: str
    sha256: str
    folder: ModelFolder
    file: str

    @field_validator("sha256")
    @classmethod
    def _check_sha(cls, v: str) -> str:
        """Accetta solo 64 cifre esadecimali e le porta in minuscolo come hashlib."""
        v = v.lower()
        if len(v) != 64 or any(c not in "0123456789abcdef" for c in v):
            raise ValueError("deve essere uno sha256 di 64 cifre esadecimali")
        return v


class _ModelsFile(BaseModel):
    """Struttura di models.yaml."""

    models: list[ModelEntry]

    @model_validator(mode="after")
    def _unique_names(self) -> "_ModelsFile":
        """I nomi devono essere unici, perché `--only nome` li usa come chiave."""
        names = [m.name for m in self.models]
        dup = sorted({n for n in names if names.count(n) > 1})
        if dup:
            raise ValueError(f"nomi duplicati: {', '.join(dup)}")
        return self


class CustomNode(BaseModel):
    """Un nodo di custom_nodes.yaml: la sua cartella in ComfyUI/custom_nodes, il repo e il commit bloccato."""

    name: str
    url: str
    # Per intero: un tag o un ramo possono spostarsi.
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")


class _CustomNodesFile(BaseModel):
    """Struttura di custom_nodes.yaml."""

    nodes: list[CustomNode]


def _load(path: Path, model: type[BaseModel]) -> BaseModel:
    """Legge un file YAML e lo valida con model, con errori che nominano file e campo."""
    try:
        data = YAML(typ="safe").load(path)
        return model.model_validate(data)
    except (OSError, YAMLError) as e:
        raise ConfigError(f"{path}: {e}") from e
    except ValidationError as e:
        details = "; ".join(
            f"{'.'.join(map(str, err['loc'])) or '(radice)'}: {err['msg']}" for err in e.errors()
        )
        raise ConfigError(f"{path}: {details}") from e


def load_config(path: Path) -> Config:
    """Carica config.yaml; un models_dir relativo è calcolato dalla cartella del file."""
    cfg = _load(path, Config)
    # Percorso assoluto perché finisce in extra_model_paths.yaml, letto da ComfyUI
    # che gira in un'altra cartella.
    cfg.models_dir = path.resolve().parent / cfg.models_dir
    return cfg


def load_models(path: Path) -> list[ModelEntry]:
    """Carica l'elenco dei modelli da models.yaml."""
    return _load(path, _ModelsFile).models


def load_custom_nodes(path: Path) -> list[CustomNode]:
    """Carica l'elenco dei nodi custom di ComfyUI da custom_nodes.yaml."""
    return _load(path, _CustomNodesFile).nodes
