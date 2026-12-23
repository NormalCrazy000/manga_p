"""Test delle didascalie: filtro dei tratti fissi, preparazione dell'immagine e file scritti."""

import numpy as np
import pytest
from PIL import Image

from manga.characters.sheet import Sheet
from manga.schema.character import Character
from manga.schema.prop import Prop
from manga.training import caption
from manga.training.caption import Tagger, build_caption, write_captions

AIKO = Sheet(
    "characters",
    Character(
        id="aiko",
        name="Aiko",
        appearance=["1girl", "long hair", "black hair", "slim"],
        outfits={"scuola": ["school uniform"]},
        marks=["small scar on cheek"],
    ),
)
SHINAI = Sheet("props", Prop(id="shinai", name="Shinai", appearance=["shinai", "bamboo sword", "red tsuka"]))


# --- filtro dei tag ----------------------------------------------------------------


@pytest.mark.parametrize(
    "tag",
    [
        "black hair", "long hair",  # nella scheda
        "very long hair", "brown eyes", "blunt bangs", "ponytail", "hair between eyes",  # tratti non nella scheda
        "medium breasts", "dark skin", "mole under eye", "animal ears", "hair over one eye",
        "dark-skinned female", "animal ear fluff", "mole", "two side up", "thick eyebrows", "horns", "petite",
        "demon horns", "black wings",
        "scar on cheek", "scar",  # parte di un segno particolare
    ],
)  # fmt: skip
def test_caption_drops_traits(tag):
    """Un tratto fisso non si scrive: così si lega al trigger."""
    assert build_caption(AIKO, [tag, "smile"]) == "aiko, smile"


@pytest.mark.parametrize(
    "tag",
    [
        "1girl", "solo",  # servono a distinguere quante persone ci sono
        "school uniform", "white background", "sitting", "blush", "from side",
        "closed eyes", "half-closed eyes", "wet hair", "hand in own hair", "adjusting hair", "hair ribbon",
        "hands in hair", "crazy eyes", "blank eyes", "constricted pupils", "heart-shaped pupils", "fake animal ears",
        "fake horns", "spread wings",
    ],
)  # fmt: skip
def test_caption_keeps_what_changes(tag):
    """Abiti, espressioni, pose e sfondo restano scritti: si potranno cambiare nel prompt."""
    assert build_caption(AIKO, [tag]) == f"aiko, {tag}"


def test_caption_prop():
    """Per un oggetto contano solo le parole della scheda."""
    assert build_caption(SHINAI, ["sword", "red", "black hair", "no humans"]) == "shinai, black hair, no humans"


# --- file --------------------------------------------------------------------------


@pytest.fixture
def selected(tmp_path):
    """Cartella selected/ con canonico e due immagini scelte."""
    folder = tmp_path / "build/characters/aiko/selected"
    folder.mkdir(parents=True)
    for name in ("canonical", "a", "b"):
        (folder / f"{name}.png").write_bytes(b"png")
    return folder


def test_write_captions(tmp_path, selected):
    """Ogni immagine, canonico compreso, riceve il suo .txt; quelli di immagini tolte spariscono."""
    (selected / "tolta.txt").write_text("aiko")
    count = write_captions(tmp_path, AIKO, lambda path: ["black hair", path.stem])
    assert count == 3
    assert {p.name: p.read_text() for p in selected.glob("*.txt")} == {
        "canonical.txt": "aiko, canonical\n", "a.txt": "aiko, a\n", "b.txt": "aiko, b\n",
    }  # fmt: skip


def test_write_captions_without_dataset(tmp_path, selected):
    """Senza immagini scelte (c'è solo il canonico) l'errore dice quale comando manca."""
    (selected / "a.png").unlink()
    (selected / "b.png").unlink()
    with pytest.raises(ValueError, match="manga character dataset"):
        write_captions(tmp_path, AIKO, lambda path: [])


# --- tagger ------------------------------------------------------------------------


class FakeSession:
    """Al posto di onnxruntime: registra l'ingresso e restituisce probabilità fisse."""

    def __init__(self, *_, **__):
        self.input = None

    def get_inputs(self):
        """Ingresso del modello: batch × altezza × larghezza × canali."""
        return [type("Input", (), {"name": "input", "shape": ["batch", 4, 4, 3]})]

    def run(self, _, inputs):
        """Una probabilità per ogni riga del csv."""
        self.input = inputs["input"]
        return [np.array([[0.9, 0.99, 0.5, 0.2, 0.9, 0.8]], dtype=np.float32)]


def test_tagger(tmp_path, monkeypatch):
    """Solo tag generali sopra la soglia, dal più probabile; l'immagine diventa quadrata, bianca ai lati e BGR."""
    csv = tmp_path / "tags.csv"
    # category: 9 = valutazione, 0 = generale, 4 = personaggio noto (il suo nome non deve finire nel testo).
    csv.write_text(
        "tag_id,name,category,count\n1,general,9,1\n2,hatsune_miku,4,1\n"
        "3,long_hair,0,1\n4,hat,0,1\n5,1girl,0,1\n6,^_^,0,1\n"
    )
    monkeypatch.setattr(caption, "_session", FakeSession)
    tagger = Tagger(tmp_path / "m.onnx", csv)
    Image.new("RGB", (2, 4), (255, 0, 0)).save(tmp_path / "rosso.png")
    assert tagger(tmp_path / "rosso.png") == ["1girl", "^_^", "long hair"]
    pixels = tagger.session.input
    assert pixels.shape == (1, 4, 4, 3) and pixels.dtype == np.float32
    assert pixels[0, 0, 0].tolist() == [255, 255, 255]
    assert pixels[0, 0, 1].tolist() == [0, 0, 255]
