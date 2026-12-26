"""Esportazione del capitolo: le pagine finali raccolte in PNG, PDF e CBZ."""

import re
import shutil
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import img2pdf

from manga.project import MangaProject

FORMATS = ("png", "pdf", "cbz")


def select_pages(project: MangaProject, pages: str | None) -> list[str]:
    """Nomi delle pagine da esportare, in ordine; pages è "3" o "1-10", coi numeri dei nomi (p003 → 3)."""
    if not project.pages:
        raise ValueError(f"nessuna pagina in {project.root / 'pages'}")
    if pages is None:
        return list(project.pages)
    match = re.fullmatch(r"(\d+)(?:-(\d+))?", pages)
    if not match:
        raise ValueError(f"--pages {pages}: usa un numero o un intervallo, es. 1-10")
    first, last = int(match[1]), int(match[2] or match[1])
    if first > last:
        raise ValueError(f"--pages {pages}: l'intervallo è al contrario")
    numbers = {name: int(m[1]) for name in project.pages if (m := re.fullmatch(r"p(\d+)", name))}
    # Devono esistere tutte: altrimenti il capitolo uscirebbe incompleto senza dirlo.
    # Si nomina solo la prima che manca: con 1-999 l'elenco sarebbe illeggibile.
    missing = next((n for n in range(first, last + 1) if n not in numbers.values()), None)
    if missing is not None:
        raise ValueError(f"--pages {pages}: pagina {missing} inesistente in {project.root / 'pages'}")
    return [name for name, number in numbers.items() if first <= number <= last]


def stale_pages(project: MangaProject, names: list[str], layouts_dir: Path) -> list[str]:
    """Pagine da rifare: quelle mancanti o più vecchie dei file da cui dipendono."""
    root, folder = project.root, project.root / "build/pages"
    stale = []
    for name in names:
        # Anche la pagina senza testo: `manga letter` rinnova solo quella finale, sopra disegni magari superati.
        outputs = [folder / f"{name}_art.png", folder / f"{name}.png"]
        sources = [
            root / "project.yaml",
            root / f"pages/{name}.yaml",
            root / "selections.yaml",
            layouts_dir / f"{project.pages[name].layout}.yaml",
        ]
        # selections.yaml manca finché non si sceglie nulla.
        changed = max(path.stat().st_mtime for path in sources if path.exists())
        if any(not path.is_file() or path.stat().st_mtime < changed for path in outputs):
            stale.append(name)
    return stale


def _comic_info(project: MangaProject) -> bytes:
    """ComicInfo.xml, da cui i lettori di fumetti ricavano titolo e verso di lettura."""
    info = ElementTree.Element("ComicInfo")
    ElementTree.SubElement(info, "Title").text = project.project.title
    rtl = project.project.reading_direction == "rtl"
    ElementTree.SubElement(info, "Manga").text = "YesAndRightToLeft" if rtl else "Yes"
    return ElementTree.tostring(info, encoding="utf-8", xml_declaration=True)


def _export_png(pages: list[Path], folder: Path) -> None:
    """Copia le pagine in folder, al posto di quelle di un'esportazione precedente."""
    folder.mkdir(exist_ok=True)
    for old in folder.glob("*.png"):
        old.unlink()
    for page in pages:
        shutil.copyfile(page, folder / page.name)


def _export_pdf(project: MangaProject, pages: list[Path], path: Path) -> None:
    """Un foglio per pagina, alle dimensioni fisiche di project.yaml e senza ricomprimere le immagini."""
    page = project.project.page
    size = img2pdf.mm_to_pt(page.width_mm), img2pdf.mm_to_pt(page.height_mm)
    # Senza data di creazione e col motore interno il file è identico a parità di pagine: con pikepdf,
    # img2pdf 0.6.3 ci scrive un identificativo che cambia ogni volta.
    data = img2pdf.convert(
        [str(p) for p in pages],
        layout_fun=img2pdf.get_layout_fun(size),
        nodate=True,
        engine=img2pdf.Engine.internal,
    )
    path.write_bytes(data)


def _export_cbz(project: MangaProject, pages: list[Path], path: Path) -> None:
    """Archivio con ComicInfo.xml e le pagine numerate di seguito: i lettori le ordinano per nome."""
    # Senza compressione: i PNG lo sono già. ZipInfo usa una data fissa: a parità di pagine il file è identico.
    with zipfile.ZipFile(path, "w") as cbz:
        cbz.writestr(zipfile.ZipInfo("ComicInfo.xml"), _comic_info(project))
        for n, page in enumerate(pages, 1):
            cbz.writestr(zipfile.ZipInfo(f"{n:03}.png"), page.read_bytes())


def export_chapter(project: MangaProject, names: list[str], formats: list[str]) -> list[Path]:
    """Esporta le pagine già pronte in build/export/; restituisce un file o una cartella per formato."""
    pages = [project.root / f"build/pages/{name}.png" for name in names]
    folder = project.root / "build/export"
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for format_ in formats:
        if format_ == "png":
            path = folder / "png"
            _export_png(pages, path)
        elif format_ == "pdf":
            path = folder / f"{project.root.name}.pdf"
            _export_pdf(project, pages, path)
        else:
            path = folder / f"{project.root.name}.cbz"
            _export_cbz(project, pages, path)
        paths.append(path)
    return paths
