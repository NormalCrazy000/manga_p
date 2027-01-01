"""Addestramento della LoRA con kohya-ss sd-scripts, isolato in un container Docker."""

import json
import os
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

# Relativo alla radice del repo, da cui si lanciano i comandi.
DEFAULTS = Path("assets/training/sdxl_character.toml")

# Immagine con sd-scripts e le sue librerie; lo stesso nome è nello script che la costruisce.
IMAGE = "manga-sd-scripts:0.13.1"
SETUP = "bash scripts/setup_sd_scripts.sh"

# Percorsi dentro il container.
CHECKPOINTS = Path("/checkpoint")
IMAGES = Path("/images")
TRAINING = Path("/training")
TOKENIZERS = Path("/opt/tokenizers")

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


def _docker_run(*options: str) -> list[str]:
    """Inizio di `docker run` con l'isolamento comune a controllo e addestramento; options: ciò che si aggiunge."""
    return [
        "docker", "run", "--rm", "--init", "--gpus", "all",
        # Senza, un'immagine mancante verrebbe cercata su Docker Hub.
        "--pull", "never",
        "--network", "none",
        # L'utente che lancia il comando: non è root, e i risultati sono suoi.
        "--user", f"{os.getuid()}:{os.getgid()}",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--read-only", "--tmpfs", "/tmp",
        # L'UID numerico può mancare in /etc/passwd: evita la ricerca del nome per la cache di torch.
        "--env", "TORCHINDUCTOR_CACHE_DIR=/tmp/torchinductor",
        # I 64 MB predefiniti non bastano ai processi che caricano le immagini.
        "--shm-size", "1g",
        *options,
        IMAGE,
    ]  # fmt: skip


def _mount(source: Path, inside: Path, *options: str) -> tuple[str, str]:
    """Opzione che mostra al container un file o una cartella del computer; options: es. readonly."""
    return "--mount", ",".join(["type=bind", f"src={source.resolve()}", f"dst={inside}", *options])


def check_container() -> str:
    """Verifica Docker, import di CLIP e CUDA nel container e restituisce la versione di torch."""

    def docker(*command: str) -> subprocess.CompletedProcess:
        # Con un driver rotto la GPU può non rispondere mai.
        return subprocess.run(command, capture_output=True, text=True, timeout=120)

    try:
        r = docker("docker", "version")
        if r.returncode != 0:
            raise ValueError(f"Docker non risponde, è avviato e il tuo utente può usarlo? {r.stderr.strip()}")
        if docker("docker", "image", "inspect", IMAGE).returncode != 0:
            raise ValueError(f"immagine {IMAGE} mancante: {SETUP}")
        # L'import di CLIP inizializza la cache di TorchInductor anche prima del primo passo.
        code = (
            "import torch\n"
            "from transformers import CLIPTextModel\n"
            "print(torch.__version__, torch.cuda.is_available())"
        )
        # Il limite qui sopra ferma solo il client di Docker: questo, più breve, chiude anche il container.
        r = docker(*_docker_run(), "timeout", "-k", "5", "100", "python", "-c", code)
    except FileNotFoundError:
        raise ValueError("Docker non installato") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Docker bloccato, nessuna risposta in 120 s") from None
    if r.returncode == 1:
        raise ValueError(f"verifica torch e CLIP nel container fallita: {r.stderr.strip()}")
    if r.returncode != 0:
        raise ValueError(
            f"il container con la GPU non parte, driver NVIDIA e NVIDIA Container Toolkit ci sono? {r.stderr.strip()}"
        )
    version, available = r.stdout.split()
    if available != "True":
        raise ValueError(f"torch {version} non vede la GPU nel container: controlla nvidia-smi")
    return version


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


def _write_config(folder: Path, name: str, checkpoint: str, overrides: Path | None) -> dict:
    """Scrive in folder la configurazione di sd-scripts e la restituisce: valori di base, poi quelli dell'utente,
    poi i percorsi, che sono quelli visti dal container. checkpoint: nome del file."""
    config = tomllib.loads(DEFAULTS.read_text(encoding="utf-8"))
    if overrides:
        for key, value in tomllib.loads(overrides.read_text(encoding="utf-8")).items():
            # Le sezioni servono solo a ordinare il file: sd-scripts le unisce in un solo livello.
            config |= value if isinstance(value, dict) else {key: value}
    folder.mkdir(parents=True, exist_ok=True)
    dataset, path = folder / f"{name}_dataset.toml", folder / f"{name}.toml"
    for file in (dataset, path):
        # Il container scrive in folder: un link lasciato lì porterebbe la scrittura su un file dell'utente.
        file.unlink(missing_ok=True)
    dataset.write_text(f'[[datasets]]\n[[datasets.subsets]]\nimage_dir = "{IMAGES}"\n', encoding="utf-8")
    config |= {
        "pretrained_model_name_or_path": str(CHECKPOINTS / checkpoint),
        "tokenizer_cache_dir": str(TOKENIZERS),
        "dataset_config": str(TRAINING / dataset.name),
        "output_dir": str(TRAINING),
        "output_name": name,
    }
    _write_toml(path, config)
    return config


def train(root: Path, sheet: Sheet, cfg: Config, checkpoint: ModelEntry, overrides: Path | None = None) -> Path:
    """Addestra una nuova versione della LoRA dalle immagini di selected/; restituisce il file .safetensors.

    overrides: TOML con i parametri di sd-scripts da cambiare rispetto a quelli di base.
    """
    base = model_path(cfg, checkpoint)
    if not base.is_file():
        raise ValueError(f"{base} mancante: manga models download --only {checkpoint.name}")
    images = dataset_images(root, sheet)
    if any(not i.with_suffix(".txt").is_file() for i in images):
        # Anche dopo aver cambiato le scelte: le immagini nuove non hanno ancora la didascalia.
        raise ValueError(f"didascalie mancanti: manga lora caption {root.name} {sheet.data.id}")
    # Se il container non c'è ci si ferma: eseguire sd-scripts senza isolamento non è un ripiego.
    check_container()

    name = f"{sheet.data.id}_v{latest_version(cfg.models_dir, sheet.data.id) + 1}"
    folder = root / "build" / sheet.element / "training"
    config = _write_config(folder, name, base.name, overrides)
    command = _docker_run(
        *_mount(base, CHECKPOINTS / base.name, "readonly"),
        *_mount(images[0].parent, IMAGES, "readonly"),
        *_mount(folder, TRAINING),
    )
    command += ["python", "sdxl_train_network.py", "--config_file", str(TRAINING / f"{name}.toml")]
    result = subprocess.run(command)
    trained = folder / f"{name}.safetensors"
    if trained.is_symlink():
        # Seguirlo farebbe leggere un file fuori dalla cartella del container.
        raise ValueError(f"{trained} è un link e non un file: non viene usato")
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
        "config": config,
    }
    lora.with_suffix(".json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    # models_dir può essere su un altro disco: una copia interrotta non deve sembrare una versione.
    tmp = lora.with_name(f"{lora.name}.tmp")
    shutil.move(trained, tmp)
    tmp.replace(lora)
    return lora
