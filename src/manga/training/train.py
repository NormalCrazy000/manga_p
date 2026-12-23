"""Addestramento della LoRA con kohya-ss sd-scripts, installato in un ambiente separato."""

import json
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import httpx

from manga.characters.sheet import Sheet
from manga.config import Config, ModelEntry
from manga.models import model_path, sha256_file
from manga.training.caption import dataset_images

# Relativi alla radice del repo, da cui si lanciano i comandi.
SD_SCRIPTS = Path("tools/sd-scripts")
DEFAULTS = Path("assets/training/sdxl_character.toml")
SETUP = "bash scripts/setup_sd_scripts.sh"

# Memoria della GPU che può essere già occupata: il desktop ne usa un po', un checkpoint SDXL di più.
MAX_USED_VRAM = 3 * 1024**3


def check_vram(url: str, client: httpx.Client) -> None:
    """ValueError se ComfyUI è accesa e la GPU è occupata: con 16 GB l'addestramento non ci starebbe."""
    try:
        r = client.get(f"{url}/system_stats", timeout=5)
        r.raise_for_status()
    except httpx.ConnectError:
        return  # spenta: non occupa nulla
    except httpx.HTTPError as e:
        # Accesa ma in difficoltà: probabilmente sta generando.
        raise ValueError(f"ComfyUI a {url} non risponde correttamente ({e}): chiudila prima di addestrare") from e
    # Memoria occupata in totale: torch_vram_total non conta i modelli caricati con DynamicVRAM.
    used = sum(d["vram_total"] - d["vram_free"] for d in r.json()["devices"] if d["type"] != "cpu")
    if used > MAX_USED_VRAM:
        raise ValueError(
            f"{used / 1024**3:.1f} GB della GPU sono occupati e ComfyUI è accesa: chiudila, oppure liberala con "
            f"curl -X POST {url}/free -H 'Content-Type: application/json' "
            """-d '{"unload_models": true, "free_memory": true}'"""
        )


def _project_of(lora: Path) -> str | None:
    """Progetto per cui la LoRA è stata addestrata; None se manca il .json accanto."""
    info = lora.with_suffix(".json")
    return json.loads(info.read_text(encoding="utf-8"))["project"] if info.is_file() else None


def latest_version(models_dir: Path, id_: str, project: str | None = None) -> int:
    """Ultima versione addestrata della LoRA, o l'ultima di quel progetto; 0 se non ce ne sono."""
    versions = [0]
    for path in (models_dir / "loras").glob(f"{id_}_v*.safetensors"):
        # Il confronto esatto esclude un altro id che inizia allo stesso modo, es. aiko_v2 per aiko.
        match = re.fullmatch(rf"{re.escape(id_)}_v(\d+)", path.stem)
        if match and (project is None or _project_of(path) == project):
            versions.append(int(match[1]))
    return max(versions)


def trained_lora(models_dir: Path, project: str, id_: str, version: int) -> Path:
    """File di una versione; ValueError se manca o se è di un altro progetto.

    models/loras/ è comune a tutti i progetti: lo stesso id può essere un altro personaggio.
    """
    path = models_dir / "loras" / f"{id_}_v{version}.safetensors"
    if not path.is_file():
        raise ValueError(f"{path} mancante: quella versione non è stata addestrata")
    owner = _project_of(path)
    if owner is None:
        raise ValueError(f"{path.with_suffix('.json')} mancante: non si sa a quale progetto appartiene la LoRA")
    if owner != project:
        raise ValueError(f"{path.name} è del progetto {owner}, non di {project}")
    return path


def _write_toml(path: Path, values: dict) -> None:
    """Scrive un TOML piatto: numeri, testi, booleani ed elenchi si scrivono come in JSON."""
    lines = [f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in values.items()]
    path.write_text("".join(lines), encoding="utf-8")


def _write_config(folder: Path, name: str, images: Path, checkpoint: Path, overrides: Path | None) -> Path:
    """Scrive in folder la configurazione di sd-scripts: valori di base, poi quelli dell'utente, poi i percorsi."""
    config = tomllib.loads(DEFAULTS.read_text(encoding="utf-8"))
    if overrides:
        for key, value in tomllib.loads(overrides.read_text(encoding="utf-8")).items():
            # Le sezioni servono solo a ordinare il file: sd-scripts le unisce in un solo livello.
            config |= value if isinstance(value, dict) else {key: value}
    folder.mkdir(parents=True, exist_ok=True)
    dataset = folder / f"{name}_dataset.toml"
    # Percorsi assoluti: sd-scripts gira nella sua cartella.
    dataset.write_text(
        f"[[datasets]]\n[[datasets.subsets]]\nimage_dir = {json.dumps(str(images.resolve()), ensure_ascii=False)}\n",
        encoding="utf-8",
    )
    config |= {
        "pretrained_model_name_or_path": str(checkpoint.resolve()),
        "dataset_config": str(dataset.resolve()),
        "output_dir": str(folder.resolve()),
        "output_name": name,
    }
    path = folder / f"{name}.toml"
    _write_toml(path, config)
    return path


def train(root: Path, sheet: Sheet, cfg: Config, checkpoint: ModelEntry, overrides: Path | None = None) -> Path:
    """Addestra una nuova versione della LoRA dalle immagini di selected/; restituisce il file .safetensors.

    overrides: TOML con i parametri di sd-scripts da cambiare rispetto a quelli di base.
    """
    python = SD_SCRIPTS / ".venv/bin/python"
    if not (SD_SCRIPTS / "sdxl_train_network.py").is_file() or not python.exists():
        raise ValueError(f"sd-scripts non installato: {SETUP}")
    base = model_path(cfg, checkpoint)
    if not base.is_file():
        raise ValueError(f"{base} mancante: manga models download --only {checkpoint.name}")
    images = dataset_images(root, sheet)
    if any(not i.with_suffix(".txt").is_file() for i in images):
        # Anche dopo aver cambiato le scelte: le immagini nuove non hanno ancora la didascalia.
        raise ValueError(f"didascalie mancanti: manga lora caption {root.name} {sheet.data.id}")

    name = f"{sheet.data.id}_v{latest_version(cfg.models_dir, sheet.data.id) + 1}"
    folder = root / "build" / sheet.element / "training"
    config = _write_config(folder, name, images[0].parent, base, overrides)
    # absolute e non resolve: il python di un venv è un link, e seguirlo farebbe uscire dal venv.
    command = [str(python.absolute()), "sdxl_train_network.py", "--config_file", str(config.resolve())]
    result = subprocess.run(command, cwd=SD_SCRIPTS)
    trained = folder / f"{name}.safetensors"
    if result.returncode != 0 or not trained.is_file():
        raise ValueError("addestramento fallito: il motivo è nei messaggi di sd-scripts qui sopra")

    # Solo un addestramento finito diventa una versione.
    lora = cfg.models_dir / "loras" / trained.name
    lora.parent.mkdir(parents=True, exist_ok=True)
    info = {
        "sha256": sha256_file(trained),
        "trigger": sheet.data.id,
        "project": root.name,
        "checkpoint": checkpoint.name,
        "images": [i.name for i in images],
        "config": tomllib.loads(config.read_text(encoding="utf-8")),
    }
    lora.with_suffix(".json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    # models_dir può essere su un altro disco: una copia interrotta non deve sembrare una versione.
    tmp = lora.with_name(f"{lora.name}.tmp")
    shutil.move(trained, tmp)
    tmp.replace(lora)
    return lora
