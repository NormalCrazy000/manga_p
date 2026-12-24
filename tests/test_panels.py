"""Test delle vignette: prompt dalle schede, dimensioni, regioni, pose e scelta di cosa generare."""

import shutil
from pathlib import Path

import pytest
from PIL import Image

from conftest import write_variant
from manga.panels.prompt import panel_prompts
from manga.panels.regions import bands, place_pose
from manga.panels.render import bucket, panel_requests, panels_to_render
from manga.poses import CANVAS, RADIUS, load_pose
from manga.project import load_project
from manga.review.variants import find_element
from manga.schema.page import Page, Panel
from manga.schema.prop import Lora
from manga.selections import choose, load_selections

REPO = Path(__file__).resolve().parent.parent
POSES = REPO / "assets/poses"


@pytest.fixture
def project(tmp_path):
    """Copia del progetto di esempio; ad Aiko e allo shinai è già stata approvata una LoRA."""
    root = tmp_path / "esempio"
    shutil.copytree(REPO / "projects/esempio", root, ignore=shutil.ignore_patterns("build", "selections.yaml"))
    p = load_project(root, REPO / "assets/layouts")
    p.characters["aiko"].lora = Lora(name="aiko", version=2, trigger="aiko", weight=0.8)
    p.props["shinai"].lora = Lora(name="shinai", version=1, trigger="shinai")
    return p


def panel(**fields) -> Panel:
    """Vignetta con i campi indicati."""
    return Panel.model_validate({"cell": 1, "shot": "medium"} | fields)


AIKO = {"id": "aiko", "outfit": "kendo"}
REN = {"id": "ren", "outfit": "scuola"}


def in_order(prompt: str, *tags: str) -> bool:
    """I tag compaiono tutti nel prompt, in quest'ordine."""
    found = prompt.split(", ")
    positions = [found.index(t) for t in tags]
    return positions == sorted(positions)


# --- prompt ------------------------------------------------------------------------


def test_prompt_order(project):
    """Inquadratura, angolo, personaggio, oggetti, luogo, extra; negativi delle schede e della vignetta."""
    p = panel(
        shot="wide", angle="from-above", location="palestra", props=["shinai"], prompt_extra="sweatdrop, dust",
        negative_extra="rain", characters=[AIKO | {"expression": "determined"}],
    )  # fmt: skip
    prompts = panel_prompts(project, p, set())
    assert in_order(
        prompts.prompt, "wide shot", "from above", "solo", "aiko", "1girl", "black hair", "small scar on cheek",
        "kendogi", "determined", "shinai", "bamboo sword", "indoors", "sweatdrop", "dust",
    )  # fmt: skip
    assert "school uniform" not in prompts.prompt
    negative = prompts.negative.split(", ")
    assert {"glasses", "rain"} <= set(negative) and "monochrome" not in negative
    assert not prompts.characters


def test_prompt_pose(project):
    """Una posa della libreria la impone lo scheletro; il testo libero va nel prompt."""
    p = panel(characters=[AIKO | {"pose": "corsa"}])
    assert "corsa" not in panel_prompts(project, p, {"corsa"}).prompt
    p = panel(characters=[AIKO | {"pose": "kendo stance"}])
    assert "kendo stance" in panel_prompts(project, p, {"corsa"}).prompt


def test_prompt_without_lora(project):
    """Senza LoRA approvata non c'è trigger: restano i tag della scheda."""
    prompt = panel_prompts(project, panel(characters=[REN]), set()).prompt.split(", ")
    assert "ren" not in prompt and "blonde hair" in prompt


def test_prompt_empty_panel(project):
    """Una vignetta senza personaggi non deve inventarne."""
    prompt = panel_prompts(project, panel(location="palestra"), set()).prompt.split(", ")
    assert "no humans" in prompt and "solo" not in prompt


def test_prompt_many_characters(project):
    """Ogni personaggio ha prompt e negativi suoi; quello comune dice solo quanti sono e dove."""
    p = panel(location="palestra", characters=[AIKO, REN | {"expression": "smile"}])
    prompts = panel_prompts(project, p, set())
    common = prompts.prompt.split(", ")
    assert {"1girl", "1boy", "indoors"} <= set(common) and "solo" not in common
    assert not {"black hair", "blonde hair", "glasses"} & set(common + prompts.negative.split(", "))
    (aiko, aiko_negative), (ren, ren_negative) = prompts.characters
    assert in_order(aiko, "upper body", "aiko", "black hair", "kendogi", "indoors") and "blonde hair" not in aiko
    assert in_order(ren, "upper body", "blonde hair", "gakuran", "smile", "indoors") and "black hair" not in ren
    assert "glasses" in aiko_negative and "glasses" not in ren_negative


def test_prompt_counts_same_kind(project):
    """Due personaggi dello stesso tipo si contano insieme."""
    project.characters["ren"].appearance = ["1girl", "short hair"]
    prompt = panel_prompts(project, panel(characters=[AIKO, REN]), set()).prompt.split(", ")
    assert "2girls" in prompt and "1girl" not in prompt


def test_prompt_ignores_solo_with_many(project):
    """Un "solo" nelle schede non vale quando i personaggi sono più di uno."""
    for id_ in ("aiko", "ren"):
        project.characters[id_].appearance.insert(0, "solo")
    prompts = panel_prompts(project, panel(characters=[AIKO, REN]), set())
    assert not any("solo" in text for text in (prompts.prompt, *(p for p, _ in prompts.characters)))


def test_prompt_over_shoulder(project):
    """Sopra la spalla: in due si guardano, da soli si è di spalle."""
    two = panel_prompts(project, panel(shot="over-shoulder", characters=[AIKO, REN]), set())
    assert all(in_order(p, "upper body", "facing another") for p in (two.prompt, two.characters[0][0]))
    one = panel_prompts(project, panel(shot="over-shoulder", characters=[AIKO]), set()).prompt
    assert in_order(one, "upper body", "from behind") and "facing another" not in one


# --- dimensioni e regioni ----------------------------------------------------------


@pytest.mark.parametrize(
    "size, expected",
    [((500, 500), (1024, 1024)), ((3000, 1000), (1536, 640)), ((700, 1000), (832, 1216)), ((1000, 1290), (896, 1152))],
)
def test_bucket(size, expected):
    """Si sceglie il formato SDXL con le proporzioni più vicine, qualunque sia la dimensione."""
    assert bucket(*size) == expected


@pytest.mark.parametrize("width, n", [(1216, 2), (1024, 3), (1344, 4)])
def test_bands_cover_width(width, n):
    """Le fasce sono contigue e coprono tutta la larghezza."""
    result = bands(width, n)
    assert result[0][0] == 0 and sum(w for _, w in result) == width
    assert all(x + w == following for (x, w), (following, _) in zip(result, result[1:]))


def test_place_pose():
    """In una fascia larga la tela occupa tutta l'altezza, senza deformarsi, dal lato indicato."""
    corners = [(0, 0), CANVAS, None]
    (left, top), (right, bottom), hidden = place_pose(corners, (0, 1216), 832, "right")
    assert hidden is None and (top, bottom, right) == (0, 832, 1216)
    assert (right - left) / (bottom - top) == pytest.approx(CANVAS[0] / CANVAS[1], abs=0.01)


@pytest.mark.parametrize("name", [p.stem for p in sorted(POSES.glob("*.json"))])
def test_place_pose_narrow(name):
    """In una fascia stretta conta la larghezza della persona, non i margini vuoti: resta grande e non esce."""
    before = [p for p in load_pose(POSES / f"{name}.json") if p]
    after = [p for p in place_pose(load_pose(POSES / f"{name}.json"), (416, 416), 1216, "center") if p]
    xs, ys = zip(*after)
    assert min(xs) >= 416 + RADIUS - 1 and max(xs) <= 832 - RADIUS + 1 and min(ys) >= 0 and max(ys) <= 1216
    # O riempie la fascia in larghezza, o è alta quanto nella libreria.
    height = max(y for _, y in before) - min(y for _, y in before)
    assert max(xs) - min(xs) >= 416 - 2 * RADIUS - 2 or max(ys) - min(ys) == pytest.approx(height, abs=2)


# --- richieste ---------------------------------------------------------------------


def test_requests_single(project):
    """Un personaggio: LoRA della scheda e dell'oggetto, formato della cella, un seed per variante."""
    requests = panel_requests(project, "p001", project.pages["p001"].panels[0], 4, POSES)
    r = requests[0]
    assert len({x.seed for x in requests}) == 4
    assert [(x.name, x.weight) for x in r.loras] == [("aiko_v2", 0.8), ("shinai_v1", 1.0)]
    assert (r.width, r.height) == bucket(*project.layouts["grande+2-piccole"].cells[0].size_px(project.project.page))
    assert r.style == "bw" and r.checkpoint == "noobai-xl-1.1"
    assert r.regions is None and r.controlnet is None and r.ipadapter is None
    assert r.face_detail is True  # inquadratura larga


def test_requests_follow_margin(project):
    """Il formato è quello della cella con i margini del progetto."""
    project.project.page.margin_mm = 50
    r = panel_requests(project, "p001", panel(characters=[AIKO]), 1, POSES)[0]
    layout = project.layouts["grande+2-piccole"].with_margin(project.project.page)
    assert (r.width, r.height) == bucket(*layout.cells[0].size_px(project.project.page))
    assert r.width < r.height


def test_requests_face_detail_only_in_wide_shots(project):
    """Nei primi piani il volto è già grande, e senza personaggi non c'è."""
    close, empty = panel(shot="close-up", characters=[AIKO]), panel(shot="wide", location="palestra")
    for p in (close, empty):
        assert panel_requests(project, "p001", p, 1, POSES)[0].face_detail is None


def test_requests_more_variants_keep_the_first(project):
    """Aumentare le varianti aggiunge immagini senza cambiare quelle già fatte, anche col seed fisso."""
    for p in (panel(characters=[AIKO]), panel(characters=[AIKO], seed=7)):
        few, many = (panel_requests(project, "p001", p, n, POSES) for n in (2, 5))
        assert many[:2] == few
    assert [r.seed for r in many] == [7, 8, 9, 10, 11]


def test_requests_regions(project):
    """Più personaggi: una fascia ciascuno da sinistra a destra, con la LoRA solo nella sua."""
    p = panel(props=["shinai"], characters=[REN | {"position": "right"}, AIKO | {"position": "left"}])
    r = panel_requests(project, "p001", p, 1, POSES)[0]
    aiko, ren = r.regions
    assert (aiko.x, aiko.x + aiko.width, ren.x + ren.width) == (0, ren.x, r.width)
    assert "black hair" in aiko.prompt and aiko.lora.name == "aiko_v2"
    assert "blonde hair" in ren.prompt and ren.lora is None
    # La LoRA dell'oggetto vale per tutta l'immagine.
    assert [x.name for x in r.loras] == ["shinai_v1"]


def test_requests_pose(project):
    """Lo scheletro si ridisegna nel formato della vignetta, uno per ogni posa della libreria."""
    p = panel(characters=[AIKO | {"pose": "corsa"}])
    r = panel_requests(project, "p001", p, 1, POSES)[0]
    assert r.controlnet.type == "openpose"
    assert r.controlnet.image.is_relative_to(project.root / "build/poses")
    with Image.open(r.controlnet.image) as image:
        assert image.size == (r.width, r.height)
        alone = image.convert("RGB").getbbox()
    p = panel(characters=[AIKO | {"pose": "corsa", "position": "left"}, REN | {"pose": "saluto", "position": "right"}])
    r = panel_requests(project, "p001", p, 1, POSES)[0]
    with Image.open(r.controlnet.image) as image:
        both = image.convert("RGB")
    middle = r.regions[1].x
    assert both.crop((0, 0, middle, r.height)).getbbox() and both.crop((middle, 0, r.width, r.height)).getbbox()
    assert both.getbbox() != alone


def test_requests_pose_changed(project):
    """Un'altra posa va in un altro file: "Rigenera" su una variante vecchia ritrova il suo scheletro."""
    first, second = (
        panel_requests(project, "p001", panel(characters=[AIKO | {"pose": pose}]), 1, POSES)[0].controlnet.image
        for pose in ("corsa", "saluto")
    )
    assert first != second and first.exists() and second.exists()


def test_requests_location_reference(project):
    """L'immagine di riferimento del luogo entra con un peso basso, per non coprire i personaggi."""
    project.locations["palestra"].references = ["riferimenti/palestra.png"]
    r = panel_requests(project, "p001", panel(location="palestra", characters=[AIKO]), 1, POSES)[0]
    assert r.ipadapter.image == project.root / "riferimenti/palestra.png" and r.ipadapter.weight <= 0.4


# --- vignette già scelte -----------------------------------------------------------


@pytest.fixture
def chosen(project):
    """Pagina p001 di cui è già stata scelta la vignetta 2."""
    write_variant(project.root / "build/panels/p001/2", "aaa", 1, seed=99)
    choose(project.root, find_element(project.root, "panels/p001/2"), ["aaa.png"])
    return project


def cells(panels) -> list[int]:
    """Numeri di cella delle vignette."""
    return [p.cell for p in panels]


def test_skip_chosen(chosen):
    """Le vignette già scelte si saltano, tranne quella chiesta con --panel."""
    page, selections = chosen.pages["p001"], load_selections(chosen.root)
    assert cells(panels_to_render(chosen.root, "p001", page, selections)) == [1, 3]
    assert cells(panels_to_render(chosen.root, "p001", page, selections, only=2)) == [2]
    with pytest.raises(ValueError, match="vignetta 9"):
        panels_to_render(chosen.root, "p001", page, selections, only=9)


def test_chosen_but_lost(chosen):
    """build/ non è versionata: una scelta senza immagine si rigenera, col suo seed per primo."""
    (chosen.root / "build/panels/p001/2/aaa.png").unlink()
    page, selections = chosen.pages["p001"], load_selections(chosen.root)
    assert cells(panels_to_render(chosen.root, "p001", page, selections)) == [1, 2, 3]
    entry = selections["panels/p001/2"]
    requests = panel_requests(chosen, "p001", page.panels[1], 2, POSES, entry.chosen)
    assert [r.seed for r in requests][0] == 99 and len(requests) == 3


def test_example_pages_have_requests(project):
    """Ogni vignetta del progetto di esempio produce le sue richieste."""
    for name, page in project.pages.items():
        assert isinstance(page, Page)
        assert all(len(panel_requests(project, name, p, 1, POSES)) == 1 for p in page.panels)
