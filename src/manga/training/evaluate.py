"""Prova di una LoRA su inquadrature fisse e approvazione nella scheda."""

import re
from pathlib import Path

from manga.characters.sheet import (
    CANONICAL_SIZE,
    DATASET_SIZE,
    FOOTWEAR,
    NEGATIVE,
    POSE_STRENGTH,
    QUALITY,
    WHITE,
    DatasetShot,
    Sheet,
    outfits,
    write_field,
)
from manga.generate import ControlNet, GenRequest, Lora, derive_seed
from manga.training.caption import COUNT
from manga.training.train import trained_lora

# Peso con cui si prova la LoRA, e che l'approvazione scrive nella scheda.
WEIGHT = 1.0

# Si guarda la fine del tag per conservare capi come "jeans jacket".
LOWER_BODY = re.compile(r"\b(jeans|pants|trousers|shorts|leggings|skirt|miniskirt|tights|socks|stockings)$", re.I)

# Sempre le stesse, come i seed: due versioni si confrontano a parità di tutto il resto.
CHARACTER_SHOTS = [
    DatasetShot(["upper body", "straight-on", "looking at viewer"], "busto-fronte"),
    DatasetShot(["upper body", "from side", "profile"], "profilo-sx"),
    DatasetShot(["full body", "standing", "looking at viewer"], "figura-intera"),
    DatasetShot(["full body", "running", "from side"], "corsa"),
]
# Gli scheletri sono di persone: un oggetto si prova da più angolazioni.
PROP_SHOTS = [
    DatasetShot(["straight-on"]),
    DatasetShot(["from side"]),
    DatasetShot(["from above"]),
    DatasetShot(["three quarter view"]),
]


def evaluation_requests(project: str, sheet: Sheet, checkpoint: str, version: int, poses: Path) -> list[GenRequest]:
    """Immagini di prova della versione, a colori su sfondo bianco come il canonico con cui si confrontano."""
    is_character = sheet.kind == "characters"
    width, height = DATASET_SIZE if is_character else CANONICAL_SIZE
    clothes = outfits(sheet)
    # I tratti della scheda non si scrivono: devono uscire dal solo trigger, altrimenti non si prova la LoRA.
    counts = [t for t in sheet.data.appearance if COUNT.fullmatch(t) and t != "solo"]
    subject = [*counts, "solo"] if is_character else ["no humans"]
    requests = []
    for i, shot in enumerate(CHARACTER_SHOTS if is_character else PROP_SHOTS):
        outfit = clothes[i % len(clothes)]
        if "upper body" in shot.tags:
            # Chiedere di mostrare anche gambe e piedi può alterare la posa del busto.
            outfit = [tag for tag in outfit if not FOOTWEAR.search(tag) and not LOWER_BODY.search(tag)]
        tags = [*QUALITY, sheet.data.id, *subject, *outfit, *shot.tags, *WHITE]
        requests.append(
            GenRequest(
                prompt=", ".join(tags),
                negative=", ".join([*NEGATIVE, *sheet.data.negative]),
                style=None,
                checkpoint=checkpoint,
                loras=[Lora(name=f"{sheet.data.id}_v{version}", weight=WEIGHT)],
                seed=derive_seed(project, f"{sheet.element}/lora", i, 0),
                width=width,
                height=height,
                controlnet=ControlNet(type="openpose", image=poses / f"{shot.pose}.png", strength=POSE_STRENGTH)
                if shot.pose
                else None,
            )
        )
    return requests


def approve(root: Path, sheet: Sheet, models_dir: Path, version: int) -> None:
    """Scrive la versione nella scheda: da qui in poi le vignette usano quella."""
    id_ = sheet.data.id
    trained_lora(models_dir, root.name, id_, version)
    # Il peso riparte sempre da WEIGHT, anche se era stato ritoccato a mano.
    write_field(root, sheet, "lora", {"name": id_, "version": version, "trigger": id_, "weight": WEIGHT})
