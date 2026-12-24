"""Richieste di generazione delle vignette di una pagina e scelta di quelle da fare."""

import hashlib
import math
from collections.abc import Sequence
from pathlib import Path

from manga.characters.sheet import POSE_STRENGTH
from manga.generate import ControlNet, GenRequest, IPAdapter, Lora, Region, derive_seed
from manga.panels.prompt import panel_prompts
from manga.panels.regions import bands, place_pose
from manga.poses import draw, load_pose
from manga.project import MangaProject
from manga.schema.page import Page, Panel
from manga.schema.prop import Prop
from manga.selections import Choice, Entry

# Formati da circa un megapixel su cui SDXL è stato addestrato; valgono anche in verticale.
_LANDSCAPE = [(1024, 1024), (1152, 896), (1216, 832), (1344, 768), (1536, 640)]
BUCKETS = _LANDSCAPE + [(h, w) for w, h in _LANDSCAPE[1:]]

# Basso: del luogo servono l'atmosfera e gli arredi, senza coprire i personaggi.
LOCATION_WEIGHT = 0.3

# Inquadrature in cui i volti sono piccoli e il modello li disegna male.
FACE_DETAIL_SHOTS = {"wide", "full-body"}

_LEFT_TO_RIGHT = ["left", "center", "right"]


def bucket(width: int, height: int) -> tuple[int, int]:
    """Formato SDXL con le proporzioni più vicine a quelle della cella; il ritaglio esatto si fa in impaginazione."""
    # Logaritmo: due volte più largo e due volte più alto distano uguale.
    return min(BUCKETS, key=lambda b: abs(math.log(b[0] / b[1]) - math.log(width / height)))


def _lora(sheet: Prop) -> Lora | None:
    """LoRA approvata nella scheda, come la chiama il motore."""
    return Lora(name=f"{sheet.lora.name}_v{sheet.lora.version}", weight=sheet.lora.weight) if sheet.lora else None


def panels_to_render(
    root: Path, page_name: str, page: Page, selections: dict[str, Entry], only: int | None = None
) -> list[Panel]:
    """Vignette da generare: quelle senza una scelta, oppure solo quella indicata, anche se già scelta."""
    if only is not None:
        panels = [p for p in page.panels if p.cell == only]
        if not panels:
            raise ValueError(f"vignetta {only} inesistente in {page_name}")
        return panels

    def done(panel: Panel) -> bool:
        """La scelta c'è e la sua immagine anche: build/ non è versionata e può mancare."""
        entry = selections.get(f"panels/{page_name}/{panel.cell}", Entry())
        return any((root / c.file).exists() for c in entry.chosen)

    return [p for p in page.panels if not done(p)]


def panel_requests(
    project: MangaProject, page_name: str, panel: Panel, variants: int, poses_dir: Path, chosen: Sequence[Choice] = ()
) -> list[GenRequest]:
    """Una richiesta per variante; chosen sono le scelte già fatte, i cui seed si aggiungono in testa.

    Scrive in build/poses/ lo scheletro della vignetta, se qualcuno ha una posa della libreria.
    """
    layout = project.layouts[project.pages[page_name].layout].with_margin(project.project.page)
    cell = layout.cells[panel.cell - 1]
    width, height = bucket(*cell.size_px(project.project.page))
    poses = {p.stem for p in poses_dir.glob("*.json")}
    prompts = panel_prompts(project, panel, poses)
    people = panel.characters
    sheets = [project.props[p] for p in panel.props]

    regions = None
    if len(people) > 1:
        # Una fascia a testa: a parità di position vale l'ordine della pagina.
        order = sorted(range(len(people)), key=lambda i: _LEFT_TO_RIGHT.index(people[i].position))
        people = [people[i] for i in order]
        areas = bands(width, len(people))
        regions = [
            Region(
                x=x,
                width=w,
                prompt=prompts.characters[i][0],
                negative=prompts.characters[i][1],
                lora=_lora(project.characters[panel.characters[i].id]),
            )
            for i, (x, w) in zip(order, areas)
        ]
    else:
        areas = [(0, width)] * len(people)
        sheets = [project.characters[pc.id] for pc in people] + sheets

    skeletons = [
        # Nella propria fascia ognuno sta al centro; da solo, position dice dove metterlo.
        place_pose(load_pose(poses_dir / f"{pc.pose}.json"), area, height, "center" if regions else pc.position)
        for pc, area in zip(people, areas)
        if pc.pose in poses
    ]
    controlnet = None
    if skeletons:
        skeleton = draw(skeletons, (width, height))
        # Il nome dipende dal contenuto: "Rigenera" su una variante vecchia ritrova lo scheletro di allora.
        name = hashlib.sha256(skeleton.tobytes()).hexdigest()
        image = project.root / f"build/poses/{name}.png"
        image.parent.mkdir(parents=True, exist_ok=True)
        skeleton.save(image)
        controlnet = ControlNet(type="openpose", image=image, strength=POSE_STRENGTH)

    references = project.locations[panel.location].references if panel.location else []
    if panel.seed is not None:
        seeds = [panel.seed + i for i in range(variants)]
    else:
        seeds = [derive_seed(project.root.name, page_name, panel.cell, i) for i in range(variants)]
    return [
        GenRequest(
            prompt=prompts.prompt,
            negative=prompts.negative,
            checkpoint=project.project.checkpoint,
            loras=[lora for lora in map(_lora, sheets) if lora],
            seed=seed,
            width=width,
            height=height,
            controlnet=controlnet,
            ipadapter=IPAdapter(image=project.root / references[0], weight=LOCATION_WEIGHT) if references else None,
            regions=regions,
            # None e non False: le richieste senza rifinitura restano uguali a quelle di prima.
            face_detail=True if people and panel.shot in FACE_DETAIL_SHOTS else None,
        )
        for seed in dict.fromkeys([c.seed for c in chosen] + seeds)
    ]
