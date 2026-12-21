"""Download e verifica dei modelli, e collegamento della cartella modelli a ComfyUI."""

import hashlib
from collections.abc import Callable
from pathlib import Path

import httpx
from ruamel.yaml import YAML

from manga.config import Config, ModelEntry

# Cartelle di models_dir per tipo di modello di ComfyUI. "tagger" manca perché
# lo usa la pipeline direttamente, non ComfyUI; "ultralytics_bbox" è la chiave
# registrata da ComfyUI-Impact-Subpack per i rilevatori YOLO usati da FaceDetailer.
COMFY_FOLDERS = {
    "checkpoints": "checkpoints",
    "loras": "loras",
    "controlnet": "controlnet",
    "ipadapter": "ipadapter",
    "clip_vision": "clip_vision",
    "upscale_models": "upscale",
    "ultralytics_bbox": "detect",
}

_CHUNK = 1024 * 1024


def model_path(cfg: Config, entry: ModelEntry) -> Path:
    """Percorso del modello su disco: models_dir/folder/file."""
    return cfg.models_dir / entry.folder / entry.file


def sha256_file(path: Path) -> str:
    """sha256 di un file letto a blocchi, per non caricare in memoria modelli da GB."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _download(client: httpx.Client, entry: ModelEntry, dest: Path) -> None:
    """Scarica un modello in un file .part, verifica lo sha256 e solo allora lo rinomina."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    h = hashlib.sha256()
    try:
        with client.stream("GET", entry.url, follow_redirects=True) as r:
            r.raise_for_status()
            with part.open("wb") as f:
                for chunk in r.iter_bytes(_CHUNK):
                    f.write(chunk)
                    h.update(chunk)
        if h.hexdigest() != entry.sha256:
            raise ValueError(
                f"{entry.name}: sha256 diverso da models.yaml "
                f"(atteso {entry.sha256}, scaricato {h.hexdigest()})"
            )
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)


def download_models(
    cfg: Config,
    models: list[ModelEntry],
    only: str | None = None,
    client: httpx.Client | None = None,
    echo: Callable[[str], None] = print,
) -> None:
    """Scarica i modelli (o solo `only`), saltando quelli già presenti con hash corretto."""
    if only is not None:
        models = [m for m in models if m.name == only]
        if not models:
            raise ValueError(f"modello sconosciuto in models.yaml: {only}")
    # Nessun timeout di lettura complessivo: i checkpoint pesano diversi GB.
    client = client or httpx.Client(timeout=httpx.Timeout(60.0))
    for m in models:
        dest = model_path(cfg, m)
        if dest.exists() and sha256_file(dest) == m.sha256:
            echo(f"già presente  {m.name}")
            continue
        echo(f"scarico       {m.name} → {dest}")
        _download(client, m, dest)


def write_extra_model_paths(cfg: Config) -> Path:
    """Scrive la sezione `manga` di extra_model_paths.yaml di ComfyUI, lasciando le altre."""
    path = cfg.comfyui.path / "extra_model_paths.yaml"
    yaml = YAML()  # round-trip: conserva commenti e sezioni dell'utente
    data = yaml.load(path) if path.exists() else None
    data = data or {}
    data["manga"] = {"base_path": str(cfg.models_dir), **COMFY_FOLDERS}
    yaml.dump(data, path)
    return path
