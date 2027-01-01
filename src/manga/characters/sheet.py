"""Model sheet di un personaggio o oggetto: candidati, ritratto canonico e dataset per la LoRA."""

import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from ruamel.yaml import YAML

from manga.generate import ControlNet, GenRequest, IPAdapter, derive_seed
from manga.project import ProjectError, load_yaml
from manga.schema import ID_PATTERN
from manga.schema.character import Character
from manga.schema.prop import Prop
from manga.selections import Entry, load_selections

CANDIDATES = 12
# Immagini per ogni inquadratura, con seed diversi: 20 × 2 per un personaggio, 10 × 2 per un oggetto.
PER_SHOT = 2
# Meno immagini coerenti di così non bastano ad addestrare la LoRA.
MIN_CHOSEN = {"characters": 15, "props": 10}

# Quadrato: IP-Adapter ritaglia il centro del canonico, e di un ritratto verticale taglierebbe la testa.
CANONICAL_SIZE = (1024, 1024)
# Come gli scheletri di assets/poses/: con proporzioni diverse ComfyUI li ritaglierebbe.
DATASET_SIZE = (832, 1216)

# Quanto contano canonico e scheletro: il primo lascia spazio alle espressioni e agli abiti del prompt.
IPADAPTER_WEIGHT = 0.6
POSE_STRENGTH = 0.8
# Con NoobAI-XL 1.1 il peso standard satura i colori e impone la posa del ritratto.
NOOBAI_CHARACTER_WEIGHT = 0.2
FOOTWEAR = re.compile(r"\b(sneakers|shoes|boots|sandals|loafers|heels)$", re.IGNORECASE)

QUALITY = ["masterpiece", "best quality"]
WHITE = ["simple background", "white background"]
# Dataset a colori: si impara meglio l'aspetto, il bianco e nero si applica solo nelle vignette.
NEGATIVE = ["monochrome", "greyscale", "lowres", "worst quality", "multiple views", "text", "watermark"]

_FRONT = ["upper body", "straight-on", "looking at viewer"]


@dataclass(frozen=True)
class DatasetShot:
    """Inquadratura del dataset: tag e, per i personaggi, scheletro di assets/poses/."""

    tags: list[str]
    pose: str | None = None


# L'ordine entra nel seed: aggiungere inquadrature solo in fondo.
CHARACTER_SHOTS = [
    # Viste
    DatasetShot(_FRONT, "busto-fronte"),
    DatasetShot(["upper body", "from side", "profile"], "profilo-sx"),
    DatasetShot(["upper body", "from side", "profile"], "profilo-dx"),
    DatasetShot(["upper body", "three quarter view"], "tre-quarti-sx"),
    DatasetShot(["upper body", "three quarter view"], "tre-quarti-dx"),
    DatasetShot(["full body", "standing", "from behind", "facing away"], "retro"),
    DatasetShot(["full body", "standing", "looking at viewer"], "figura-intera"),
    # Espressioni: neutra, felice, arrabbiata, triste, sorpresa, imbarazzata
    DatasetShot([*_FRONT, "expressionless", "closed mouth"], "busto-fronte"),
    DatasetShot([*_FRONT, "happy", "smile", "open mouth"], "busto-fronte"),
    DatasetShot([*_FRONT, "angry", "v-shaped eyebrows"], "busto-fronte"),
    DatasetShot([*_FRONT, "sad", "frown"], "busto-fronte"),
    DatasetShot([*_FRONT, "surprised", "wide-eyed", "open mouth"], "busto-fronte"),
    DatasetShot([*_FRONT, "embarrassed", "blush"], "busto-fronte"),
    # Pose
    DatasetShot(["full body", "sitting", "on chair"], "seduto"),
    DatasetShot(["full body", "walking", "from side"], "camminata"),
    DatasetShot(["full body", "running", "from side"], "corsa"),
    DatasetShot(["full body", "standing", "crossed arms"], "braccia-conserte"),
    DatasetShot(["full body", "standing", "waving"], "saluto"),
    DatasetShot(["full body", "kneeling"], "inginocchiato"),
    DatasetShot(["full body", "standing", "hands on own hips"], "mani-fianchi"),
]

PROP_SHOTS = [
    DatasetShot(["straight-on"]),
    DatasetShot(["from side"]),
    DatasetShot(["from behind"]),
    DatasetShot(["from above"]),
    DatasetShot(["from below"]),
    DatasetShot(["three quarter view"]),
    DatasetShot(["three quarter view", "from above"]),
    DatasetShot(["dutch angle"]),
    DatasetShot(["close-up"]),
    DatasetShot(["lying on surface"]),
]


@dataclass
class Sheet:
    """Scheda di un personaggio o oggetto; kind è la sua cartella: characters o props."""

    kind: str
    data: Prop

    @property
    def element(self) -> str:
        """Percorso in build/, inizio degli id dei suoi elementi da scegliere."""
        return f"{self.kind}/{self.data.id}"


def load_sheet(root: Path, id_: str) -> Sheet:
    """Carica la scheda con quell'id, personaggio o oggetto."""
    # L'id diventa un percorso: non deve uscire dal progetto.
    if not re.fullmatch(ID_PATTERN, id_):
        raise ValueError(f"id non valido: {id_} (solo minuscole, cifre, - e _)")
    models = {"characters": Character, "props": Prop}
    kinds = [kind for kind in models if (root / kind / f"{id_}.yaml").exists()]
    if not kinds:
        raise ValueError(f"nessuna scheda {id_}.yaml in {root / 'characters'} o {root / 'props'}")
    if len(kinds) > 1:
        # Lo stesso id sarebbe anche il trigger e il file di due LoRA diverse.
        raise ValueError(f"{id_} è sia un personaggio sia un oggetto: cambia uno dei due id")
    path = root / kinds[0] / f"{id_}.yaml"
    errors: list[str] = []
    data, _ = load_yaml(path, models[kinds[0]], errors)
    if data is None:
        raise ProjectError(errors)
    if data.id != id_:
        raise ProjectError([f"{path}: id: {data.id} diverso dal nome del file ({id_})"])
    return Sheet(kinds[0], data)


def outfits(sheet: Sheet) -> list[list[str]]:
    """Tag di ogni outfit; uno solo, vuoto, se la scheda non ne ha."""
    return list(getattr(sheet.data, "outfits", {}).values()) or [[]]


def _prompts(sheet: Sheet, outfit: list[str], tags: list[str]) -> dict[str, str]:
    """Prompt positivo e negativo di un'immagine della scheda, con i tag dell'inquadratura."""
    subject = ["solo"] if sheet.kind == "characters" else ["no humans", "still life"]
    positive = [*QUALITY, *subject, *sheet.data.appearance, *sheet.data.marks, *outfit, *tags, *WHITE]
    return {"prompt": ", ".join(positive), "negative": ", ".join([*NEGATIVE, *sheet.data.negative])}


def candidate_requests(project: str, sheet: Sheet, checkpoint: str) -> list[GenRequest]:
    """Ritratti tra cui scegliere il canonico: stessa richiesta, seed diversi, primo outfit della scheda."""
    prompts = _prompts(sheet, outfits(sheet)[0], _FRONT if sheet.kind == "characters" else ["straight-on"])
    width, height = CANONICAL_SIZE
    return [
        GenRequest(
            **prompts,
            style=None,
            checkpoint=checkpoint,
            seed=derive_seed(project, f"{sheet.element}/candidates", 0, i),
            width=width,
            height=height,
        )
        for i in range(CANDIDATES)
    ]


def dataset_requests(
    project: str, sheet: Sheet, checkpoint: str, canonical: Path, poses: Path
) -> list[GenRequest]:
    """Piano del dataset: ogni inquadratura PER_SHOT volte, con l'aspetto preso dal canonico."""
    clothes = outfits(sheet)
    is_character = sheet.kind == "characters"
    width, height = DATASET_SIZE if is_character else CANONICAL_SIZE
    weight = NOOBAI_CHARACTER_WEIGHT if is_character and checkpoint == "noobai-xl-1.1" else IPADAPTER_WEIGHT
    requests = []
    for i, shot in enumerate(CHARACTER_SHOTS if is_character else PROP_SHOTS):
        for variant in range(PER_SHOT):
            # Gli outfit si alternano, così la LoRA non lega il personaggio a un solo abito.
            outfit = clothes[(i + variant) % len(clothes)]
            # Fuori campo, le scarpe richieste nel prompt possono comparire in mano al personaggio.
            if "upper body" in shot.tags:
                outfit = [tag for tag in outfit if not FOOTWEAR.search(tag)]
            requests.append(
                GenRequest(
                    **_prompts(sheet, outfit, shot.tags),
                    style=None,
                    checkpoint=checkpoint,
                    seed=derive_seed(project, f"{sheet.element}/dataset", i, variant),
                    width=width,
                    height=height,
                    ipadapter=IPAdapter(image=canonical, weight=weight),
                    controlnet=ControlNet(type="openpose", image=poses / f"{shot.pose}.png", strength=POSE_STRENGTH)
                    if shot.pose
                    else None,
                )
            )
    return requests


def write_field(root: Path, sheet: Sheet, field: str, value: object) -> None:
    """Scrive un campo nella scheda, conservando commenti e ordine dei campi.

    L'indentazione degli elenchi su più righe può cambiare: ruamel usa la sua per tutto il file.
    """
    path = root / sheet.kind / f"{sheet.data.id}.yaml"
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.width = 4096  # non spezza le righe lunghe dell'utente
    data = yaml.load(path)
    data[field] = value
    # Scrittura in due passi: un'interruzione a metà non perde la scheda.
    tmp = path.with_name(f"{path.name}.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        yaml.dump(data, f)
    tmp.replace(path)


def fix_canonical(root: Path, sheet: Sheet) -> Path:
    """Copia il candidato scelto in selected/canonical.png e lo registra nella scheda."""
    chosen = load_selections(root).get(f"{sheet.element}/candidates", Entry()).chosen
    if not chosen:
        raise ValueError(
            f"scegli prima il ritratto canonico: manga review {root.name} --target {sheet.element}/candidates"
        )
    source = root / chosen[0].file
    if not source.is_file():
        # build/ non è versionata. Il comando rifà solo i primi candidati, e solo se la scheda è la stessa.
        raise ValueError(
            f"{source} mancante: rilancia manga character candidates {root.name} {sheet.data.id}; se il ritratto "
            'era stato aggiunto con "Rigenera", aggiungilo di nuovo dalla pagina, oppure scegline un altro'
        )
    canonical = f"build/{sheet.element}/selected/canonical.png"
    (root / canonical).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, root / canonical)
    if sheet.data.canonical_image != canonical:
        write_field(root, sheet, "canonical_image", canonical)
    return root / canonical


def select_dataset(root: Path, sheet: Sheet, current: set[str]) -> int:
    """Copia in selected/ le immagini scelte del dataset e ne restituisce il numero; 0 se nessuna è valida.

    current: chiavi delle immagini del piano attuale. Le scelte fatte su un piano precedente (altro
    canonico o scheda modificata) si ignorano: mescolerebbero due aspetti diversi.
    """
    selected = root / "build" / sheet.element / "selected"
    # Si svuota prima dei controlli: le scelte tolte, o troppo poche, non devono restare per l'addestramento.
    for old in selected.glob("*.png"):
        if old.name != "canonical.png":
            old.unlink()
    chosen = load_selections(root).get(f"{sheet.element}/dataset", Entry()).chosen
    valid = [c for c in chosen if c.key in current]
    if not valid:
        return 0
    minimum = MIN_CHOSEN[sheet.kind]
    if len(valid) < minimum:
        ignored = len(chosen) - len(valid)
        detail = f" ({ignored} ignorate: fatte con un canonico o una scheda precedenti)" if ignored else ""
        raise ValueError(f"{len(valid)} immagini scelte{detail}: ne servono almeno {minimum}")
    for choice in valid:
        shutil.copy(root / choice.file, selected)
    return len(valid)
