"""Test dell'addestramento: configurazione, versioni e controllo della memoria di ComfyUI."""

import hashlib
import json
import tomllib
from pathlib import Path

import httpx
import pytest

from manga.characters.sheet import Sheet
from manga.config import ModelEntry
from manga.schema.character import Character
from manga.training import train as training
from manga.training.train import check_vram, latest_version, train, trained_lora

REPO = Path(__file__).resolve().parent.parent
AIKO = Sheet("characters", Character(id="aiko", name="Aiko", appearance=["1girl"]))
CKPT = ModelEntry(name="base", url="http://x", sha256="a" * 64, folder="checkpoints", file="base.safetensors")


@pytest.fixture
def ready(cfg, tmp_path, monkeypatch):
    """Tutto pronto per addestrare: dataset con didascalie, checkpoint e sd-scripts finto; restituisce i comandi."""
    selected = tmp_path / "build/characters/aiko/selected"
    selected.mkdir(parents=True)
    for name in ("canonical", "a"):
        (selected / f"{name}.png").write_bytes(b"png")
        (selected / f"{name}.txt").write_text("aiko\n")
    (cfg.models_dir / "checkpoints").mkdir(parents=True)
    (cfg.models_dir / "checkpoints/base.safetensors").write_bytes(b"ckpt")
    scripts = tmp_path / "sd-scripts"
    (scripts / ".venv/bin").mkdir(parents=True)
    (scripts / ".venv/bin/python").touch()
    (scripts / "sdxl_train_network.py").touch()
    monkeypatch.setattr(training, "SD_SCRIPTS", scripts)
    monkeypatch.setattr(training, "DEFAULTS", REPO / "assets/training/sdxl_character.toml")
    commands = []

    def run(command, cwd):
        """Come sd-scripts: scrive output_dir/output_name.safetensors."""
        commands.append(command)
        config = tomllib.loads(Path(command[-1]).read_text())
        (Path(config["output_dir"]) / f"{config['output_name']}.safetensors").write_bytes(b"lora")
        return type("Result", (), {"returncode": 0})

    monkeypatch.setattr(training.subprocess, "run", run)
    return commands


# --- configurazione ----------------------------------------------------------------


def test_train_config(cfg, tmp_path, ready):
    """I parametri di base arrivano a sd-scripts insieme a checkpoint, dataset e nome della versione."""
    train(tmp_path, AIKO, cfg, CKPT)
    command = ready[0]
    assert command[0].endswith("sd-scripts/.venv/bin/python") and command[1] == "sdxl_train_network.py"
    config = tomllib.loads(Path(command[-1]).read_text())
    assert (config["network_dim"], config["mixed_precision"], config["resolution"]) == (16, "bf16", "1024,1024")
    assert config["gradient_checkpointing"] and config["cache_latents"] and config["enable_bucket"]
    assert config["pretrained_model_name_or_path"] == str(cfg.models_dir / "checkpoints/base.safetensors")
    assert config["output_name"] == "aiko_v1"
    # sd-scripts gira nella sua cartella: i percorsi devono essere assoluti.
    dataset = tomllib.loads(Path(config["dataset_config"]).read_text())
    folder = Path(dataset["datasets"][0]["subsets"][0]["image_dir"])
    assert folder.is_absolute() and folder == tmp_path / "build/characters/aiko/selected"


def test_train_overrides(cfg, tmp_path, ready):
    """Un file dell'utente cambia i parametri di base, ma non il nome del risultato."""
    mine = tmp_path / "miei.toml"
    mine.write_text('network_dim = 32\nnoise_offset = 0.03\noutput_name = "altro"\n')
    train(tmp_path, AIKO, cfg, CKPT, mine)
    config = tomllib.loads(Path(ready[0][-1]).read_text())
    assert (config["network_dim"], config["noise_offset"], config["output_name"]) == (32, 0.03, "aiko_v1")
    assert config["mixed_precision"] == "bf16"


def test_train_overrides_with_sections(cfg, tmp_path, ready):
    """Le sezioni, ammesse da sd-scripts, si uniscono in un solo livello come fa lui."""
    mine = tmp_path / "miei.toml"
    mine.write_text("seed = 7\n[network]\nnetwork_dim = 32\n")
    train(tmp_path, AIKO, cfg, CKPT, mine)
    config = tomllib.loads(Path(ready[0][-1]).read_text())
    assert (config["seed"], config["network_dim"]) == (7, 32) and "network" not in config


# --- versioni ----------------------------------------------------------------------


def test_train_versions(cfg, tmp_path, ready):
    """Ogni addestramento crea una versione nuova, con accanto sha256 e parametri; le vecchie non cambiano."""
    first = train(tmp_path, AIKO, cfg, CKPT)
    assert first == cfg.models_dir / "loras/aiko_v1.safetensors"
    info = json.loads(first.with_suffix(".json").read_text())
    assert info["sha256"] == hashlib.sha256(b"lora").hexdigest()
    assert (info["trigger"], info["checkpoint"], info["config"]["network_dim"]) == ("aiko", "base", 16)
    first.write_bytes(b"prima")
    assert train(tmp_path, AIKO, cfg, CKPT).name == "aiko_v2.safetensors"
    assert first.read_bytes() == b"prima"


def test_latest_version(cfg):
    """Conta la versione più alta, anche a due cifre, senza confondere id simili."""
    folder = cfg.models_dir / "loras"
    folder.mkdir(parents=True)
    assert latest_version(cfg.models_dir, "aiko") == 0
    for name in ("aiko_v2", "aiko_v10", "aiko_v2_v30", "aiko2_v40", "aiko_vx"):
        (folder / f"{name}.safetensors").touch()
    assert latest_version(cfg.models_dir, "aiko") == 10


def test_versions_of_other_projects(cfg):
    """La cartella è comune: un altro progetto con lo stesso id occupa il numero, ma la sua LoRA non si usa."""
    folder = cfg.models_dir / "loras"
    folder.mkdir(parents=True)
    for version, project in ((1, "mio"), (2, "altro")):
        (folder / f"aiko_v{version}.safetensors").touch()
        (folder / f"aiko_v{version}.json").write_text(json.dumps({"project": project}))
    (folder / "aiko_v3.safetensors").touch()  # copiata a mano: non si sa di chi sia
    assert latest_version(cfg.models_dir, "aiko") == 3
    assert latest_version(cfg.models_dir, "aiko", "mio") == 1
    assert latest_version(cfg.models_dir, "aiko", "terzo") == 0
    assert trained_lora(cfg.models_dir, "mio", "aiko", 1) == folder / "aiko_v1.safetensors"
    with pytest.raises(ValueError, match="progetto altro"):
        trained_lora(cfg.models_dir, "mio", "aiko", 2)
    with pytest.raises(ValueError, match="aiko_v3.json"):
        trained_lora(cfg.models_dir, "mio", "aiko", 3)


def test_interrupted_copy_is_not_a_version(cfg, tmp_path, ready, monkeypatch):
    """Una copia interrotta (models_dir su un altro disco) non lascia una LoRA a metà."""

    def interrupted(source, target):
        Path(target).write_bytes(b"lo")
        raise KeyboardInterrupt

    monkeypatch.setattr(training.shutil, "move", interrupted)
    with pytest.raises(KeyboardInterrupt):
        train(tmp_path, AIKO, cfg, CKPT)
    assert latest_version(cfg.models_dir, "aiko") == 0


def test_train_failure_leaves_no_version(cfg, tmp_path, ready, monkeypatch):
    """Se sd-scripts fallisce non compare nessuna LoRA."""
    monkeypatch.setattr(training.subprocess, "run", lambda *_, **__: type("Result", (), {"returncode": 1}))
    with pytest.raises(ValueError, match="sd-scripts"):
        train(tmp_path, AIKO, cfg, CKPT)
    assert latest_version(cfg.models_dir, "aiko") == 0


@pytest.mark.parametrize(
    "missing, message",
    [
        ("sd-scripts/sdxl_train_network.py", "setup_sd_scripts.sh"),
        ("models/checkpoints/base.safetensors", "manga models download"),
        ("build/characters/aiko/selected/a.txt", "manga lora caption"),
        ("build/characters/aiko/selected/a.png", "manga character dataset"),
    ],
)
def test_train_prerequisites(cfg, tmp_path, ready, missing, message):
    """Ciò che manca si segnala subito, col comando che lo crea, prima di avviare sd-scripts."""
    (tmp_path / missing).unlink()
    with pytest.raises(ValueError, match=message):
        train(tmp_path, AIKO, cfg, CKPT)
    assert not ready


# --- memoria di ComfyUI ------------------------------------------------------------


def comfy(devices):
    """Client verso una ComfyUI che riporta quei dispositivi."""
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"devices": devices})))


def test_check_vram():
    """La GPU occupata mentre ComfyUI è accesa blocca l'addestramento; il solo desktop, o la CPU, no."""

    def device(type_, used):
        # torch_vram_total resta basso anche a modelli caricati: DynamicVRAM non passa da PyTorch.
        total = 16 * 1024**3
        return [{"type": type_, "vram_total": total, "vram_free": total - used * 1024**3, "torch_vram_total": 0}]

    with pytest.raises(ValueError, match="6.0 GB.*/free"):
        check_vram("http://c", comfy(device("cuda", 6)))
    check_vram("http://c", comfy(device("cuda", 1)))
    check_vram("http://c", comfy(device("cpu", 12)))


def test_check_vram_comfyui_off():
    """ComfyUI spenta non occupa memoria."""

    def refuse(_):
        raise httpx.ConnectError("rifiutata")

    check_vram("http://c", httpx.Client(transport=httpx.MockTransport(refuse)))


@pytest.mark.parametrize("error", [httpx.ReadTimeout("lenta"), None])
def test_check_vram_comfyui_not_answering(error):
    """ComfyUI accesa che non risponde o dà errore è probabilmente occupata: non si parte alla cieca."""

    def handler(_):
        if error:
            raise error
        return httpx.Response(500)

    with pytest.raises(ValueError, match="ComfyUI"):
        check_vram("http://c", httpx.Client(transport=httpx.MockTransport(handler)))
