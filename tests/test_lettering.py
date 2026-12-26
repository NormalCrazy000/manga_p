"""Test del lettering: volti, posizione dei balloon, a capo, forme e pagina finale."""

import math
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageFont

from conftest import write_variant
from manga.config import ModelEntry
from manga.lettering import detect
from manga.lettering.balloons import Shape, body, inner_axes, letter_page, tail, wraps
from manga.lettering.detect import Detector, decode, load_detector, speaker_faces
from manga.lettering.layout import Request, place
from manga.project import load_project
from manga.review.variants import find_element
from manga.schema.page import Panel
from manga.schema.project import Fonts
from manga.selections import choose

REPO = Path(__file__).resolve().parent.parent
FONTS = REPO / "assets/fonts"

# Cella quadrata di 1000 px, e una battuta da 300×200 senza un volto a cui stare vicina.
SQUARE = [(0, 0), (1000, 0), (1000, 1000), (0, 1000)]
PLAIN = Request(sizes=[(300, 200)])


def put(requests, faces=(), rtl=True, polygon=SQUARE):
    """Posiziona con passo, margine e distanza fissi."""
    return place(polygon, list(faces), requests, rtl, step=10, margin=20, gap=10)


def overlap(a, b) -> float:
    """Area comune a due riquadri (x0, y0, x1, y1)."""
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


# --- volti -------------------------------------------------------------------------


def test_decode():
    """Tiene i volti sopra la soglia, scarta i doppioni e torna ai pixel dell'immagine."""
    rows = [(100, 100, 40, 60, 0.9), (102, 101, 40, 60, 0.8), (300, 100, 20, 20, 0.5), (200, 200, 50, 50, 0.1)]
    boxes = decode(np.array([rows], dtype=np.float32).transpose(0, 2, 1), 0.5)
    assert np.allclose(boxes, [(160, 140, 240, 260), (580, 180, 620, 220)])


def test_decode_empty():
    """Nessun volto trovato: elenco vuoto."""
    assert decode(np.zeros((1, 5, 20), dtype=np.float32), 1.0) == []


def test_detector_input(tmp_path, monkeypatch):
    """L'immagine arriva al modello in RGB da 0 a 1, ridotta senza deformarla, con lati multipli di 32."""
    seen = {}

    class Session:
        """Modello finto: registra l'ingresso e non trova nulla."""

        def run(self, _, inputs):
            seen.update(inputs)
            return [np.zeros((1, 5, 3), dtype=np.float32)]

    monkeypatch.setattr(detect, "_session", lambda model: Session())
    Image.new("RGB", (1280, 640), (255, 0, 0)).save(tmp_path / "a.png")
    assert Detector(tmp_path / "m.onnx")(tmp_path / "a.png") == []
    pixels = seen["images"]
    assert pixels.shape == (1, 3, 320, 640) and pixels.dtype == np.float32
    assert pixels[0, :, 10, 10].tolist() == [1, 0, 0]


def test_load_detector_missing(cfg):
    """Senza la voce o senza il file .onnx, l'errore dice cosa fare; il .pt di FaceDetailer non va bene."""
    pt = ModelEntry(name="volti", url="http://x", sha256="a" * 64, folder="detect", file="volti.pt")
    with pytest.raises(ValueError, match="models.yaml"):
        load_detector(cfg, [pt])
    onnx = pt.model_copy(update={"name": "volti-onnx", "file": "volti.onnx"})
    with pytest.raises(ValueError, match="download --only volti-onnx"):
        load_detector(cfg, [pt, onnx])


def make_panel(*people) -> Panel:
    """Vignetta con i personaggi (id, position)."""
    return Panel(cell=1, shot="medium", characters=[{"id": i, "position": p} for i, p in people])


LEFT, MIDDLE, RIGHT = (50, 0, 150, 100), (400, 0, 500, 100), (800, 0, 900, 100)


def test_speaker_faces_order():
    """Con tanti volti quanti personaggi si abbinano da sinistra a destra, secondo position."""
    panel = make_panel(("aiko", "right"), ("ren", "left"))
    assert speaker_faces(panel, [MIDDLE, LEFT], 1000) == {"ren": LEFT, "aiko": MIDDLE}


def test_speaker_faces_sizes():
    """Conta il centro del volto: uno grande può iniziare più a sinistra di uno piccolo che gli sta a sinistra."""
    big, small = (100, 0, 700, 600), (150, 700, 250, 800)
    panel = make_panel(("aiko", "right"), ("ren", "left"))
    assert speaker_faces(panel, [big, small], 1000) == {"ren": small, "aiko": big}


def test_speaker_faces_missing():
    """Se manca un volto, ognuno prende solo quello nella sua fascia dell'immagine."""
    panel = make_panel(("aiko", "right"), ("ren", "left"))
    assert speaker_faces(panel, [RIGHT], 1000) == {"aiko": RIGHT}


def test_speaker_faces_single():
    """Un personaggio solo prende il volto più grande, ovunque sia."""
    big = (500, 0, 800, 300)
    assert speaker_faces(make_panel(("aiko", "center")), [LEFT, big], 1000) == {"aiko": big}


# --- posizione ---------------------------------------------------------------------


@pytest.mark.parametrize("rtl", [True, False])
def test_reading_order(rtl):
    """La prima battuta è in alto dal lato da cui si legge; ogni altra è più avanti o più in basso."""
    boxes = [p.box for p in put([PLAIN] * 5, rtl=rtl)]
    first = boxes[0]
    assert first[1] <= 30 and (first[2] >= 970 if rtl else first[0] <= 30)
    for i, a in enumerate(boxes):
        for b in boxes[i + 1 :]:
            beside = b[2] <= a[0] if rtl else b[0] >= a[2]
            assert b[1] >= a[3] or (beside and b[1] >= a[1])


def test_avoids_faces():
    """Nessun balloon copre un volto, anche dove starebbe per primo; tra loro non si toccano."""
    faces = [(600, 0, 1000, 400), (0, 500, 300, 800)]
    placed = put([PLAIN] * 3, faces)
    boxes = [p.box for p in placed]
    assert all(p.problem is None for p in placed)
    assert all(overlap(b, f) == 0 for b in boxes for f in faces)
    assert all(overlap(a, b) == 0 for i, a in enumerate(boxes) for b in boxes[i + 1 :])


def test_near_speaker():
    """Tra posizioni altrettanto leggibili vince quella vicina a chi parla."""
    box = put([Request(sizes=[(200, 100)], target=(150, 500))])[0].box
    assert (box[0] + box[2]) / 2 < 500


def test_inside_oblique_cell():
    """In una cella obliqua il balloon resta dentro il poligono, lontano dal bordo."""
    # Il lato destro va da x 1000 (in alto) a x 400 (in basso).
    polygon = [(0, 0), (1000, 0), (400, 1000), (0, 1000)]
    box = put([Request(sizes=[(300, 200)], anchor="bottom-right")], polygon=polygon)[0].box
    assert box[2] <= 1000 - 0.6 * box[3] and box[3] <= 980


def test_polygon_offset():
    """Le posizioni sono nelle coordinate della pagina, non della cella."""
    box = put([PLAIN], polygon=[(x + 5000, y + 3000) for x, y in SQUARE])[0].box
    assert 5000 < box[0] < 6000 and 3000 < box[1] < 4000


@pytest.mark.parametrize(
    "anchor, center",
    [("top-left", (175, 125)), ("top", (500, 125)), ("center", (500, 500)), ("bottom-right", (825, 875))],
)
def test_anchor(anchor, center):
    """anchor decide la posizione, anche sopra un volto: è una scelta dell'utente, quindi senza avviso."""
    placed = put([Request(sizes=[(300, 200)], anchor=anchor)], faces=[(0, 0, 1000, 1000)])[0]
    x0, y0, x1, y1 = placed.box
    assert math.dist(((x0 + x1) / 2, (y0 + y1) / 2), center) < 30
    assert placed.problem is None


def test_anchor_reserves_space():
    """Una battuta automatica lascia libero il posto di quella con anchor, anche se viene prima."""
    first, second = put([PLAIN, Request(sizes=[(300, 200)], anchor="top-right")])
    assert overlap(first.box, second.box) == 0 and second.box[2] >= 970


def test_covering_a_face_is_reported():
    """Se il volto occupa tutta la cella il balloon c'è lo stesso, ma segnalato."""
    assert "volto" in put([PLAIN], faces=[(0, 0, 1000, 1000)])[0].problem


def test_close_to_a_face_is_not_reported():
    """Un balloon vicino a un volto, ma che non lo copre, non è un difetto."""
    # Oltre al margine, sopra il volto ci sta il balloon ma non anche la distanza di 10.
    placed = put([PLAIN], faces=[(0, 235, 1000, 1000)])[0]
    assert 225 < placed.box[3] <= 235 and placed.problem is None


def test_close_to_a_face_before_misordered():
    """Meglio stare vicino a un volto, senza coprirlo, che uscire dall'ordine di lettura."""
    # Il primo balloon è fisso in basso a destra: in alto c'è posto ma fuori
    # ordine, a sinistra del primo si sta a ridosso del volto.
    first = Request(sizes=[(300, 200)], anchor="bottom-right")
    placed = put([first, PLAIN], faces=[(0, 300, 1000, 775)])
    assert [p.problem for p in placed] == [None, None]
    assert placed[1].box[2] <= placed[0].box[0]


def test_too_big():
    """Un balloon più grande della cella non si posiziona."""
    assert put([Request(sizes=[(1200, 200)])]) == [None]


def test_alternative_size():
    """Se la prima forma non sta accanto al volto si usa la seconda."""
    tall = Request(sizes=[(600, 100), (150, 400)])
    placed = put([tall], faces=[(200, 0, 1000, 1000)])[0]
    assert placed.size == 1 and placed.problem is None


def test_compact_when_crowded():
    """Se stare vicino a chi parla porta a coprire un volto, contano solo spazio e ordine di lettura."""
    faces = [(150, 350, 350, 600), (650, 350, 850, 600)]
    left, right = (250, 475), (750, 475)
    placed = put([Request(sizes=[(400, 200)], target=t) for t in (left, right, left, right)], faces)
    assert [p.problem for p in placed] == [None] * 4


def test_deterministic():
    """Stesso input, stesse posizioni."""
    requests, faces = [PLAIN, Request(sizes=[(300, 200)], target=(500, 500))], [(400, 400, 600, 600)]
    assert put(requests, faces) == put(requests, faces)


# --- testo e forme -----------------------------------------------------------------


def font(size=40, name="ComicNeue-Regular.ttf"):
    """Font del repo."""
    return ImageFont.truetype(FONTS / name, size, layout_engine=ImageFont.Layout.BASIC)


def test_wraps():
    """Ogni a capo conserva tutte le parole, in ordine; si va da una riga sola a una parola per riga."""
    text = "Ogni mattina, prima delle\n lezioni"
    options = wraps(text, font())
    assert all(" ".join(lines).split() == text.split() for lines in options)
    assert min(map(len, options)) == 1 and max(map(len, options)) == 5


@pytest.mark.parametrize("name", sorted(set(Fonts().model_dump().values())))
def test_default_fonts_have_italian_accents(name):
    """I font predefiniti sono nel repo e disegnano le lettere accentate, non il riquadro di "carattere mancante"."""
    missing = bytes(font(name=name).getmask("\uffff"))
    glyphs = [bytes(font(name=name).getmask(c)) for c in "àèéìòùÀÈÉÌÒÙ’«»…—"]
    assert missing not in glyphs and len(set(glyphs)) == len(glyphs)


def test_inner_axes_contain_text():
    """L'ovale contiene gli angoli di ogni riga."""
    widths, line = [100, 260, 180], 40
    a, b = inner_axes(widths, line)
    for i, w in enumerate(widths):
        for y in ((i - 1.5) * line, (i - 0.5) * line):
            assert (w / 2 / a) ** 2 + (y / b) ** 2 <= 1.0001


def test_body_shapes():
    """Ovale liscio, nuvola a gobbe, bordo a punte, riquadro: tutti intorno allo spazio del testo."""
    shapes = {k: np.array(body(k, 200, 100, 30)) for k in ("speech", "thought", "shout", "narration")}
    radius = {k: np.hypot(p[:, 0] / 200, p[:, 1] / 100) for k, p in shapes.items()}
    assert np.allclose(radius["speech"], 1, atol=1e-6)
    assert len(shapes["narration"]) == 4 and np.abs(shapes["narration"]).max(axis=0).tolist() == [200, 100]
    for kind in ("thought", "shout"):
        assert radius[kind].min() > 0.99 and radius[kind].max() > 1.1
        assert (np.abs(shapes[kind]).max(axis=0) <= [230.001, 130.001]).all()
    # Le punte sono spigoli: pochi vertici, uno fuori e uno dentro.
    assert len(shapes["shout"]) < len(shapes["thought"])


def everywhere(x, y) -> bool:
    """Cella senza limiti."""
    return True


@pytest.mark.parametrize("distance, count", [(30, 0), (60, 1), (80, 2), (300, 3)])
def test_thought_dots(distance, count):
    """Fino a tre bollini, quanti ce ne stanno: contorno compreso, sono staccati dalla nuvola, tra loro e dal volto."""
    face, stroke = (110 + distance, -50, 1000, 50), 5
    shape = Shape(["a"], 100, 50, 10)
    dots = tail("thought", (0, 0), shape, (500, 0), [face], everywhere, width=40, length=150, stroke=stroke)
    spans = [(min(x for x, _ in dot) - stroke, max(x for x, _ in dot) + stroke) for dot in dots]
    assert len(spans) == count
    edges = [(0, 110 + stroke), *spans, (face[0], 1000)]
    assert all(a[1] < b[0] for a, b in zip(edges, edges[1:]))
    assert all(a[1] - a[0] > b[1] - b[0] for a, b in zip(spans, spans[1:]))


def test_tail_stops():
    """La punta non supera la lunghezza massima, un altro balloon, il volto o la cella; attaccata al volto, non c'è."""
    shape = Shape(["a"], 100, 50, 0)

    def tails(obstacles, inside=everywhere):
        """Coda verso destra."""
        return tail("speech", (0, 0), shape, (900, 0), obstacles, inside, width=40, length=150, stroke=5)

    def tip(*args) -> float:
        """Coordinata x della punta."""
        return max(x for x, _ in tails(*args)[0])

    assert 245 <= tip([]) <= 250
    assert 150 < tip([(180, -10, 220, 10)]) < 180
    assert 150 < tip([], lambda x, y: x < 200) < 200
    assert tails([(105, -50, 990, 50)]) == []


# --- pagina ------------------------------------------------------------------------


def make_project(tmp_path, dialogues: str, characters: str = "[{id: aiko}]") -> Path:
    """Progetto con una pagina `splash` grigia a 300 dpi, già composta, e le battute indicate."""
    root = tmp_path / "prova"
    for folder in ("pages", "characters", "build/pages"):
        (root / folder).mkdir(parents=True)
    (root / "project.yaml").write_text("title: P\npage: {dpi: 300}\n")
    for id_ in ("aiko", "ren"):
        (root / f"characters/{id_}.yaml").write_text(f"id: {id_}\nname: {id_}\nappearance: [1girl]\n")
    (root / "pages/p001.yaml").write_text(
        f"layout: splash\npanels:\n  - cell: 1\n    shot: medium\n    characters: {characters}\n    dialogues: {dialogues}\n"
    )
    folder = root / "build/panels/p001/1"
    write_variant(folder, "v", 1)
    Image.new("L", (832, 1216), 128).save(folder / "v.png")
    choose(root, find_element(root, "panels/p001/1"), ["v.png"])
    Image.new("L", (1512, 2150), 128).save(root / "build/pages/p001_art.png")
    return root


def letter(root: Path, faces=()) -> tuple[np.ndarray, list[str]]:
    """Pagina finale come matrice di grigi, e avvisi."""
    path, warnings = letter_page(load_project(root, REPO / "assets/layouts"), "p001", lambda image: list(faces), FONTS)
    assert path == root / "build/pages/p001.png"
    with Image.open(path) as image:
        assert image.mode == "L" and image.size == (1512, 2150) and round(image.info["dpi"][0]) == 300
        return np.asarray(image), warnings


@pytest.mark.parametrize("kind", ["speech", "thought", "shout", "narration"])
def test_letter_page(tmp_path, kind):
    """Ogni tipo aggiunge un balloon bianco con testo nero; il resto della pagina non cambia."""
    page, warnings = letter(make_project(tmp_path, f"[{{speaker: aiko, type: {kind}, text: Così è!}}]"))
    assert warnings == []
    assert 1000 < (page == 255).sum() < page.size / 5 and (page == 0).sum() > 300
    assert (page == 128).sum() > page.size / 2


def test_letter_page_repeatable(tmp_path):
    """Ripetere il comando dà un file identico e non tocca la pagina senza testo."""
    root = make_project(tmp_path, "[{speaker: aiko, text: Ciao}, {speaker: aiko, text: Come stai?}]")
    art = (root / "build/pages/p001_art.png").read_bytes()
    letter(root)
    first = (root / "build/pages/p001.png").read_bytes()
    letter(root)
    assert (root / "build/pages/p001.png").read_bytes() == first
    assert (root / "build/pages/p001_art.png").read_bytes() == art


def test_letter_page_face_and_tail(tmp_path):
    """Il volto, riportato dall'immagine alla pagina, resta scoperto; la coda va verso di lui."""
    root = make_project(tmp_path, "[{speaker: aiko, text: Ciao, anchor: top}]")
    # Nell'immagine 832×1216 il volto è in basso a sinistra: nella pagina, circa x 262-575 e y 1060-1380.
    page, _ = letter(root, [(100, 600, 300, 800)])
    assert (page[1062:1375, 265:570] == 128).all()
    alone, _ = letter(make_project(tmp_path / "b", "[{type: narration, text: Ciao, anchor: top}]"))
    ys, xs = np.nonzero(page == 255)
    # Senza coda il balloon è simmetrico; la coda lo allunga in basso, dalla parte del volto.
    assert xs[ys == ys.max()].mean() < (xs[ys == ys.min()].mean()) - 10
    assert ys.max() > np.nonzero(alone == 255)[0].max()


def test_letter_page_no_tail_off_panel(tmp_path):
    """Chi parla fuori campo non ha un volto da indicare: niente coda."""
    page, _ = letter(make_project(tmp_path, "[{speaker: ren, text: Ciao, anchor: center}]"))
    ys, xs = np.nonzero(page != 128)
    assert abs((ys.min() + ys.max()) / 2 - 1075) < 20 and abs((xs.min() + xs.max()) / 2 - 756) < 20
    assert abs((page[ys.min()] != 128).sum() - (page[ys.max()] != 128).sum()) < 15


@pytest.mark.parametrize("border", [0.5, 3])
def test_letter_page_keeps_border(tmp_path, border):
    """Balloon e coda non toccano il bordo della vignetta, anche se è spesso o se il volto è tagliato via."""
    root = make_project(tmp_path, "[{speaker: aiko, text: Ciao, anchor: top}]")
    settings = root / "project.yaml"
    settings.write_text(settings.read_text().replace("dpi: 300", f"dpi: 300, border_mm: {border}"))
    # Il volto è sul lato alto dell'immagine: la coda punta verso il bordo.
    page, _ = letter(root, [(396, 0, 436, 4)])
    top = round(0.05 * 2150)
    assert (page[: top + round(border / 25.4 * 300)] == 128).all()
    assert (page == 255).any()


def test_letter_page_oblique_border(tmp_path):
    """In una cella obliqua la coda si ferma prima del lato, anche se chi parla è fuori dal poligono."""
    root = make_project(tmp_path, "[{speaker: aiko, text: Ciao, anchor: top-right}]")
    text = (root / "pages/p001.yaml").read_text().replace("splash", "5-dinamico").replace("cell: 1", "cell: 4")
    others = "".join(f"  - {{cell: {n}, shot: medium}}\n" for n in (1, 2, 3, 5))
    (root / "pages/p001.yaml").write_text(text + others)
    for n in range(2, 6):
        write_variant(root / f"build/panels/p001/{n}", "v", 1)
        Image.new("L", (832, 832), 128).save(root / f"build/panels/p001/{n}/v.png")
        choose(root, find_element(root, f"panels/p001/{n}"), ["v.png"])
    page, _ = letter(root, [(0, 0, 832, 4)])
    # Lato alto della cella 4: da (0,51, 0,643) a (0,93, 0,614).
    ys, xs = np.nonzero(page != 128)
    side = (0.643 - (xs / 1512 - 0.51) / 0.42 * 0.029) * 2150
    assert len(ys) and (ys > side + round(0.5 / 25.4 * 300)).all()


def test_letter_page_other_format(tmp_path):
    """Una pagina composta con un altro formato va ricomposta: le posizioni non corrisponderebbero."""
    root = make_project(tmp_path, "[{speaker: aiko, text: Ciao}]")
    (root / "project.yaml").write_text("title: P\npage: {dpi: 600}\n")
    with pytest.raises(ValueError, match="manga compose prova p001"):
        letter(root)


def test_letter_page_overflow(tmp_path):
    """Una battuta che non entra resta fuori, con un avviso che la nomina; le altre ci sono."""
    root = make_project(tmp_path, f"[{{speaker: aiko, text: {'A' * 200}}}, {{speaker: aiko, text: Ciao}}]")
    page, warnings = letter(root)
    assert len(warnings) == 1
    assert all(part in warnings[0] for part in ("p001", "vignetta 1", "battuta 1", "aiko", "AAA", "non entra"))
    assert (page == 255).any()


def test_letter_page_shrinks(tmp_path):
    """Un testo lungo si rimpicciolisce prima di rinunciare."""
    _, warnings = letter(make_project(tmp_path, f"[{{speaker: aiko, text: {'parola ' * 150}}}]"))
    assert warnings == []


def test_letter_page_errors(tmp_path):
    """Pagina inesistente, non composta o font mancante: l'errore dice cosa manca."""
    root = make_project(tmp_path, "[{speaker: aiko, text: Ciao}]")
    project = load_project(root, REPO / "assets/layouts")
    with pytest.raises(ValueError, match="p009"):
        letter_page(project, "p009", lambda image: [], FONTS)
    with pytest.raises(ValueError, match="ComicNeue-Regular.ttf"):
        letter_page(project, "p001", lambda image: [], tmp_path)
    (root / "build/pages/p001_art.png").unlink()
    with pytest.raises(ValueError, match="manga compose prova p001"):
        letter_page(project, "p001", lambda image: [], FONTS)
