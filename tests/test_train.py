"""Test dell'addestramento: container, configurazione, versioni e controllo della memoria di ComfyUI."""

import hashlib
import json
import os
import re
import subprocess
import tomllib
from pathlib import Path

import httpx
import pytest

from manga.characters.sheet import Sheet
from manga.config import ModelEntry
from manga.schema.character import Character
from manga.training import train as training
from manga.training.train import IMAGE, check_container, check_vram, latest_version, train, trained_lora

REPO = Path(__file__).resolve().parent.parent
AIKO = Sheet("characters", Character(id="aiko", name="Aiko", appearance=["1girl"]))
CKPT = ModelEntry(name="base", url="http://x", sha256="a" * 64, folder="checkpoints", file="base.safetensors")


def mounts(command):
    """Cartelle e file del computer visti dal container: percorso interno → (percorso vero, sola lettura)."""
    found = {}
    for option, value in zip(command, command[1:]):
        if option == "--mount":
            fields = dict(f.partition("=")[::2] for f in value.split(","))
            assert fields["type"] == "bind"
            found[fields["dst"]] = (Path(fields["src"]), "readonly" in fields)
    return found


def config_of(command):
    """Configurazione che il comando passa a sd-scripts, letta dal computer."""
    inside = Path(command[-1])
    return tomllib.loads((mounts(command)[str(inside.parent)][0] / inside.name).read_text())


@pytest.fixture
def ready(cfg, tmp_path, monkeypatch):
    """Tutto pronto per addestrare: dataset con didascalie, checkpoint e container finto; restituisce i comandi."""
    selected = tmp_path / "build/characters/aiko/selected"
    selected.mkdir(parents=True)
    for name in ("canonical", "a"):
        (selected / f"{name}.png").write_bytes(b"png")
        (selected / f"{name}.txt").write_text("aiko\n")
    (cfg.models_dir / "checkpoints").mkdir(parents=True)
    (cfg.models_dir / "checkpoints/base.safetensors").write_bytes(b"ckpt")
    monkeypatch.setattr(training, "check_container", lambda: "2.8.0")
    monkeypatch.setattr(training, "DEFAULTS", REPO / "assets/training/sdxl_character.toml")
    commands = []

    def run(command):
        """Come sd-scripts nel container: scrive output_dir/output_name.safetensors."""
        commands.append(command)
        config = config_of(command)
        folder = mounts(command)[config["output_dir"]][0]
        (folder / f"{config['output_name']}.safetensors").write_bytes(b"lora")
        return type("Result", (), {"returncode": 0})

    monkeypatch.setattr(training.subprocess, "run", run)
    return commands


# --- container ---------------------------------------------------------------------


def test_train_is_isolated(cfg, tmp_path, ready):
    """Il container non ha rete, root né privilegi, e del computer vede solo checkpoint, immagini e risultati."""
    train(tmp_path, AIKO, cfg, CKPT)
    command = ready[0]
    options = command[: command.index(IMAGE)]
    assert options[:2] == ["docker", "run"] and "--rm" in options and "--read-only" in options
    pairs = set(zip(options, options[1:]))
    assert {
        ("--network", "none"),
        ("--user", f"{os.getuid()}:{os.getgid()}"),
        ("--cap-drop", "ALL"),
        ("--security-opt", "no-new-privileges"),
        ("--gpus", "all"),
        ("--tmpfs", "/tmp"),
        ("--env", "TORCHINDUCTOR_CACHE_DIR=/tmp/torchinductor"),
        # Mai scaricare da Docker Hub un'immagine con lo stesso nome.
        ("--pull", "never"),
    } <= pairs
    assert not {"--privileged", "-v", "--volume", "--volumes-from", "--device", "--cap-add"} & set(options)
    element = tmp_path / "build/characters/aiko"
    assert sorted(mounts(command).values()) == sorted(
        [
            (cfg.models_dir / "checkpoints/base.safetensors", True),
            (element / "selected", True),
            (element / "training", False),
        ]
    )


def test_train_ignores_links_left_by_the_container(cfg, tmp_path, ready):
    """Un link lasciato nella cartella scrivibile non fa scrivere la configurazione su un file dell'utente."""
    mine = tmp_path / "importante"
    mine.write_text("mio")
    folder = tmp_path / "build/characters/aiko/training"
    folder.mkdir(parents=True)
    for name in ("aiko_v1.toml", "aiko_v1_dataset.toml"):
        (folder / name).symlink_to(mine)
    train(tmp_path, AIKO, cfg, CKPT)
    assert mine.read_text() == "mio"


def test_train_refuses_a_link_as_result(cfg, tmp_path, ready, monkeypatch):
    """Al posto della LoRA un link a un file dell'utente: non diventa una versione."""
    mine = tmp_path / "importante"
    mine.write_text("mio")

    def run(command):
        (tmp_path / "build/characters/aiko/training/aiko_v1.safetensors").symlink_to(mine)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(training.subprocess, "run", run)
    with pytest.raises(ValueError, match="link"):
        train(tmp_path, AIKO, cfg, CKPT)
    assert latest_version(cfg.models_dir, "aiko") == 0 and mine.read_text() == "mio"


def test_train_without_container(cfg, tmp_path, ready, monkeypatch):
    """Senza container ci si ferma: nessun ripiego sull'esecuzione non isolata."""

    def missing():
        raise ValueError("Docker non installato")

    monkeypatch.setattr(training, "check_container", missing)
    with pytest.raises(ValueError, match="Docker"):
        train(tmp_path, AIKO, cfg, CKPT)
    assert not ready


def docker(monkeypatch, **results):
    """Docker finto: per sottocomando (version, image, run), codice d'uscita e testo; restituisce i comandi."""
    commands = []

    def run(command, **_):
        commands.append(command)
        code, text = results.get(command[1], (0, ""))
        return subprocess.CompletedProcess(command, code, stdout=text, stderr=text)

    monkeypatch.setattr(training.subprocess, "run", run)
    return commands


def test_check_container(monkeypatch):
    """Il controllo prova la GPU con lo stesso isolamento dell'addestramento e riporta la versione di torch."""
    commands = docker(monkeypatch, run=(0, "2.8.0+cu128 True\n"))
    assert check_container() == "2.8.0+cu128"
    assert "--gpus" in commands[-1] and ("--network", "none") in set(zip(commands[-1], commands[-1][1:]))
    options = commands[-1][: commands[-1].index(IMAGE)]
    assert ("--env", "TORCHINDUCTOR_CACHE_DIR=/tmp/torchinductor") in set(zip(options, options[1:]))
    assert "from transformers import CLIPTextModel" in commands[-1][-1]
    # Il limite vale anche dentro: fermare il client di Docker lascerebbe acceso il container.
    assert commands[-1][commands[-1].index(IMAGE) + 1] == "timeout"


@pytest.mark.parametrize(
    "results, message",
    [
        ({"version": (1, "permission denied")}, "Docker non risponde.*permission denied"),
        ({"image": (1, "No such image")}, "setup_sd_scripts.sh"),
        ({"run": (125, "could not select device driver")}, "NVIDIA Container Toolkit.*could not select"),
        ({"run": (1, "KeyError: getpwuid")}, "CLIP.*getpwuid"),
        ({"run": (0, "2.8.0+cu128 False\n")}, "GPU"),
    ],
)
def test_check_container_fails(monkeypatch, results, message):
    """Ogni pezzo mancante ha il suo messaggio, con ciò che serve per correggerlo."""
    docker(monkeypatch, **results)
    with pytest.raises(ValueError, match=message):
        check_container()


@pytest.mark.parametrize(
    "error, message", [(FileNotFoundError("docker"), "non installato"), (subprocess.TimeoutExpired("docker", 1), "bloccato")]
)
def test_check_container_no_docker(monkeypatch, error, message):
    """Docker assente o bloccato: errore leggibile, senza traceback."""

    def run(*_, **__):
        raise error

    monkeypatch.setattr(training.subprocess, "run", run)
    with pytest.raises(ValueError, match=message):
        check_container()


def test_image_files():
    """Lo script costruisce l'immagine usata dal comando, e tutto ciò che entra è bloccato."""
    assert f"IMAGE={IMAGE}\n" in (REPO / "scripts/setup_sd_scripts.sh").read_text()
    dockerfile = (REPO / "docker/sd-scripts/Dockerfile").read_text()
    assert "@sha256:" in next(line for line in dockerfile.splitlines() if line.startswith("FROM"))
    assert "--require-hashes" in dockerfile and "\nUSER 1000" in dockerfile
    # sd-scripts e i due tokenizer: commit interi, non tag o rami.
    assert re.search(r"^ADD \S+sd-scripts\.git#[0-9a-f]{40} ", dockerfile, re.M)
    assert "revision=commit" in dockerfile and len(re.findall(r"'[\w-]+/[\w-]+': '[0-9a-f]{40}'", dockerfile)) == 2


# --- configurazione ----------------------------------------------------------------


def test_train_config(cfg, tmp_path, ready):
    """I parametri di base arrivano a sd-scripts insieme a checkpoint, dataset e nome della versione."""
    train(tmp_path, AIKO, cfg, CKPT)
    command = ready[0]
    assert command[command.index(IMAGE) + 1 : -1] == ["python", "sdxl_train_network.py", "--config_file"]
    config = config_of(command)
    assert (config["network_dim"], config["mixed_precision"], config["resolution"]) == (16, "bf16", "1024,1024")
    assert config["gradient_checkpointing"] and config["cache_latents"] and config["enable_bucket"]
    assert config["output_name"] == "aiko_v1"
    # Senza rete i tokenizer sono quelli messi nell'immagine.
    assert config["tokenizer_cache_dir"] == "/opt/tokenizers"
    # I percorsi sono quelli visti dal container.
    seen = {inside: real for inside, (real, _) in mounts(command).items()}
    assert seen[config["pretrained_model_name_or_path"]] == cfg.models_dir / "checkpoints/base.safetensors"
    dataset_file = Path(config["dataset_config"])
    dataset = tomllib.loads((seen[str(dataset_file.parent)] / dataset_file.name).read_text())
    assert seen[dataset["datasets"][0]["subsets"][0]["image_dir"]] == tmp_path / "build/characters/aiko/selected"


def test_train_overrides(cfg, tmp_path, ready):
    """Un file dell'utente cambia i parametri di base, ma non il nome del risultato."""
    mine = tmp_path / "miei.toml"
    mine.write_text('network_dim = 32\nnoise_offset = 0.03\noutput_name = "altro"\n')
    train(tmp_path, AIKO, cfg, CKPT, mine)
    config = config_of(ready[0])
    assert (config["network_dim"], config["noise_offset"], config["output_name"]) == (32, 0.03, "aiko_v1")
    assert config["mixed_precision"] == "bf16"


def test_train_overrides_with_sections(cfg, tmp_path, ready):
    """Le sezioni, ammesse da sd-scripts, si uniscono in un solo livello come fa lui."""
    mine = tmp_path / "miei.toml"
    mine.write_text("seed = 7\n[network]\nnetwork_dim = 32\n")
    train(tmp_path, AIKO, cfg, CKPT, mine)
    config = config_of(ready[0])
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
