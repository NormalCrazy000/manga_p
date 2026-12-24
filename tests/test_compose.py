"""Test dell'impaginazione: geometria delle celle, ritaglio, retini, vignette mancanti e upscaling."""

import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from conftest import write_variant
from manga.compose.page import compose_page, cover, upscale
from manga.compose.screentone import screentone
from manga.config import ModelEntry
from manga.project import load_layouts, load_project
from manga.review.variants import find_element
from manga.selections import choose

REPO = Path(__file__).resolve().parent.parent
MODELS = [ModelEntry(name="x4", url="http://x", sha256="a" * 64, folder="upscale", file="x4.safetensors")]


def png(image: Image.Image) -> bytes:
    """Immagine come file PNG."""
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def make_project(tmp_path, layout: str, extra: str = "") -> Path:
    """Progetto di una pagina a 100 dpi, ogni vignetta con una variante già scelta: la n è grigia 20·n."""
    root = tmp_path / "prova"
    (root / "pages").mkdir(parents=True)
    (root / "project.yaml").write_text(f"title: P\npage: {{width_mm: 127, height_mm: 254, dpi: 100, border_mm: 0}}\n{extra}")
    cells = len(load_layout_cells(layout))
    panels = "".join(f"  - {{cell: {n}, shot: medium, screentone: false}}\n" for n in range(1, cells + 1))
    (root / "pages/p001.yaml").write_text(f"layout: {layout}\npanels:\n{panels}")
    for n in range(1, cells + 1):
        folder = root / f"build/panels/p001/{n}"
        write_variant(folder, "v", 1)
        (folder / "v.png").write_bytes(png(Image.new("L", (80, 60), 20 * n)))
        choose(root, find_element(root, f"panels/p001/{n}"), ["v.png"])
    return root


def load_layout_cells(layout: str) -> list:
    """Celle di un template del repo."""
    return load_layouts(REPO / "assets/layouts", [])[0][layout].cells


def compose(root: Path) -> np.ndarray:
    """Pagina composta senza ingrandimento, come matrice di grigi."""
    path = compose_page(load_project(root, REPO / "assets/layouts"), "p001", lambda path: path)
    assert path == root / "build/pages/p001_art.png"
    with Image.open(path) as image:
        assert image.mode == "L"
        return np.asarray(image)


# --- ritaglio ----------------------------------------------------------------------


def gradient(width: int, height: int) -> Image.Image:
    """Immagine il cui grigio è la coordinata x."""
    return Image.fromarray(np.tile(np.arange(width, dtype=np.uint8), (height, 1)))


def test_cover_centered():
    """L'immagine riempie la cella senza deformarsi e perde lo stesso da entrambi i lati."""
    out = np.asarray(cover(gradient(200, 50), (50, 50), (0.5, 0.5)))
    assert out.shape == (50, 50)
    assert abs(int(out[25, 0]) - 75) <= 1 and abs(int(out[25, -1]) - 124) <= 1


@pytest.mark.parametrize("focus, first", [((0, 0.5), 0), ((1, 0.5), 150), ((0.25, 0.5), 25)])
def test_cover_focus(focus, first):
    """Il punto di fuoco va al centro della cella, senza mai uscire dall'immagine."""
    out = np.asarray(cover(gradient(200, 50), (50, 50), focus))
    assert abs(int(out[25, 0]) - first) <= 1


def test_cover_scales():
    """Un'immagine più grande si riduce, tenendo tutto ciò che ci sta."""
    out = np.asarray(cover(gradient(200, 100), (100, 50), (0.5, 0.5)))
    assert out.shape == (50, 100) and out[25, 0] <= 2 and out[25, -1] >= 197


# --- pagina ------------------------------------------------------------------------


def test_page_cells(tmp_path):
    """Ogni vignetta sta nella sua cella, in ordine di lettura giapponese; fuori è bianco."""
    page = compose(make_project(tmp_path, "4-standard"))
    assert page.shape == (1000, 500)
    assert [page[250, 350], page[250, 150], page[750, 350], page[750, 150]] == [20, 40, 60, 80]
    assert page[250, 250] == page[500, 150] == page[10, 10] == page[250, 10] == 255


def test_page_ltr(tmp_path):
    """In lettura occidentale la pagina si specchia: la prima cella è a sinistra."""
    page = compose(make_project(tmp_path, "4-standard", "reading_direction: ltr\n"))
    assert [page[250, 150], page[250, 350]] == [20, 40]


def test_page_oblique(tmp_path):
    """Il bordo obliquo della cella 3 taglia la vignetta e resta parallelo a quello delle celle sotto."""
    page = compose(make_project(tmp_path, "5-dinamico"))
    # Il lato inferiore va da y 660 (a sinistra) a y 600 (a destra).
    assert page[630, 60] == 60 and page[630, 440] == 80
    assert page[610, 400] == 255  # tra le due celle resta il bianco
    assert page[655, 400] == 80 and page[655, 40] == 60


def test_page_margin(tmp_path):
    """page.margin_mm sposta le celle a quella distanza dal bordo."""
    root = make_project(tmp_path, "4-standard")
    text = (root / "project.yaml").read_text()
    (root / "project.yaml").write_text(text.replace("border_mm: 0", "border_mm: 0, margin_mm: 25.4"))
    ink = np.argwhere(compose(root) < 255)
    assert ink.min(axis=0).tolist() == [100, 100]
    assert np.abs(ink.max(axis=0) - [900, 400]).max() <= 1


def test_page_border(tmp_path):
    """Il bordo è nero, dentro la cella e dello spessore indicato, anche sul lato obliquo."""
    root = make_project(tmp_path, "5-dinamico")
    text = (root / "project.yaml").read_text()
    (root / "project.yaml").write_text(text.replace("border_mm: 0", "border_mm: 1.27"))
    page = compose(root)
    column = page[:, 250]  # attraversa la cella 3, il cui lato inferiore qui è a y 630
    assert column[340] == 255 and (column[346:348] == 0).all() and column[352] == 60
    assert column[620] == 60 and (column[626:629] == 0).all() and column[634] == 255


def test_page_is_deterministic(tmp_path):
    """Stesse scelte, stesso file, byte per byte."""
    root = make_project(tmp_path, "4-standard")
    compose(root)
    first = (root / "build/pages/p001_art.png").read_bytes()
    compose(root)
    assert (root / "build/pages/p001_art.png").read_bytes() == first


def test_page_screentone(tmp_path):
    """I retini si applicano se la vignetta non li disattiva, con l'intensità del progetto."""
    root = make_project(tmp_path, "splash", "screentone: 0.5\n")
    source = root / "build/panels/p001/1/v.png"
    source.write_bytes(png(Image.new("L", (80, 60), 100)))
    assert compose(root)[500, 250] == 100
    pages = root / "pages/p001.yaml"
    pages.write_text(pages.read_text().replace(", screentone: false", ""))
    values = set(np.unique(compose(root)[300:700, 150:350]).tolist())
    assert values == {50, 178}  # a metà strada tra il grigio 100 e il nero o il bianco del retino


def test_page_missing_choice(tmp_path):
    """Le vignette senza scelta, o la cui immagine non c'è più, si nominano nell'errore."""
    root = make_project(tmp_path, "4-standard")
    for cell in (2, 3):
        choose(root, find_element(root, f"panels/p001/{cell}"), [])
    with pytest.raises(ValueError, match="panels/p001/2, panels/p001/3"):
        compose(root)
    root = make_project(tmp_path / "b", "4-standard")
    (root / "build/panels/p001/4/v.png").unlink()
    with pytest.raises(ValueError, match="panels/p001/4.*manga render"):
        compose(root)
    with pytest.raises(ValueError, match="p009"):
        compose_page(load_project(root, REPO / "assets/layouts"), "p009", lambda path: path)


# --- retini ------------------------------------------------------------------------


@pytest.mark.parametrize("grey", [70, 128, 200])
def test_screentone_grey(grey):
    """Un grigio medio diventa punti bianchi e neri che da lontano danno lo stesso grigio."""
    out = screentone(np.full((300, 300), grey, np.uint8), 10, 1.0)
    assert set(np.unique(out).tolist()) == {0, 255}
    assert out.mean() == pytest.approx(grey, abs=6)


def test_screentone_keeps_lines():
    """Linee, coi loro bordi sfumati, neri pieni e bianco restano com'erano."""
    art = np.full((100, 100), 255, np.uint8)
    art[:, 40:46] = [180, 90, 0, 0, 90, 180]
    art[60:, 60:] = 0
    assert (screentone(art, 10, 1.0) == art).all()


@pytest.mark.parametrize("scale", [1, 2])
def test_screentone_keeps_grey_lines(scale):
    """Anche una linea sottile e grigia resta intera, coi bordi sfumati, a qualunque risoluzione."""
    art = np.full((100, 100), 255, np.uint8)
    art[:, 40:46] = [220, 160, 100, 100, 160, 220]
    art = art.repeat(scale, axis=0).repeat(scale, axis=1)
    assert (screentone(art, 10 * scale, 1.0) == art).all()


def test_screentone_uneven_dark():
    """Una campitura scura irregolare diventa tutta a punti, senza chiazze di grigio."""
    art = np.random.default_rng(0).normal(60, 6, (300, 300)).clip(0, 255).astype(np.uint8)
    out = screentone(art, 10, 1.0)
    assert ((out >= 50) & (out < 255)).mean() < 0.01


def test_screentone_off():
    """Con intensità 0 l'immagine non cambia."""
    art = np.arange(256, dtype=np.uint8).reshape(16, 16)
    assert (screentone(art, 10, 0) == art).all()


# --- ingrandimento -----------------------------------------------------------------


class FakeClient:
    """Al posto di ComfyClient: restituisce un'immagine fissa e registra le chiamate."""

    def __init__(self):
        self.calls = []

    def run(self, workflow, uploads):
        """Registra il workflow e le immagini caricate."""
        self.calls.append((workflow, uploads))
        return [b"grande"]


def test_upscale(tmp_path):
    """Usa il modello di models.yaml, una volta sola per immagine: ricomporre non richiede ComfyUI."""
    source = tmp_path / "v.png"
    source.write_bytes(b"piccola")
    client = FakeClient()
    path = upscale(source, tmp_path / "build/upscale", MODELS, client)
    assert path.read_bytes() == b"grande" and path.parent == tmp_path / "build/upscale"
    workflow, uploads = client.calls[0]
    inputs = {n["class_type"]: n["inputs"] for n in workflow.values()}
    assert inputs["UpscaleModelLoader"] == {"model_name": "x4.safetensors"}
    assert uploads == {inputs["LoadImage"]["image"]: b"piccola"}
    assert upscale(source, path.parent, MODELS, client) == path and len(client.calls) == 1
    # Un'altra immagine o un altro modello non riusano il file.
    source.write_bytes(b"altra")
    assert upscale(source, path.parent, MODELS, client) != path
    changed = [MODELS[0].model_copy(update={"sha256": "b" * 64})]
    upscale(source, path.parent, changed, client)
    assert len(client.calls) == 3
    with pytest.raises(ValueError, match="models.yaml"):
        upscale(source, path.parent, [], client)
