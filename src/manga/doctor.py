"""Controlli di `manga doctor`: driver NVIDIA, CUDA, ComfyUI, nodi custom, modelli, sd-scripts e smoke test."""

import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from manga.comfy.client import COMFY_START
from manga.config import Config, CustomNode, ModelEntry
from manga.models import model_path, sha256_file
from manga.training.train import check_container

# La pipeline è dimensionata per 16 GB (es. i parametri di addestramento LoRA del punto 6).
# Le schede da 16 GB riportano un po' meno di 16384 MiB (la 4080 SUPER 16376): la soglia lascia margine.
MIN_VRAM_MIB = 15 * 1024

DRIVER_HINT = (
    "installa il driver proprietario (es. `sudo ubuntu-drivers install`), poi riavvia; "
    "con Secure Boot attivo registra la chiave MOK al riavvio"
)


@dataclass
class Check:
    """Esito di un controllo; hint suggerisce come correggere un errore."""

    name: str
    ok: bool
    message: str
    hint: str = ""


def format_check(c: Check) -> str:
    """Riga di report: OK/ERRORE, nome, messaggio e, se c'è un errore, il suggerimento."""
    if c.ok:
        return f"OK      {c.name}: {c.message}"
    return f"ERRORE  {c.name}: {c.message}\n        → {c.hint}"


def check_kernel_module(modules: Path = Path("/proc/modules")) -> Check:
    """Il modulo kernel `nvidia` è caricato (non basta nvidia_uvm né nouveau)."""
    names = {line.split()[0] for line in modules.read_text().splitlines() if line.strip()}
    if "nvidia" in names:
        return Check("modulo kernel nvidia", True, "caricato")
    return Check("modulo kernel nvidia", False, "non caricato", DRIVER_HINT)


def check_gpu() -> list[Check]:
    """nvidia-smi funziona e la GPU ha abbastanza VRAM (due controlli)."""
    cmd = ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        # nvidia-smi scrive i suoi errori (driver non raggiungibile, versioni diverse) su stdout.
        detail = (r.stderr or r.stdout).strip() or "errore"
    except FileNotFoundError:
        r, detail = None, "comando non trovato"
    except subprocess.TimeoutExpired:
        # Con un driver rotto nvidia-smi può restare bloccato.
        r, detail = None, "bloccato, nessuna risposta in 30 s"
    if r is None or r.returncode != 0:
        return [
            Check("nvidia-smi", False, detail, DRIVER_HINT),
            Check("VRAM", False, "non leggibile senza nvidia-smi", "correggi prima nvidia-smi"),
        ]
    # Con più GPU si guarda la prima, quella che ComfyUI usa di default.
    name, mib = (s.strip() for s in r.stdout.splitlines()[0].rsplit(",", 1))
    vram = Check("VRAM", int(mib) >= MIN_VRAM_MIB, f"{mib} MiB")
    if not vram.ok:
        vram.hint = f"servono almeno {MIN_VRAM_MIB} MiB"
    return [Check("nvidia-smi", True, name), vram]


def check_torch_cuda(python: Path) -> Check:
    """torch nell'ambiente di ComfyUI vede CUDA."""
    name = "torch CUDA (ambiente ComfyUI)"
    code = "import torch; print(torch.__version__, torch.cuda.is_available())"
    try:
        r = subprocess.run([str(python), "-c", code], capture_output=True, text=True, timeout=120)
    except FileNotFoundError:
        return Check(name, False, f"{python} non trovato", "imposta comfyui.python in config.yaml")
    except subprocess.TimeoutExpired:
        return Check(name, False, "import di torch bloccato oltre 120 s", "controlla prima driver e nvidia-smi")
    if r.returncode != 0:
        return Check(
            name,
            False,
            "torch non importabile",
            "installa PyTorch CUDA nell'ambiente di ComfyUI (vedi README)",
        )
    version, available = r.stdout.split()
    if available != "True":
        return Check(name, False, f"torch {version} senza CUDA", "controlla prima driver e nvidia-smi")
    return Check(name, True, f"torch {version}")


def check_sd_scripts() -> Check:
    """Il container di sd-scripts, che addestra le LoRA, parte e vede la GPU."""
    try:
        return Check("sd-scripts (container)", True, f"torch {check_container()}")
    except ValueError as e:
        return Check("sd-scripts (container)", False, str(e), "vedi «sd-scripts» nel README")


def check_comfyui(url: str, client: httpx.Client) -> Check:
    """ComfyUI risponde all'URL di config.yaml."""
    try:
        r = client.get(f"{url}/system_stats", timeout=5)
        r.raise_for_status()
    except httpx.HTTPError as e:
        return Check(
            "ComfyUI",
            False,
            f"{url} non raggiungibile ({e})",
            f"avviala con `{COMFY_START}` nella cartella di ComfyUI",
        )
    version = r.json().get("system", {}).get("comfyui_version", "?")
    return Check("ComfyUI", True, f"{url}, versione {version}")


def check_custom_nodes(comfy_path: Path, nodes: list[CustomNode]) -> list[Check]:
    """Ogni nodo custom richiesto è installato e al commit bloccato; avvisa soltanto, senza modificarlo."""
    checks = []
    for node in nodes:
        name, folder = f"nodo {node.name}", comfy_path / "custom_nodes" / node.name
        clone = f"`git clone {node.url} {folder} && git -C {folder} checkout {node.commit}`, poi riavvia ComfyUI"
        if not folder.is_dir():
            checks.append(Check(name, False, "mancante", clone))
            continue
        # Senza un suo .git, git risponderebbe con il commit di ComfyUI, che contiene la cartella.
        if not (folder / ".git").exists():
            checks.append(Check(name, False, "installato senza git, versione sconosciuta", f"sposta la cartella fuori da custom_nodes, poi {clone}"))
            continue
        r = subprocess.run(["git", "-C", str(folder), "rev-parse", "HEAD"], capture_output=True, text=True)
        commit = r.stdout.strip()
        if commit == node.commit:
            checks.append(Check(name, True, f"commit {commit[:7]}"))
        else:
            hint = f"`git -C {folder} fetch && git -C {folder} checkout {node.commit}`, poi riavvia ComfyUI"
            message = f"commit {commit[:7] or 'illeggibile'} diverso da custom_nodes.yaml ({node.commit[:7]})"
            checks.append(Check(name, False, message, hint))
    return checks


def check_models(cfg: Config, models: list[ModelEntry]) -> list[Check]:
    """Ogni modello di models.yaml è presente con lo sha256 atteso."""
    checks = []
    for m in models:
        path = model_path(cfg, m)
        hint = f"`manga models download --only {m.name}`"
        if not path.exists():
            checks.append(Check(f"modello {m.name}", False, f"{path} mancante", hint))
        elif sha256_file(path) != m.sha256:
            checks.append(Check(f"modello {m.name}", False, "sha256 diverso da models.yaml", hint))
        else:
            checks.append(Check(f"modello {m.name}", True, str(path)))
    return checks


def run_checks(
    cfg: Config, models: list[ModelEntry], nodes: list[CustomNode], client: httpx.Client
) -> list[Check]:
    """Esegue tutti i controlli nell'ordine in cui conviene correggerli."""
    return [
        check_kernel_module(),
        *check_gpu(),
        check_torch_cuda(cfg.comfyui.python),
        check_comfyui(cfg.comfyui.url, client),
        *check_custom_nodes(cfg.comfyui.path, nodes),
        *check_models(cfg, models),
        check_sd_scripts(),
    ]


def _smoke_workflow(ckpt: str) -> dict:
    """Workflow txt2img minimo in formato API di ComfyUI, 1024×1024 con seed fisso."""
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}},
        "2": {
            "class_type": "CLIPTextEncode",
            "inputs": {"clip": ["1", 1], "text": "1girl, solo, portrait, monochrome, manga"},
        },
        "3": {
            "class_type": "CLIPTextEncode",
            "inputs": {"clip": ["1", 1], "text": "lowres, bad anatomy, worst quality"},
        },
        "4": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
        "5": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["1", 0],
                "positive": ["2", 0],
                "negative": ["3", 0],
                "latent_image": ["4", 0],
                "seed": 0,
                "steps": 20,
                "cfg": 5.0,
                "sampler_name": "euler_ancestral",
                "scheduler": "normal",
                "denoise": 1.0,
            },
        },
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        # PreviewImage scrive in temp/ di ComfyUI, svuotata al riavvio: la prova non lascia file in output/.
        "7": {"class_type": "PreviewImage", "inputs": {"images": ["6", 0]}},
    }


def smoke(
    url: str,
    ckpt: str,
    out: Path,
    client: httpx.Client,
    poll: float = 1.0,
    timeout: float = 600.0,
) -> float:
    """Genera un'immagine di prova con ComfyUI, la salva in out e restituisce i secondi impiegati.

    Interroga /history a intervalli, senza websocket: la prova resta indipendente dal
    client usato per la generazione (manga.comfy.client).
    """
    start = time.monotonic()
    r = client.post(f"{url}/prompt", json={"prompt": _smoke_workflow(ckpt)})
    if r.status_code != 200:
        raise RuntimeError(f"ComfyUI ha rifiutato il workflow: {r.text}")
    prompt_id = r.json()["prompt_id"]
    while True:
        history = client.get(f"{url}/history/{prompt_id}").json()
        if prompt_id in history:
            break
        if time.monotonic() - start > timeout:
            raise RuntimeError(f"nessun risultato da ComfyUI dopo {timeout:.0f} s")
        time.sleep(poll)
    images = [img for o in history[prompt_id]["outputs"].values() for img in o.get("images", [])]
    if not images:
        raise RuntimeError(f"ComfyUI non ha prodotto immagini: {history[prompt_id].get('status')}")
    img = client.get(f"{url}/view", params=images[0])
    img.raise_for_status()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(img.content)
    return time.monotonic() - start
