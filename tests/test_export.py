"""Test dell'esportazione: pagine da rifare, intervallo, PNG, PDF e CBZ."""

import io
import os
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pikepdf
import pytest
from PIL import Image

from manga.export import export_chapter, select_pages, stale_pages
from manga.project import MangaProject, load_project

LAYOUTS = Path(__file__).resolve().parent.parent / "assets/layouts"


def make_project(tmp_path, names=("p001", "p002", "p010"), extra: str = "") -> MangaProject:
    """Progetto con le pagine finali già pronte e più recenti dei file YAML; la n-esima è grigia 20·n."""
    root = tmp_path / "prova"
    (root / "pages").mkdir(parents=True)
    (root / "build/pages").mkdir(parents=True)
    (root / "project.yaml").write_text(f"title: Tè & <spade>\npage: {{dpi: 100}}\n{extra}")
    (root / "selections.yaml").write_text("{}\n")
    for n, name in enumerate(names, 1):
        (root / f"pages/{name}.yaml").write_text("layout: splash\npanels: [{cell: 1, shot: wide}]\n")
        for file in (f"{name}_art.png", f"{name}.png"):
            Image.new("L", (504, 717), 20 * n).save(root / "build/pages" / file)
    for path in [*root.glob("*.yaml"), *root.glob("pages/*.yaml")]:
        os.utime(path, (1000, 1000))
    return load_project(root, LAYOUTS)


# --- scelta delle pagine -----------------------------------------------------------


@pytest.mark.parametrize(
    "pages, expected",
    [(None, ["p001", "p002", "p010"]), ("2", ["p002"]), ("1-2", ["p001", "p002"]), ("10", ["p010"])],
)
def test_select_pages(tmp_path, pages, expected):
    """I numeri sono quelli dei nomi dei file, non le posizioni; senza intervallo, tutte in ordine."""
    assert select_pages(make_project(tmp_path), pages) == expected


@pytest.mark.parametrize(
    "pages, message",
    [
        ("1-999", "pagina 3 inesistente"),
        ("3", "pagina 3 inesistente"),
        ("0-2", "pagina 0 inesistente"),
        ("2-1", "2-1"),
        ("a-b", "a-b"),
        ("1,2", "1,2"),
    ],
)
def test_select_pages_errors(tmp_path, pages, message):
    """Ogni numero deve esistere: altrimenti il capitolo uscirebbe incompleto senza dirlo."""
    with pytest.raises(ValueError, match=message):
        select_pages(make_project(tmp_path), pages)


def test_select_pages_other_names(tmp_path):
    """Un file che non si chiama pNNN esce solo senza --pages."""
    project = make_project(tmp_path, ("p001", "p001b", "p002"))
    assert select_pages(project, None) == ["p001", "p001b", "p002"]
    assert select_pages(project, "1-2") == ["p001", "p002"]


def test_select_pages_empty(tmp_path):
    """Un progetto senza pagine non ha nulla da esportare."""
    with pytest.raises(ValueError, match="nessuna pagina"):
        select_pages(make_project(tmp_path, ()), None)


# --- pagine da rifare --------------------------------------------------------------


def test_stale_pages_none(tmp_path):
    """Pagine più recenti dei loro file: niente da rifare, anche senza selections.yaml."""
    project = make_project(tmp_path)
    assert stale_pages(project, list(project.pages), LAYOUTS) == []
    (project.root / "selections.yaml").unlink()
    assert stale_pages(project, list(project.pages), LAYOUTS) == []


@pytest.mark.parametrize("file", ["project.yaml", "selections.yaml", "pages/p002.yaml"])
def test_stale_pages_changed(tmp_path, file):
    """Una pagina modificata riguarda solo sé stessa; impostazioni e scelte, tutte."""
    project = make_project(tmp_path)
    os.utime(project.root / file, (4e9, 4e9))
    expected = ["p002"] if file.startswith("pages") else ["p001", "p002", "p010"]
    assert stale_pages(project, list(project.pages), LAYOUTS) == expected


def test_stale_pages_layout(tmp_path):
    """Anche il template di layout è uno dei file della pagina."""
    layouts = tmp_path / "layouts"
    layouts.mkdir()
    (layouts / "splash.yaml").touch()
    os.utime(layouts / "splash.yaml", (4e9, 4e9))
    assert stale_pages(make_project(tmp_path), ["p001"], layouts) == ["p001"]


def test_stale_pages_missing_or_old_art(tmp_path):
    """Va rifatta se manca, o se i balloon sono recenti ma i disegni sotto sono vecchi."""
    project = make_project(tmp_path)
    pages = project.root / "build/pages"
    (pages / "p001.png").unlink()
    os.utime(pages / "p002_art.png", (500, 500))
    assert stale_pages(project, list(project.pages), LAYOUTS) == ["p001", "p002"]


# --- formati -----------------------------------------------------------------------


def test_export_png(tmp_path):
    """Copie identiche delle pagine; quelle di un'esportazione precedente non restano in mezzo."""
    project = make_project(tmp_path)
    folder = project.root / "build/export/png"
    assert export_chapter(project, list(project.pages), ["png"]) == [folder]
    assert export_chapter(project, ["p002", "p010"], ["png"]) == [folder]
    assert sorted(p.name for p in folder.iterdir()) == ["p002.png", "p010.png"]
    assert (folder / "p002.png").read_bytes() == (project.root / "build/pages/p002.png").read_bytes()


def test_export_pdf(tmp_path):
    """Una pagina per foglio, in ordine, alle dimensioni fisiche B6 e senza perdita."""
    project = make_project(tmp_path)
    [path] = export_chapter(project, list(project.pages), ["pdf"])
    assert path == project.root / "build/export/prova.pdf"
    with pikepdf.open(path) as pdf:
        assert len(pdf.pages) == 3
        for n, page in enumerate(pdf.pages, 1):
            size = [float(v) / 72 * 25.4 for v in page.mediabox]
            assert size == pytest.approx([0, 0, 128, 182], abs=0.01)
            [image] = page.get_images().values()
            picture = pikepdf.PdfImage(image).as_pil_image()
            assert picture.mode == "L" and picture.size == (504, 717)
            assert picture.getextrema() == (20 * n, 20 * n)


@pytest.mark.parametrize("direction, manga", [("rtl", "YesAndRightToLeft"), ("ltr", "Yes")])
def test_export_cbz(tmp_path, direction, manga):
    """Pagine numerate di seguito in ordine di lettura, e ComicInfo.xml con titolo e verso."""
    project = make_project(tmp_path, extra=f"reading_direction: {direction}\n")
    [path] = export_chapter(project, list(project.pages), ["cbz"])
    assert path == project.root / "build/export/prova.cbz"
    with zipfile.ZipFile(path) as cbz:
        assert cbz.namelist() == ["ComicInfo.xml", "001.png", "002.png", "003.png"]
        for n in (1, 2, 3):
            with Image.open(io.BytesIO(cbz.read(f"00{n}.png"))) as image:
                assert image.getpixel((0, 0)) == 20 * n
        info = ElementTree.fromstring(cbz.read("ComicInfo.xml"))
    assert info.tag == "ComicInfo"
    assert {e.tag: e.text for e in info} == {"Title": "Tè & <spade>", "Manga": manga}


def test_export_repeatable(tmp_path):
    """Stesse pagine, stessi file, byte per byte: nessuna data di creazione dentro."""
    project = make_project(tmp_path)
    paths = export_chapter(project, list(project.pages), ["pdf", "cbz"])
    first = [p.read_bytes() for p in paths]
    for path in project.root.glob("build/pages/*.png"):
        os.utime(path, (2000, 2000))
    # Una data nascosta nei file ha la precisione del secondo: senza attesa non si vedrebbe.
    time.sleep(1.1)
    export_chapter(project, list(project.pages), ["pdf", "cbz"])
    assert [p.read_bytes() for p in paths] == first
