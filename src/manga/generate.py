"""Generazione deterministica: a parità di richiesta e modelli, la stessa immagine, fatta una volta sola."""

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from manga.comfy.client import ComfyClient
from manga.config import Config, ModelEntry
from manga.models import sha256_file

WORKFLOWS = Path(__file__).parent / "workflows"

# Tag fissi dello stile bw, aggiunti a ogni richiesta che lo usa.
BW_POSITIVE = ["monochrome", "greyscale", "manga", "screentone", "lineart"]
BW_NEGATIVE = ["color"]

# Seed massimo accettato dal KSampler di ComfyUI.
MAX_SEED = 2**64 - 1


class _RequestModel(BaseModel):
    """Base della richiesta e delle sue parti: un campo sconosciuto è un errore."""

    model_config = ConfigDict(extra="forbid")


class Lora(_RequestModel):
    """LoRA da applicare: name è il file in models_dir/loras senza .safetensors."""

    name: str
    weight: float = 1.0


class ControlNet(_RequestModel):
    """Immagine guida per ControlNet (posa, linee o profondità)."""

    type: Literal["openpose", "lineart", "depth"]
    image: Path
    strength: float = 1.0


class IPAdapter(_RequestModel):
    """Immagine di riferimento per IP-Adapter."""

    image: Path
    weight: float = 1.0


class Region(_RequestModel):
    """Zona dell'immagine con prompt e LoRA propri, per tenere separati più personaggi."""

    position: Literal["left", "center", "right"]
    prompt: str
    loras: list[Lora] = []


class GenRequest(_RequestModel):
    """Tutto ciò che determina un'immagine, tranne il contenuto dei modelli."""

    prompt: str
    negative: str = ""
    # None = nessun tag di stile, per i dataset a colori dei personaggi (punto 5).
    style: Literal["bw"] | None = "bw"
    # Nome in models.yaml.
    checkpoint: str
    loras: list[Lora] = []
    seed: int = Field(ge=0, le=MAX_SEED)
    sampler: str = "euler_ancestral"
    scheduler: str = "normal"
    steps: int = Field(28, ge=1)
    cfg: float = 5.0
    # Il modello lavora su blocchi di 8 pixel.
    width: int = Field(1024, ge=16, multiple_of=8)
    height: int = Field(1024, ge=16, multiple_of=8)
    # ipadapter vale da solo o con un controlnet openpose, che vale anche con delle LoRA; le altre
    # combinazioni e regions fanno già parte della richiesta, ma i loro workflow arrivano al punto 7.
    controlnet: ControlNet | None = None
    ipadapter: IPAdapter | None = None
    regions: list[Region] | None = None


@dataclass
class Generated:
    """Immagine generata, con i metadati in un .json accanto; cached se esisteva già."""

    path: Path
    cached: bool


def _tags(text: str, extra: list[str]) -> str:
    """Riscrive i tag con spaziatura uniforme, preceduti da quelli di extra non già presenti."""
    tags = [" ".join(t.split()) for t in text.split(",") if t.strip()]
    return ", ".join([t for t in extra if t not in tags] + tags)


def normalize(request: GenRequest) -> GenRequest:
    """Forma unica delle richieste equivalenti: tag di stile inclusi, spazi uniformi, LoRA in ordine di nome."""
    bw = request.style == "bw"
    return request.model_copy(
        update={
            "prompt": _tags(request.prompt, BW_POSITIVE if bw else []),
            "negative": _tags(request.negative, BW_NEGATIVE if bw else []),
            "loras": sorted(request.loras, key=lambda x: (x.name, x.weight)),
        }
    )


def cache_key(request: GenRequest, model_hashes: dict[str, str]) -> str:
    """sha256 della richiesta normalizzata e degli hash di modelli e immagini guida (cartella/nome → sha256)."""
    # exclude_none: un nuovo campo facoltativo non cambierà le chiavi delle immagini già scelte.
    data = {"request": request.model_dump(mode="json", exclude_none=True), "models": model_hashes}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def derive_seed(project: str, page: str, panel: int, variant: int) -> int:
    """Seed di una variante quando la pagina non ne indica uno: sempre lo stesso per gli stessi argomenti."""
    # 32 bit: più che sufficienti e rappresentabili senza perdite anche in JavaScript (review UI).
    digest = hashlib.sha256(json.dumps([project, page, panel, variant]).encode()).digest()
    return int.from_bytes(digest[:4])


def _fill(node, values: dict):
    """Copia di node con ogni segnaposto "{{nome}}" sostituito da values[nome], che conserva il suo tipo."""
    if isinstance(node, dict):
        return {k: _fill(v, values) for k, v in node.items()}
    if isinstance(node, list):
        return [_fill(v, values) for v in node]
    if isinstance(node, str) and node.startswith("{{") and node.endswith("}}"):
        return values[node[2:-2]]
    return node


def _template(name: str) -> Path:
    """File del template di workflow."""
    return WORKFLOWS / f"{name}.json"


def build_workflow(
    request: GenRequest, checkpoint_file: str, guides: dict[str, object] | None = None
) -> tuple[str, dict]:
    """Sceglie il template adatto alla richiesta e lo riempie; restituisce (nome, workflow).

    guides: valori dei segnaposto di IP-Adapter e ControlNet (file dei modelli, immagini, pesi).
    """
    if request.ipadapter:
        name = "ipadapter_pose" if request.controlnet else "ipadapter"
    else:
        name = ("lora_pose" if request.controlnet else "txt2img_lora") if request.loras else "txt2img"
    template = json.loads(_template(name).read_text())
    lora_node = template.pop("lora", None)
    # I segnaposto del template hanno i nomi dei campi della richiesta.
    values = request.model_dump()
    workflow = _fill(template, values | {"checkpoint": checkpoint_file} | (guides or {}))
    # Il template ha un solo nodo LoRA, da cui leggono prompt e campionatore: è l'ultima della
    # catena; le altre sono sue copie, ciascuna collegata alla precedente.
    source = "checkpoint"
    for i, lora in enumerate(request.loras, 1):
        node = _fill(lora_node, {"lora_file": f"{lora.name}.safetensors", "lora_weight": lora.weight})
        node["inputs"] |= {"model": [source, 0], "clip": [source, 1]}
        source = "lora" if i == len(request.loras) else f"lora_{i}"
        workflow[source] = node
    return name, workflow


def _unsupported(request: GenRequest) -> list[str]:
    """Campi della richiesta per cui non c'è ancora un workflow."""
    fields = []
    if request.controlnet and (
        request.controlnet.type != "openpose" or not (request.ipadapter or request.loras)
    ):
        fields.append("controlnet")
    if request.loras and request.ipadapter:
        fields.append("loras con ipadapter")
    if request.regions:
        fields.append("regions")
    return fields


def _guides(
    request: GenRequest, models: list[ModelEntry]
) -> tuple[dict[str, object], dict[str, bytes], dict[str, str]]:
    """Ciò che serve a IP-Adapter e ControlNet: (segnaposto del template, immagini da caricare, hash per la chiave)."""
    values: dict[str, object] = {}
    uploads: dict[str, bytes] = {}
    hashes: dict[str, str] = {}
    folders: list[str] = []
    images: dict[str, Path] = {}
    if request.ipadapter:
        folders += ["ipadapter", "clip_vision"]
        images["ipadapter"] = request.ipadapter.image
        values["ipadapter_weight"] = request.ipadapter.weight
    if request.controlnet:
        folders.append("controlnet")
        images["controlnet"] = request.controlnet.image
        values["controlnet_strength"] = request.controlnet.strength
    for folder in folders:
        # Di ogni tipo si usa il primo modello di models.yaml, come per il checkpoint di `manga gen`.
        entry = next((m for m in models if m.folder == folder), None)
        if entry is None:
            raise ValueError(f"nessun modello {folder} in models.yaml")
        values[f"{folder}_file"] = entry.file
        hashes[f"{folder}/{entry.name}"] = entry.sha256
    for field, path in images.items():
        if not path.is_file():
            raise ValueError(f"immagine {path} mancante")
        data = path.read_bytes()
        # Nella chiave entra il contenuto: un altro canonico ha lo stesso percorso.
        digest = hashlib.sha256(data).hexdigest()
        hashes[f"images/{field}"] = digest
        # Il nome dipende dal contenuto, così non tocca le immagini dell'utente in input/ di ComfyUI.
        values[f"{field}_image"] = f"manga_{digest}.png"
        uploads[f"manga_{digest}.png"] = data
    return values, uploads, hashes


def generate(
    request: GenRequest, cfg: Config, models: list[ModelEntry], out_dir: Path, client: ComfyClient
) -> Generated:
    """Genera l'immagine in out_dir/<chiave>.png con i metadati accanto; se c'è già, non la rigenera."""
    unsupported = _unsupported(request)
    if unsupported:
        raise ValueError(f"controlli non ancora supportati: {', '.join(unsupported)}")
    request = normalize(request)
    checkpoint = next((m for m in models if m.folder == "checkpoints" and m.name == request.checkpoint), None)
    if checkpoint is None:
        raise ValueError(f"checkpoint {request.checkpoint} non presente in models.yaml")
    # Del checkpoint basta l'hash di models.yaml, già verificato dal download; le LoRA si
    # addestrano in locale e il loro si calcola dal file.
    # La cartella nella chiave distingue una LoRA da un checkpoint con lo stesso nome.
    hashes = {f"checkpoints/{checkpoint.name}": checkpoint.sha256}
    for lora in request.loras:
        path = cfg.models_dir / "loras" / f"{lora.name}.safetensors"
        if not path.is_file():
            raise ValueError(f"LoRA {path} mancante")
        hashes[f"loras/{lora.name}"] = sha256_file(path)
    guides, uploads, guide_hashes = _guides(request, models)
    hashes |= guide_hashes

    key = cache_key(request, hashes)
    image, metadata = out_dir / f"{key}.png", out_dir / f"{key}.json"
    if image.exists() and metadata.exists():
        return Generated(image, cached=True)

    name, workflow = build_workflow(request, checkpoint.file, guides)
    start = time.monotonic()
    data = client.run(workflow, uploads)[0]
    seconds = time.monotonic() - start
    out_dir.mkdir(parents=True, exist_ok=True)
    image.write_bytes(data)
    # I metadati si scrivono per ultimi: senza di essi l'immagine è considerata incompleta.
    metadata.write_text(
        json.dumps(
            {
                "key": key,
                "request": request.model_dump(mode="json"),
                # Oltre ai modelli, le immagini guida (images/…).
                "models": hashes,
                # L'hash del template dice con quale versione del workflow è stata fatta.
                "workflow": {"name": name, "sha256": sha256_file(_template(name))},
                "seconds": round(seconds, 2),
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    return Generated(image, cached=False)
