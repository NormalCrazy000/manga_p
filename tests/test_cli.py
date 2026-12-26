"""Test della CLI `manga`: codici di uscita e collegamento dei comandi."""

import json
import os
import shutil
from pathlib import Path

import pytest
from PIL import Image
from typer.testing import CliRunner

from conftest import write_variant
from manga import cli, doctor
from manga.characters.sheet import load_sheet
from manga.comfy.client import ComfyError
from manga.generate import Generated
from manga.project import load_project
from manga.review.server import ReviewServer
from manga.review.variants import find_element
from manga.selections import load_selections

runner = CliRunner()
REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Cartella di lavoro con config.yaml, models.yaml e custom_nodes.yaml minimi."""
    (tmp_path / "config.yaml").write_text(
        f"comfyui:\n  path: {tmp_path}/ComfyUI\nmodels_dir: {tmp_path}/models\n"
    )
    (tmp_path / "models.yaml").write_text(
        "models:\n  - {name: base, url: 'https://x', sha256: '"
        + "a" * 64
        + "', folder: checkpoints, file: base.safetensors}\n"
    )
    (tmp_path / "custom_nodes.yaml").write_text("nodes: []\n")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_doctor_exit_code(project, monkeypatch):
    """doctor esce con 0 se tutto è OK e con 1 se un controllo fallisce."""
    monkeypatch.setattr(cli, "run_checks", lambda cfg, models, nodes, client: [doctor.Check("a", True, "ok")])
    assert runner.invoke(cli.app, ["doctor"]).exit_code == 0
    monkeypatch.setattr(
        cli, "run_checks", lambda cfg, models, nodes, client: [doctor.Check("a", False, "no", "x")]
    )
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 1 and "ERRORE  a: no" in result.output


def test_doctor_smoke_uses_first_checkpoint(project, monkeypatch):
    """--smoke usa il primo checkpoint di models.yaml e salva in build/smoke.png."""
    monkeypatch.setattr(cli, "run_checks", lambda cfg, models, nodes, client: [])
    called = {}

    def fake_smoke(url, ckpt, out, client):
        called.update(ckpt=ckpt, out=out)
        return 12.3

    monkeypatch.setattr(cli, "smoke", fake_smoke)
    result = runner.invoke(cli.app, ["doctor", "--smoke"])
    assert result.exit_code == 0, result.output
    assert called == {"ckpt": "base.safetensors", "out": project / "build/smoke.png"}
    assert "12.3" in result.output


def test_doctor_smoke_failure(project, monkeypatch):
    """Uno smoke test fallito si stampa come ERRORE ed esce con 1."""
    monkeypatch.setattr(cli, "run_checks", lambda cfg, models, nodes, client: [])

    def fail(*args):
        raise RuntimeError("ComfyUI spenta")

    monkeypatch.setattr(cli, "smoke", fail)
    result = runner.invoke(cli.app, ["doctor", "--smoke"])
    assert result.exit_code == 1 and "ComfyUI spenta" in result.output


def test_doctor_smoke_without_checkpoint(project, monkeypatch):
    """Senza checkpoint in models.yaml lo smoke test è un ERRORE leggibile, non un traceback."""
    monkeypatch.setattr(cli, "run_checks", lambda cfg, models, nodes, client: [])
    (project / "models.yaml").write_text("models: []\n")
    result = runner.invoke(cli.app, ["doctor", "--smoke"])
    assert result.exit_code == 1 and "ERRORE  smoke test" in result.output


def test_models_download(project, monkeypatch):
    """models download scarica e poi scrive extra_model_paths.yaml."""
    calls = []
    monkeypatch.setattr(
        cli, "download_models", lambda cfg, models, only, echo: calls.append(("dl", only))
    )
    monkeypatch.setattr(cli, "write_extra_model_paths", lambda cfg: calls.append(("paths",)))
    result = runner.invoke(cli.app, ["models", "download", "--only", "base"])
    assert result.exit_code == 0, result.output
    assert calls == [("dl", "base"), ("paths",)]


def test_config_error_is_readable(project):
    """Un config.yaml non valido stampa l'errore senza traceback."""
    (project / "config.yaml").write_text("comfyui: {}\n")
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 1 and "config.yaml" in result.output


# --- manga new / manga validate ----------------------------------------------------


@pytest.fixture
def repo_dir(tmp_path, monkeypatch):
    """Cartella di lavoro con i layout del repo, come la radice del repo."""
    shutil.copytree(REPO / "assets/layouts", tmp_path / "assets/layouts")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_new_then_validate(repo_dir):
    """`manga new` crea projects/<nome>, che `manga validate` accetta."""
    result = runner.invoke(cli.app, ["new", "prova"])
    assert result.exit_code == 0, result.output
    assert (repo_dir / "projects/prova/project.yaml").exists()
    result = runner.invoke(cli.app, ["validate", "prova"])
    assert result.exit_code == 0 and "OK" in result.output


def test_new_existing_project(repo_dir):
    """`manga new` su un progetto esistente è un errore, senza traceback."""
    (repo_dir / "projects/prova").mkdir(parents=True)
    result = runner.invoke(cli.app, ["new", "prova"])
    assert result.exit_code == 1 and "esiste già" in result.output


@pytest.mark.parametrize("command", ["new", "validate"])
def test_project_name_stays_in_projects(repo_dir, command):
    """Un nome con percorso (../x) è rifiutato: i progetti stanno solo in projects/."""
    result = runner.invoke(cli.app, [command, "../fuori"])
    assert result.exit_code == 1 and "nome" in result.output
    assert not (repo_dir / "fuori").exists()


def test_validate_prints_errors(repo_dir):
    """`manga validate` stampa ogni errore ed esce con 1."""
    runner.invoke(cli.app, ["new", "prova"])
    (repo_dir / "projects/prova/project.yaml").write_text("style: bw\n")
    result = runner.invoke(cli.app, ["validate", "prova"])
    assert result.exit_code == 1 and "ERRORE" in result.output and "title" in result.output


# --- skill testo-a-yaml -------------------------------------------------------------

TEXT_TO_YAML = REPO / "tests/fixtures/testo-a-yaml"


def test_text_to_yaml_example_is_valid(repo_dir):
    """Lo YAML atteso dai testi di esempio, aggiunto al progetto di esempio, supera `manga validate`."""
    root = repo_dir / "projects/esempio"
    shutil.copytree(REPO / "projects/esempio", root, ignore=shutil.ignore_patterns("build", "selections.yaml"))
    expected = TEXT_TO_YAML / "atteso"
    for f in expected.rglob("*.yaml"):
        target = root / f.relative_to(expected)
        # La skill riusa le schede e le pagine esistenti, non le sostituisce.
        assert not target.exists()
        shutil.copy(f, target)
    result = runner.invoke(cli.app, ["validate", "esempio"])
    assert result.exit_code == 0, result.output
    # Uno in più di personaggi, luoghi e pagine; lo shinai è quello già definito.
    assert "3 personaggi, 1 oggetti, 2 luoghi, 3 pagine" in result.output


def test_text_to_yaml_skill_shows_the_tested_example():
    """Gli esempi nella skill sono i file della fixture: così restano validi quando cambia lo schema."""
    skill = (REPO / ".claude/skills/testo-a-yaml/SKILL.md").read_text()
    files = [f for f in TEXT_TO_YAML.rglob("*") if f.is_file()]
    assert files
    for f in files:
        assert f.read_text() in skill, f.name


# --- manga gen ---------------------------------------------------------------------


@pytest.fixture
def gen_requests(project, monkeypatch):
    """Sostituisce il motore di generazione; restituisce le richieste ricevute."""
    requests = []

    def fake(request, cfg, models, out_dir, client):
        requests.append(request)
        return Generated(out_dir / "abc.png", cached=len(requests) > 1)

    monkeypatch.setattr(cli, "generate", fake)
    return requests


def test_gen(gen_requests):
    """`manga gen` passa prompt, seed e LoRA al motore e dice se l'immagine era già in cache."""
    args = ["gen", "--prompt", "1girl", "--seed", "5", "--lora", "aiko_v1:0.8", "--lora", "ren_v1:1"]
    result = runner.invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    assert "generata" in result.output and "abc.png" in result.output
    r = gen_requests[0]
    assert (r.prompt, r.seed, r.checkpoint) == ("1girl", 5, "base")
    assert [(x.name, x.weight) for x in r.loras] == [("aiko_v1", 0.8), ("ren_v1", 1.0)]
    assert "già presente" in runner.invoke(cli.app, args).output


@pytest.mark.parametrize("lora", ["aiko_v1", "aiko_v1:forte", ":1"])
def test_gen_bad_lora(gen_requests, lora):
    """Una LoRA non nella forma nome:peso è un errore leggibile."""
    result = runner.invoke(cli.app, ["gen", "--prompt", "x", "--seed", "1", "--lora", lora])
    assert result.exit_code == 1 and "nome:peso" in result.output and not gen_requests


@pytest.mark.parametrize("error", [ComfyError("ComfyUI spenta"), ValueError("LoRA mancante")])
def test_gen_error(gen_requests, monkeypatch, error):
    """Gli errori del motore si stampano ed escono con 1, senza traceback."""

    def fail(*_):
        raise error

    monkeypatch.setattr(cli, "generate", fail)
    result = runner.invoke(cli.app, ["gen", "--prompt", "x", "--seed", "1"])
    assert result.exit_code == 1 and f"ERRORE  {error}" in result.output


# --- manga review / manga select ---------------------------------------------------


@pytest.fixture
def reviewed(project):
    """Progetto "prova" con due varianti di una vignetta e tre immagini di dataset."""
    root = project / "projects/prova"
    runner.invoke(cli.app, ["new", "prova"])
    write_variant(root / "build/panels/p001/1", "bbb", 1)
    write_variant(root / "build/panels/p001/1", "aaa", 2)
    for i in (1, 2, 3):
        write_variant(root / "build/characters/aiko/dataset", f"d{i}", i)
    return root


def test_select(reviewed):
    """`manga select` registra la variante n, con la stessa numerazione della pagina."""
    result = runner.invoke(cli.app, ["select", "prova", "panels/p001/1", "2"])
    assert result.exit_code == 0 and "aaa.png" in result.output
    assert load_selections(reviewed)["panels/p001/1"].chosen[0].key == "aaa"


def test_select_many(reviewed):
    """Per un dataset si indicano più numeri."""
    result = runner.invoke(cli.app, ["select", "prova", "characters/aiko/dataset", "1", "3"])
    assert result.exit_code == 0, result.output
    assert [c.key for c in load_selections(reviewed)["characters/aiko/dataset"].chosen] == ["d1", "d3"]


@pytest.mark.parametrize(
    "args", [["panels/p001/1", "3"], ["panels/p001/1", "0"], ["panels/p001/1", "1", "2"], ["panels/p009/1", "1"]]
)
def test_select_error(reviewed, args):
    """Numero o elemento inesistente, o più scelte per una vignetta: errore senza traceback."""
    result = runner.invoke(cli.app, ["select", "prova", *args])
    assert result.exit_code == 1 and "ERRORE" in result.output
    assert not (reviewed / "selections.yaml").exists()


def test_review(reviewed, monkeypatch):
    """`manga review` stampa l'indirizzo, serve il target e genera col motore e i modelli configurati."""
    served, generated = [], []

    def serve(self):
        served.append(self)
        self.generate("richiesta", Path("out"))
        raise KeyboardInterrupt  # come Ctrl+C dell'utente

    monkeypatch.setattr(ReviewServer, "serve_forever", serve)
    monkeypatch.setattr(cli, "generate", lambda *args: generated.append(args))
    result = runner.invoke(cli.app, ["review", "prova", "--target", "panels"])
    assert result.exit_code == 0, result.output
    assert served[0].url in result.output
    assert [e["id"] for e in served[0].state()["elements"]] == ["panels/p001/1"]
    assert generated[0][0] == "richiesta" and generated[0][3] == Path("out")


@pytest.mark.parametrize("args", [["prova", "--target", "panels/p009"], ["assente"]])
def test_review_error(reviewed, args):
    """Senza varianti da mostrare o senza progetto il server non parte."""
    result = runner.invoke(cli.app, ["review", *args])
    assert result.exit_code == 1 and "ERRORE" in result.output


# --- manga character ----------------------------------------------------------------


@pytest.fixture
def character(project, monkeypatch):
    """Progetto "prova" con la scheda protagonista e un motore finto che scrive le varianti."""
    root = project / "projects/prova"
    runner.invoke(cli.app, ["new", "prova"])
    # Il progetto di esempio usa il checkpoint di default, qui assente.
    (root / "project.yaml").write_text("title: Prova\ncheckpoint: base\n")

    def fake(request, cfg, models, out_dir, client):
        # Come il motore: una chiave per richiesta e nessuna riscrittura delle immagini già fatte.
        key = f"k{request.seed}"
        cached = (out_dir / f"{key}.png").exists()
        if not cached:
            write_variant(out_dir, key, request.seed, seed=request.seed)
        return Generated(out_dir / f"{key}.png", cached)

    monkeypatch.setattr(cli, "generate", fake)
    return root


def test_character_flow(character):
    """Candidati → canonico → dataset → scelte in selected/, con il passo successivo stampato."""
    result = runner.invoke(cli.app, ["character", "candidates", "prova", "protagonista"])
    assert result.exit_code == 0, result.output
    assert "[12/12]" in result.output
    assert "manga review prova --target characters/protagonista/candidates" in result.output

    dataset = ["character", "dataset", "prova", "protagonista"]
    result = runner.invoke(cli.app, dataset)
    assert result.exit_code == 1 and "ERRORE" in result.output and "scegli" in result.output

    runner.invoke(cli.app, ["select", "prova", "characters/protagonista/candidates", "3"])
    result = runner.invoke(cli.app, dataset)
    assert result.exit_code == 0, result.output
    assert "[40/40]" in result.output and "almeno 15" in result.output
    # Dopo un cambio di canonico la pagina mostra ancora le vecchie scelte: il messaggio lo chiarisce.
    assert "precedenti non contano" in result.output
    canonical = load_sheet(character, "protagonista").data.canonical_image
    assert canonical == "build/characters/protagonista/selected/canonical.png"

    numbers = [str(i) for i in range(1, 16)]
    runner.invoke(cli.app, ["select", "prova", "characters/protagonista/dataset", *numbers[:14]])
    result = runner.invoke(cli.app, dataset)
    assert result.exit_code == 1 and "almeno 15" in result.output
    runner.invoke(cli.app, ["select", "prova", "characters/protagonista/dataset", *numbers])
    result = runner.invoke(cli.app, dataset)
    assert result.exit_code == 0 and "15 immagini" in result.output
    assert len(list((character / "build/characters/protagonista/selected").glob("*.png"))) == 16


@pytest.mark.parametrize("command", ["candidates", "dataset"])
@pytest.mark.parametrize("args", [["prova", "assente"], ["assente", "protagonista"]])
def test_character_error(character, command, args):
    """Progetto o scheda inesistenti: errore senza traceback."""
    result = runner.invoke(cli.app, ["character", command, *args])
    assert result.exit_code == 1 and "ERRORE" in result.output


# --- manga lora ---------------------------------------------------------------------


def test_lora_flow(character, project, monkeypatch):
    """Didascalie → addestramento → prova → approvazione, col passo successivo stampato."""
    selected = character / "build/characters/protagonista/selected"
    selected.mkdir(parents=True)
    for name in ("canonical", "a"):
        (selected / f"{name}.png").touch()
    monkeypatch.setattr(cli, "load_tagger", lambda cfg, models: lambda path: ["smile"])
    result = runner.invoke(cli.app, ["lora", "caption", "prova", "protagonista"])
    assert result.exit_code == 0 and "2 didascalie" in result.output, result.output
    assert (selected / "a.txt").read_text() == "protagonista, smile\n"

    test = ["lora", "test", "prova", "protagonista"]
    result = runner.invoke(cli.app, test)
    assert result.exit_code == 1 and "manga lora train" in result.output

    lora = project / "models/loras/protagonista_v1.safetensors"

    def fake_train(root, sheet, cfg, checkpoint, overrides):
        assert (checkpoint.name, overrides) == ("base", Path("miei.toml"))
        lora.parent.mkdir(parents=True)
        lora.touch()
        lora.with_suffix(".json").write_text('{"project": "prova"}')
        return lora

    monkeypatch.setattr(cli, "check_vram", lambda url, client: None)
    monkeypatch.setattr(cli, "train", fake_train)
    result = runner.invoke(cli.app, ["lora", "train", "prova", "protagonista", "--config", "miei.toml"])
    assert result.exit_code == 0 and "protagonista_v1" in result.output, result.output

    result = runner.invoke(cli.app, test)
    assert result.exit_code == 0 and "[4/4]" in result.output, result.output
    assert "--target characters/protagonista/lora/v1" in result.output
    assert "manga lora approve prova protagonista 1" in result.output
    # Le immagini di prova si vedono nella pagina di scelta.
    assert len(find_element(character, "characters/protagonista/lora/v1").variants) == 4

    result = runner.invoke(cli.app, ["lora", "approve", "prova", "protagonista", "1"])
    assert result.exit_code == 0, result.output
    assert load_sheet(character, "protagonista").data.lora.version == 1


def test_lora_train_vram(character, monkeypatch):
    """Con ComfyUI che occupa la memoria l'addestramento non parte."""

    def busy(url, client):
        raise ValueError("ComfyUI occupa 6 GB")

    monkeypatch.setattr(cli, "check_vram", busy)
    monkeypatch.setattr(cli, "train", lambda *_: pytest.fail("non deve partire"))
    result = runner.invoke(cli.app, ["lora", "train", "prova", "protagonista"])
    assert result.exit_code == 1 and "ERRORE  ComfyUI occupa" in result.output


@pytest.mark.parametrize("args", [["caption"], ["train"], ["test"], ["approve", "1"]])
def test_lora_unknown_sheet(character, args):
    """Scheda inesistente: errore senza traceback, in ogni comando."""
    result = runner.invoke(cli.app, ["lora", args[0], "prova", "assente", *args[1:]])
    assert result.exit_code == 1 and "ERRORE" in result.output


# --- vignette e pose ---------------------------------------------------------------


@pytest.fixture
def storyboard(character, repo_dir):
    """Il progetto di esempio, con i layout e le pose del repo, e un motore finto."""
    root = character.parent / "storia"
    shutil.copytree(REPO / "projects/esempio", root, ignore=shutil.ignore_patterns("build", "selections.yaml"))
    return root


def test_render(storyboard):
    """Una cartella per vignetta; quelle già scelte si saltano, tranne con --panel."""
    result = runner.invoke(cli.app, ["render", "storia", "p001", "--variants", "2"])
    assert result.exit_code == 0, result.output
    folder = storyboard / "build/panels/p001"
    assert {p.name: len(list(p.glob("*.png"))) for p in folder.iterdir()} == {"1": 2, "2": 2, "3": 2}
    assert "manga review storia --target panels/p001" in result.output

    for cell in (1, 2, 3):
        runner.invoke(cli.app, ["select", "storia", f"panels/p001/{cell}", "1"])
    result = runner.invoke(cli.app, ["render", "storia", "p001"])
    assert result.exit_code == 0 and "già scelte" in result.output
    assert len(list(folder.rglob("*.png"))) == 6

    # Senza --variants valgono le 4 di project.yaml.
    result = runner.invoke(cli.app, ["render", "storia", "p001", "--panel", "2"])
    assert result.exit_code == 0, result.output
    assert [len(list((folder / c).glob("*.png"))) for c in "123"] == [2, 4, 2]


def test_render_errors(storyboard):
    """Pagina o vignetta inesistente: errore che la nomina."""
    for args, message in ((["p009"], "p009"), (["p001", "--panel", "9"], "vignetta 9")):
        result = runner.invoke(cli.app, ["render", "storia", *args])
        assert result.exit_code == 1 and "ERRORE" in result.output and message in result.output


def test_pose_extract(project, monkeypatch):
    """La posa estratta va nella libreria; gli errori si stampano senza traceback."""
    calls = []

    def fake(image, name, poses_dir, client, force):
        calls.append((image, name, poses_dir, force))
        if not force:
            raise ValueError(f"posa {name} già presente")
        return poses_dir / f"{name}.json"

    monkeypatch.setattr(cli, "extract_pose", fake)
    result = runner.invoke(cli.app, ["pose", "extract", "foto.png", "salto"])
    assert result.exit_code == 1 and "ERRORE  posa salto già presente" in result.output
    result = runner.invoke(cli.app, ["pose", "extract", "foto.png", "salto", "--force"])
    assert result.exit_code == 0 and "assets/poses/salto.json" in result.output
    assert calls[-1] == (Path("foto.png"), "salto", Path("assets/poses"), True)


# --- auto-review -------------------------------------------------------------------


def test_autoreview(storyboard):
    """prepare stampa il riepilogo in JSON, write legge gli esiti dallo standard input."""
    folder = storyboard / "build/panels/p001/1"
    write_variant(folder, "aaa", 1)
    result = runner.invoke(cli.app, ["autoreview", "prepare", "storia", "p001"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)[0]["variants"][0]["file"] == "aaa.png"

    checks = dict.fromkeys(("traits", "anatomy", "characters", "color"), True) | {"text": False}
    verdicts = {"aaa.png": {"discarded": True, "reason": "filigrana", "checks": checks}}
    write = ["autoreview", "write", "storia", "panels/p001/1"]
    result = runner.invoke(cli.app, write, input=json.dumps(verdicts))
    assert result.exit_code == 0 and "scartate 1 di 1" in result.output
    assert (folder / "review.json").exists()
    assert json.loads(runner.invoke(cli.app, ["autoreview", "prepare", "storia", "p001"]).output) == []

    for args, text in ((write, "{"), (["autoreview", "prepare", "storia", "p009"], None)):
        result = runner.invoke(cli.app, args, input=text)
        assert result.exit_code == 1 and "ERRORE" in result.output


# --- impaginazione -----------------------------------------------------------------


def test_compose(storyboard, monkeypatch):
    """Compone la pagina dalle vignette scelte; se ne manca una, l'errore la nomina."""
    result = runner.invoke(cli.app, ["compose", "storia", "p001"])
    assert result.exit_code == 1 and "ERRORE" in result.output and "panels/p001/1" in result.output

    for cell in (1, 2, 3):
        folder = storyboard / f"build/panels/p001/{cell}"
        write_variant(folder, "v", 1)
        Image.new("L", (64, 64), 0).save(folder / "v.png")
        runner.invoke(cli.app, ["select", "storia", f"panels/p001/{cell}", "1"])
    monkeypatch.setattr(cli, "upscale", lambda source, folder, models, client: source)
    result = runner.invoke(cli.app, ["compose", "storia", "p001"])
    assert result.exit_code == 0, result.output
    assert "projects/storia/build/pages/p001_art.png" in result.output


# --- balloon -----------------------------------------------------------------------


def test_letter_and_page(storyboard, monkeypatch):
    """letter aggiunge i balloon alla pagina composta; page fa prima anche la composizione."""
    monkeypatch.setattr(cli, "FONTS", REPO / "assets/fonts")
    monkeypatch.setattr(cli, "load_detector", lambda cfg, models: lambda image: [])
    monkeypatch.setattr(cli, "upscale", lambda source, folder, models, client: source)
    for cell in (1, 2, 3):
        folder = storyboard / f"build/panels/p001/{cell}"
        write_variant(folder, "v", 1)
        Image.new("L", (64, 64), 0).save(folder / "v.png")
        runner.invoke(cli.app, ["select", "storia", f"panels/p001/{cell}", "1"])

    result = runner.invoke(cli.app, ["letter", "storia", "p001"])
    assert result.exit_code == 1 and "ERRORE" in result.output and "manga compose" in result.output

    result = runner.invoke(cli.app, ["page", "storia", "p001"])
    assert result.exit_code == 0, result.output
    assert (storyboard / "build/pages/p001_art.png").exists()
    final = storyboard / "build/pages/p001.png"
    final.unlink()
    result = runner.invoke(cli.app, ["letter", "storia", "p001"])
    assert result.exit_code == 0 and "projects/storia/build/pages/p001.png" in result.output
    assert final.exists()


def test_letter_warnings(storyboard, monkeypatch):
    """Un avviso si stampa senza far fallire il comando."""
    monkeypatch.setattr(cli, "load_detector", lambda cfg, models: None)
    monkeypatch.setattr(cli, "letter_page", lambda *args: (Path("p001.png"), ["battuta 1 non entra"]))
    result = runner.invoke(cli.app, ["letter", "storia", "p001"])
    assert result.exit_code == 0 and "AVVISO  battuta 1 non entra" in result.output


def test_page_checks_detector_first(storyboard, monkeypatch):
    """Se manca il modello dei volti, page si ferma prima dell'ingrandimento, che è lungo."""
    composed = []
    monkeypatch.setattr(cli, "compose_page", lambda *args: composed.append(args))
    result = runner.invoke(cli.app, ["page", "storia", "p001"])
    assert result.exit_code == 1 and "detect" in result.output and composed == []


# --- esportazione ------------------------------------------------------------------


@pytest.fixture
def ready(storyboard, monkeypatch):
    """Il progetto di esempio con tutte le vignette scelte, senza bisogno di ComfyUI né del modello dei volti."""
    monkeypatch.setattr(cli, "FONTS", REPO / "assets/fonts")
    monkeypatch.setattr(cli, "load_detector", lambda cfg, models: lambda image: [])
    monkeypatch.setattr(cli, "upscale", lambda source, folder, models, client: source)
    for page in ("p001", "p002"):
        for panel in load_project(storyboard, cli.LAYOUTS).pages[page].panels:
            element = f"panels/{page}/{panel.cell}"
            write_variant(storyboard / "build" / element, "v", 1)
            Image.new("L", (64, 64), 0).save(storyboard / "build" / element / "v.png")
            runner.invoke(cli.app, ["select", "storia", element, "1"])
    return storyboard


def test_export(ready):
    """Prepara le pagine mancanti ed esporta nei tre formati; la seconda volta non rifà nulla."""
    result = runner.invoke(cli.app, ["export", "storia"])
    assert result.exit_code == 0, result.output
    assert result.output.count("con testo") == 2
    export = ready / "build/export"
    assert sorted(p.name for p in export.iterdir()) == ["png", "storia.cbz", "storia.pdf"]
    assert "projects/storia/build/export/storia.pdf" in result.output

    result = runner.invoke(cli.app, ["export", "storia", "--no-build"])
    assert result.exit_code == 0 and "con testo" not in result.output

    # Si rifà solo la pagina cambiata.
    os.utime(ready / "pages/p002.yaml", (4e9, 4e9))
    result = runner.invoke(cli.app, ["export", "storia", "--format", "cbz"])
    assert result.exit_code == 0 and result.output.count("con testo") == 1


def test_export_options(ready):
    """--pages e --format limitano pagine e uscite: le altre pagine non si preparano nemmeno."""
    result = runner.invoke(cli.app, ["export", "storia", "--pages", "2", "--format", "png, cbz"])
    assert result.exit_code == 0, result.output
    assert not (ready / "build/pages/p001.png").exists()
    assert sorted(p.name for p in (ready / "build/export").iterdir()) == ["png", "storia.cbz"]


def test_export_no_build(ready):
    """Con --no-build le pagine da rifare sono un errore che le nomina tutte, e non si scrive nulla."""
    result = runner.invoke(cli.app, ["export", "storia", "--no-build"])
    assert result.exit_code == 1 and "ERRORE" in result.output and "p001, p002" in result.output
    assert not (ready / "build/pages").exists() and not (ready / "build/export").exists()


def test_export_errors(ready):
    """Formato o pagina sconosciuti si segnalano prima di preparare le pagine."""
    for args, message in ((["--format", "png,epub"], "epub"), (["--pages", "1-9"], "9")):
        result = runner.invoke(cli.app, ["export", "storia", *args])
        assert result.exit_code == 1 and "ERRORE" in result.output and message in result.output
    assert not (ready / "build/pages").exists()
