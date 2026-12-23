"""Test della libreria di pose: disegno, conversione delle coordinate ed estrazione da un'immagine."""

from pathlib import Path

import pytest
from PIL import Image, ImageChops

from manga.poses import CANVAS, draw, extract_pose, fit_canvas, load_pose

POSES = Path(__file__).resolve().parent.parent / "assets/poses"


def person(**points) -> dict:
    """Persona nel formato di DWPose: 18 punti, quelli non indicati invisibili."""
    flat = [0.0] * 54
    for index, (x, y) in points.items():
        i = int(index.removeprefix("p"))
        flat[i * 3 : i * 3 + 3] = [x, y, 1.0]
    return {"pose_keypoints_2d": flat, "face_keypoints_2d": None}


class FakeClient:
    """Al posto di ComfyClient: restituisce sempre le stesse persone."""

    def __init__(self, *people):
        self.people = list(people)
        self.calls = []

    def run_pose(self, workflow, uploads):
        """Registra il workflow e restituisce le pose trovate."""
        self.calls.append((workflow, uploads))
        return {"people": self.people, "canvas_width": 640, "canvas_height": 480}


@pytest.fixture
def photo(tmp_path):
    """Immagine da cui estrarre la posa."""
    path = tmp_path / "foto.jpg"
    Image.new("RGB", (640, 480)).save(path)
    return path


# --- disegno -----------------------------------------------------------------------


def test_library_matches_drawing():
    """I PNG versionati sono quelli che si ottengono dai JSON."""
    files = sorted(POSES.glob("*.json"))
    assert files
    for path in files:
        drawn = draw([load_pose(path)], CANVAS)
        with Image.open(path.with_suffix(".png")) as saved:
            assert ImageChops.difference(drawn, saved.convert("RGB")).getbbox() is None, path.stem


# --- coordinate --------------------------------------------------------------------


def test_fit_canvas_keeps_proportions():
    """La persona si ingrandisce e si centra sulla tela senza deformarsi; i punti invisibili restano tali."""
    points = [(100, 100), (200, 300), None]
    a, b, hidden = fit_canvas(points)
    assert hidden is None
    assert (b[1] - a[1]) / (b[0] - a[0]) == pytest.approx(2, abs=0.02)
    assert b[1] - a[1] > 800  # occupa quasi tutta l'altezza
    assert (a[0] + b[0]) / 2 == pytest.approx(CANVAS[0] / 2, abs=1)
    assert all(0 < x < CANVAS[0] and 0 < y < CANVAS[1] for x, y in (a, b))


def test_fit_canvas_wide_pose():
    """Una posa sdraiata è limitata dalla larghezza."""
    a, b = fit_canvas([(0, 0), (1000, 100)])
    assert 0 < a[0] < b[0] < CANVAS[0]
    assert (b[0] - a[0]) / (b[1] - a[1]) == pytest.approx(10, abs=0.2)


# --- estrazione --------------------------------------------------------------------


def test_extract(tmp_path, photo):
    """Il JSON e il PNG entrano nella libreria nel suo formato, da un workflow che cerca solo il corpo."""
    client = FakeClient(person(p0=(300, 50), p1=(300, 100), p8=(280, 250)))
    path = extract_pose(photo, "salto", tmp_path, client)
    assert path == tmp_path / "salto.json"
    points = load_pose(path)
    assert len(points) == 18 and [i for i, p in enumerate(points) if p] == [0, 1, 8]
    with Image.open(tmp_path / "salto.png") as image:
        assert image.size == CANVAS
    workflow, uploads = client.calls[0]
    detector = next(n["inputs"] for n in workflow.values() if n["class_type"] == "DWPreprocessor")
    assert (detector["detect_body"], detector["detect_hand"], detector["detect_face"]) == (
        "enable", "disable", "disable",
    )  # fmt: skip
    loader = next(n["inputs"] for n in workflow.values() if n["class_type"] == "LoadImage")
    assert uploads == {loader["image"]: photo.read_bytes()}


def test_extract_twice(tmp_path, photo):
    """Ogni estrazione carica la foto con un nome nuovo: altrimenti ComfyUI userebbe la cache, senza dare i punti."""
    client = FakeClient(person(p0=(300, 50), p1=(300, 100)))
    for name in ("salto", "salto-2"):
        extract_pose(photo, name, tmp_path, client)
    assert client.calls[0][0] != client.calls[1][0]


@pytest.mark.parametrize(
    "people, message",
    [([], "nessuna persona"), ([person()], "nessuna persona"), ([person(p0=(1, 1)), person(p0=(2, 2))], "2 persone")],
)
def test_extract_needs_one_person(tmp_path, photo, people, message):
    """Con nessuna o più persone non si sa quale posa salvare."""
    with pytest.raises(ValueError, match=message):
        extract_pose(photo, "salto", tmp_path, FakeClient(*people))
    assert not list(tmp_path.glob("salto.*"))


def test_extract_rejects_before_comfyui(tmp_path, photo):
    """Nome non valido, immagine assente o posa già presente: errore senza chiamare ComfyUI."""
    client = FakeClient(person(p0=(1, 1), p1=(5, 9)))
    with pytest.raises(ValueError, match="nome non valido"):
        extract_pose(photo, "../salto", tmp_path, client)
    with pytest.raises(ValueError, match="mancante"):
        extract_pose(tmp_path / "assente.png", "salto", tmp_path, client)
    (tmp_path / "salto.json").write_text("mia")
    with pytest.raises(ValueError, match="--force"):
        extract_pose(photo, "salto", tmp_path, client)
    assert not client.calls and (tmp_path / "salto.json").read_text() == "mia"
    extract_pose(photo, "salto", tmp_path, client, force=True)
    assert (tmp_path / "salto.json").read_text() != "mia"
