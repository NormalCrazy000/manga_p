"""Test dei controlli di `manga doctor` con dipendenze simulate."""

import hashlib
import json
import subprocess
from pathlib import Path

import httpx
import pytest

from manga import doctor
from manga.config import CustomNode, ModelEntry

DATA = b"modello"


def fake_run(stdout="", returncode=0, missing=False, stderr="", hang=False):
    """Sostituto di subprocess.run che restituisce un risultato fisso."""

    def run(cmd, **kwargs):
        if missing:
            raise FileNotFoundError(cmd[0])
        if hang:
            raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 0))
        return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr=stderr)

    return run


# --- modulo kernel -----------------------------------------------------------


def test_kernel_module_loaded(tmp_path):
    """Il modulo nvidia elencato in /proc/modules dà OK."""
    f = tmp_path / "modules"
    f.write_text("nvidia_uvm 1 0 - Live 0x0\nnvidia 2 1 nvidia_uvm, Live 0x0\n")
    assert doctor.check_kernel_module(f).ok


def test_kernel_module_missing(tmp_path):
    """Senza il modulo nvidia (solo nouveau, ad esempio) il controllo fallisce con un suggerimento."""
    f = tmp_path / "modules"
    f.write_text("nouveau 1 0 - Live 0x0\nnvidia_uvm 1 0 - Live 0x0\n")
    c = doctor.check_kernel_module(f)
    assert not c.ok and c.hint


# --- nvidia-smi e VRAM ---------------------------------------------------------


def test_gpu_ok(monkeypatch):
    """nvidia-smi funzionante con 16 GB dà OK per entrambi i controlli."""
    monkeypatch.setattr(doctor.subprocess, "run", fake_run("NVIDIA GeForce RTX 4080 SUPER, 16376\n"))
    smi, vram = doctor.check_gpu()
    assert smi.ok and "4080" in smi.message
    assert vram.ok and "16376" in vram.message


def test_gpu_low_vram(monkeypatch):
    """Con meno VRAM del minimo il controllo VRAM fallisce."""
    monkeypatch.setattr(doctor.subprocess, "run", fake_run("Some GPU, 8192\n"))
    smi, vram = doctor.check_gpu()
    assert smi.ok and not vram.ok


@pytest.mark.parametrize(
    "run", [fake_run(missing=True), fake_run(returncode=9), fake_run(hang=True)]
)
def test_gpu_nvidia_smi_fails(monkeypatch, run):
    """nvidia-smi assente, in errore o bloccato fa fallire entrambi i controlli."""
    monkeypatch.setattr(doctor.subprocess, "run", run)
    smi, vram = doctor.check_gpu()
    assert not smi.ok and smi.hint and not vram.ok


def test_gpu_nvidia_smi_error_on_stdout(monkeypatch):
    """nvidia-smi scrive i suoi errori su stdout: il messaggio arriva nel report."""
    msg = "NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver."
    monkeypatch.setattr(doctor.subprocess, "run", fake_run(msg, returncode=9))
    smi, _ = doctor.check_gpu()
    assert smi.message == msg


# --- torch nell'ambiente di ComfyUI --------------------------------------------


def test_torch_cuda_ok(monkeypatch):
    """torch con CUDA disponibile dà OK e riporta la versione."""
    monkeypatch.setattr(doctor.subprocess, "run", fake_run("2.13.0+cu130 True\n"))
    c = doctor.check_torch_cuda(Path("/py"))
    assert c.ok and "2.13.0" in c.message


@pytest.mark.parametrize(
    "run",
    [
        fake_run("2.13.0+cu130 False\n"),
        fake_run(returncode=1),
        fake_run(missing=True),
        fake_run(hang=True),
    ],
)
def test_torch_cuda_fails(monkeypatch, run):
    """CUDA non disponibile, torch assente, python mancante o bloccato: ERRORE."""
    monkeypatch.setattr(doctor.subprocess, "run", run)
    c = doctor.check_torch_cuda(Path("/py"))
    assert not c.ok and c.hint


# --- sd-scripts ---------------------------------------------------------------------


def test_sd_scripts(monkeypatch):
    """Il container con la GPU dà OK con la versione di torch; altrimenti ERRORE con ciò che manca."""
    monkeypatch.setattr(doctor, "check_container", lambda: "2.8.0+cu128")
    c = doctor.check_sd_scripts()
    assert c.ok and "2.8.0" in c.message

    def missing():
        raise ValueError("Docker non installato")

    monkeypatch.setattr(doctor, "check_container", missing)
    c = doctor.check_sd_scripts()
    assert not c.ok and "Docker" in c.message and "README" in c.hint


# --- ComfyUI raggiungibile ------------------------------------------------------


def test_comfyui_reachable():
    """ComfyUI che risponde a /system_stats dà OK con la sua versione."""
    stats = {"system": {"comfyui_version": "0.32.0"}}
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=stats)))
    c = doctor.check_comfyui("http://127.0.0.1:8188", client)
    assert c.ok and "0.32.0" in c.message


def _refuse(request):
    """Simula ComfyUI spenta: connessione rifiutata."""
    raise httpx.ConnectError("rifiutata")


@pytest.mark.parametrize("handler", [_refuse, lambda r: httpx.Response(500)])
def test_comfyui_unreachable(handler):
    """ComfyUI spenta o in errore dà ERRORE con il suggerimento di avviarla."""
    client = httpx.Client(transport=httpx.MockTransport(handler))
    c = doctor.check_comfyui("http://127.0.0.1:8188", client)
    assert not c.ok and "main.py --disable-dynamic-vram" in c.hint


# --- nodi custom ------------------------------------------------------------------


def make_node(folder: Path) -> str:
    """Crea un nodo installato con git; restituisce il suo commit."""
    folder.mkdir(parents=True, exist_ok=True)
    git = ["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    return subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()


def test_custom_nodes(tmp_path):
    """Ogni nodo deve esserci ed essere al commit bloccato; il suggerimento dice come arrivarci."""
    # Come nella realtà: anche ComfyUI è un repo git, e il suo commit non è quello dei nodi.
    comfy = make_node(tmp_path)
    nodes = tmp_path / "custom_nodes"
    commit = make_node(nodes / "giusto")
    before = make_node(nodes / "diverso")
    (nodes / "zip").mkdir()
    wanted = {"giusto": commit, "diverso": "b" * 40, "zip": comfy, "assente": "d" * 40}
    entries = [CustomNode(name=n, url=f"https://x/{n}", commit=c) for n, c in wanted.items()]
    good, different, no_git, missing = doctor.check_custom_nodes(tmp_path, entries)
    assert good.ok and good.name == "nodo giusto"
    assert not different.ok and before[:7] in different.message and "b" * 40 in different.hint
    assert not no_git.ok and "senza git" in no_git.message
    # Rinominata lì dentro, ComfyUI la caricherebbe insieme a quella nuova.
    assert "fuori da custom_nodes" in no_git.hint
    assert not missing.ok and "git clone https://x/assente" in missing.hint and "d" * 40 in missing.hint
    # Il controllo avvisa soltanto.
    head = (nodes / "diverso/.git/HEAD").read_text()
    assert head.startswith("ref:")


# --- modelli ----------------------------------------------------------------------


def test_models(cfg):
    """Modello presente e corretto: OK; mancante o corrotto: ERRORE."""
    sha = hashlib.sha256(DATA).hexdigest()
    entries = [
        ModelEntry(name=n, url="https://x", sha256=sha, folder="loras", file=n) for n in "abc"
    ]
    (cfg.models_dir / "loras").mkdir(parents=True)
    (cfg.models_dir / "loras/a").write_bytes(DATA)
    (cfg.models_dir / "loras/c").write_bytes(b"corrotto")
    a, b, c = doctor.check_models(cfg, entries)
    assert a.ok
    assert not b.ok and "manga models download --only b" in b.hint
    assert not c.ok and "sha256" in c.message


# --- smoke test -------------------------------------------------------------------


def test_smoke_saves_image(tmp_path):
    """Lo smoke test invia il workflow, aspetta il risultato e salva il PNG."""
    sent = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/prompt":
            sent.update(json.loads(request.content))
            return httpx.Response(200, json={"prompt_id": "p1"})
        if request.url.path == "/history/p1":
            image = {"filename": "smoke_00001_.png", "subfolder": "", "type": "temp"}
            return httpx.Response(200, json={"p1": {"outputs": {"7": {"images": [image]}}}})
        if request.url.path == "/view":
            assert request.url.params["filename"] == "smoke_00001_.png"
            assert request.url.params["type"] == "temp"
            return httpx.Response(200, content=b"PNG")
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    out = tmp_path / "build/smoke.png"
    seconds = doctor.smoke("http://c", "base.safetensors", out, client, poll=0)
    assert out.read_bytes() == b"PNG" and seconds >= 0
    loader = [n for n in sent["prompt"].values() if n["class_type"] == "CheckpointLoaderSimple"]
    assert loader[0]["inputs"]["ckpt_name"] == "base.safetensors"
    latent = [n for n in sent["prompt"].values() if n["class_type"] == "EmptyLatentImage"]
    assert latent[0]["inputs"]["width"] == latent[0]["inputs"]["height"] == 1024
    # PreviewImage scrive in temp/ di ComfyUI (svuotata al riavvio), non in output/.
    classes = {n["class_type"] for n in sent["prompt"].values()}
    assert "PreviewImage" in classes and "SaveImage" not in classes


def _history_client(history: dict) -> httpx.Client:
    """Client finto: accetta il workflow e risponde a /history con history."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/prompt":
            return httpx.Response(200, json={"prompt_id": "p1"})
        return httpx.Response(200, json=history)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_smoke_timeout(tmp_path):
    """Se ComfyUI non finisce entro il timeout, errore che lo dice."""
    with pytest.raises(RuntimeError, match="nessun risultato"):
        doctor.smoke("http://c", "x", tmp_path / "s.png", _history_client({}), poll=0, timeout=0)


def test_smoke_no_images(tmp_path):
    """Un'esecuzione fallita (nessuna immagine in output) riporta lo stato di ComfyUI."""
    history = {"p1": {"outputs": {}, "status": {"status_str": "error"}}}
    with pytest.raises(RuntimeError, match="error"):
        doctor.smoke("http://c", "x", tmp_path / "s.png", _history_client(history), poll=0)


def test_smoke_reports_comfyui_error(tmp_path):
    """Un workflow rifiutato da ComfyUI diventa un errore leggibile."""
    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(400, json={"error": "ckpt"}))
    )
    with pytest.raises(RuntimeError, match="ckpt"):
        doctor.smoke("http://c", "x", tmp_path / "s.png", client, poll=0)


# --- report ---------------------------------------------------------------------


def test_format_check():
    """OK e ERRORE si stampano con messaggio e, per gli errori, il suggerimento."""
    assert doctor.format_check(doctor.Check("a", True, "bene")) == "OK      a: bene"
    line = doctor.format_check(doctor.Check("b", False, "male", "fai x"))
    assert line.startswith("ERRORE  b: male") and "fai x" in line
