"""Composizione della pagina senza testo dalle vignette scelte."""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from manga.comfy.client import ComfyClient
from manga.compose.screentone import LINES_PER_INCH, screentone
from manga.config import ModelEntry
from manga.project import MangaProject
from manga.selections import Entry, load_selections

WORKFLOW = Path(__file__).parent.parent / "workflows/upscale.json"

_MM_PER_INCH = 25.4


def upscale(source: Path, folder: Path, models: list[ModelEntry], client: ComfyClient) -> Path:
    """Ingrandisce un'immagine 4 volte con ComfyUI, in folder; se è già stata fatta, la riusa."""
    model = next((m for m in models if m.folder == "upscale"), None)
    if model is None:
        raise ValueError("nessun modello upscale in models.yaml")
    data = source.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    # Riusare il file rende la pagina ripetibile: la GPU può dare differenze minime da una volta all'altra.
    path = folder / f"{hashlib.sha256(f'{digest} {model.sha256}'.encode()).hexdigest()}.png"
    if not path.exists():
        # Il nome dipende dal contenuto, così non tocca le immagini dell'utente in input/ di ComfyUI.
        upload = f"manga_{digest}.png"
        workflow = json.loads(WORKFLOW.read_text())
        workflow["panel"]["inputs"]["image"] = upload
        workflow["model"]["inputs"]["model_name"] = model.file
        image = client.run(workflow, {upload: data})[0]
        folder.mkdir(parents=True, exist_ok=True)
        # Scrittura in due passi: un'interruzione a metà lascerebbe un file rotto da riusare.
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(image)
        tmp.replace(path)
    return path


def crop_box(
    image: tuple[int, int], size: tuple[int, int], focus: tuple[float, float]
) -> tuple[float, float, float, float]:
    """Parte di un'immagine (dimensioni) che riempie size: sinistra, alto, destra, basso, nei suoi pixel."""
    scale = max(size[0] / image[0], size[1] / image[1])
    box = []
    for full, target, center in zip(image, size, focus):
        kept = min(target / scale, full)
        # Vicino ai bordi il punto non può stare al centro: il ritaglio non esce dall'immagine.
        box.append((min(max(center * full - kept / 2, 0), full - kept), kept))
    (x, width), (y, height) = box
    return x, y, x + width, y + height


def cover(image: Image.Image, size: tuple[int, int], focus: tuple[float, float]) -> Image.Image:
    """Riempie size con l'immagine, tagliando ciò che avanza; focus (da 0 a 1) è il punto da tenere al centro."""
    return image.resize(size, Image.Resampling.LANCZOS, box=crop_box(image.size, size, focus))


def cell_points(project: MangaProject, page_name: str, cell: int) -> list[tuple[int, int]]:
    """Vertici di una cella in pixel della pagina, nel verso di lettura del progetto."""
    settings = project.project
    width, height = settings.page.size_px()
    layout = project.layouts[project.pages[page_name].layout].with_margin(settings.page)
    points = [(round(x * width), round(y * height)) for x, y in layout.cells[cell - 1].polygon]
    if settings.reading_direction == "ltr":
        # I template sono scritti per la lettura giapponese: si specchiano le celle, non i disegni.
        points = [(width - x, y) for x, y in points]
    return points


def chosen_images(project: MangaProject, page_name: str) -> dict[int, Path]:
    """Immagine scelta di ogni vignetta della pagina: cella → file."""
    if page_name not in project.pages:
        raise ValueError(f"pagina {page_name} inesistente in {project.root / 'pages'}")
    selections = load_selections(project.root)
    ids = {p.cell: f"panels/{page_name}/{p.cell}" for p in project.pages[page_name].panels}
    chosen = {cell: selections.get(id_, Entry()).chosen for cell, id_ in ids.items()}
    name = project.root.name
    if missing := [ids[cell] for cell, choices in chosen.items() if not choices]:
        raise ValueError(
            f"vignette senza scelta: {', '.join(missing)} (manga review {name} --target panels/{page_name})"
        )
    images = {cell: project.root / choices[0].file for cell, choices in chosen.items()}
    # build/ non è versionata: la scelta può esserci senza l'immagine, che si rigenera col suo seed.
    if lost := [ids[cell] for cell, path in images.items() if not path.is_file()]:
        raise ValueError(f"immagini scelte mancanti: {', '.join(lost)} (manga render {name} {page_name})")
    return images


def compose_page(project: MangaProject, page_name: str, enlarge: Callable[[Path], Path]) -> Path:
    """Compone la pagina in build/pages/<pagina>_art.png; enlarge ingrandisce un'immagine e ne dà il nuovo file."""
    images = chosen_images(project, page_name)
    page, settings = project.pages[page_name], project.project
    border = round(settings.page.border_mm / _MM_PER_INCH * settings.page.dpi)
    sheet = Image.new("L", settings.page.size_px(), 255)
    for panel in page.panels:
        points = cell_points(project, page_name, panel.cell)
        left, top = min(x for x, _ in points), min(y for _, y in points)
        size = (max(x for x, _ in points) - left, max(y for _, y in points) - top)
        points = [(x - left, y - top) for x, y in points]
        with Image.open(enlarge(images[panel.cell])) as image:
            art = cover(image.convert("L"), size, panel.focus)
        if panel.screentone:
            pitch = settings.page.dpi / LINES_PER_INCH
            art = Image.fromarray(screentone(np.asarray(art), pitch, settings.screentone))
        if border:
            # Doppio spessore: la metà esterna cade fuori dalla maschera, e gli angoli restano netti.
            ImageDraw.Draw(art).line([*points, *points[:2]], fill=0, width=2 * border, joint="curve")
        mask = Image.new("1", size)
        ImageDraw.Draw(mask).polygon(points, fill=1)
        sheet.paste(art, (left, top), mask)
    path = project.root / f"build/pages/{page_name}_art.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path, dpi=(settings.page.dpi, settings.page.dpi))
    return path
