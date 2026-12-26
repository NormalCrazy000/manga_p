"""CLI `manga`: punto d'ingresso dei comandi della pipeline."""

import json
import re
from pathlib import Path

import httpx
import typer

from manga.characters.sheet import (
    MIN_CHOSEN,
    candidate_requests,
    dataset_requests,
    fix_canonical,
    load_sheet,
    select_dataset,
)
from manga.comfy.client import ComfyClient, ComfyError
from manga.compose.page import compose_page, upscale
from manga.config import ConfigError, load_config, load_custom_nodes, load_models
from manga.doctor import format_check, run_checks, smoke
from manga.export import FORMATS, export_chapter, select_pages, stale_pages
from manga.generate import MAX_SEED, GenRequest, Lora, generate
from manga.lettering.balloons import letter_page
from manga.lettering.detect import Detector, load_detector
from manga.models import download_models, write_extra_model_paths
from manga.panels.render import panel_requests, panels_to_render
from manga.poses import extract_pose
from manga.project import MangaProject, ProjectError, load_project, load_yaml, new_project
from manga.review.autoreview import prepare, write_review
from manga.review.server import ReviewServer
from manga.review.variants import find_element, list_elements
from manga.schema import ID_PATTERN
from manga.schema.project import Project
from manga.selections import Entry, choose, load_selections
from manga.training.caption import load_tagger, write_captions
from manga.training.evaluate import approve, evaluation_requests
from manga.training.train import check_vram, latest_version, train

app = typer.Typer(no_args_is_help=True, help="Pipeline locale per creare manga da YAML.")
models_app = typer.Typer(no_args_is_help=True, help="Gestione dei modelli in models_dir.")
app.add_typer(models_app, name="models")
character_app = typer.Typer(no_args_is_help=True, help="Creazione di personaggi e oggetti.")
app.add_typer(character_app, name="character")
lora_app = typer.Typer(no_args_is_help=True, help="Addestramento delle LoRA di personaggi e oggetti.")
app.add_typer(lora_app, name="lora")
pose_app = typer.Typer(no_args_is_help=True, help="Libreria di pose (assets/poses/).")
app.add_typer(pose_app, name="pose")
autoreview_app = typer.Typer(no_args_is_help=True, help="Controllo delle varianti da parte di Claude Code.")
app.add_typer(autoreview_app, name="autoreview")

# config.yaml, models.yaml, custom_nodes.yaml, projects/ e assets/ stanno alla radice del repo: i comandi si lanciano da lì.
CONFIG = Path("config.yaml")
MODELS = Path("models.yaml")
CUSTOM_NODES = Path("custom_nodes.yaml")
PROJECTS = Path("projects")
LAYOUTS = Path("assets/layouts")
POSES = Path("assets/poses")
FONTS = Path("assets/fonts")


def _load():
    """Carica config e modelli; un errore si stampa ed esce con 1, senza traceback."""
    try:
        return load_config(CONFIG), load_models(MODELS)
    except ConfigError as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)


@app.command(name="doctor")
def doctor_cmd(
    smoke_test: bool = typer.Option(
        False, "--smoke", help="Genera anche un'immagine di prova in build/smoke.png."
    ),
) -> None:
    """Verifica driver NVIDIA, CUDA, ComfyUI, nodi custom, modelli e sd-scripts."""
    cfg, models = _load()
    try:
        nodes = load_custom_nodes(CUSTOM_NODES)
    except ConfigError as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    client = httpx.Client()
    checks = run_checks(cfg, models, nodes, client)
    for c in checks:
        typer.echo(format_check(c))
    failed = any(not c.ok for c in checks)
    if smoke_test:
        # Il checkpoint base è il primo di models.yaml.
        ckpt = next((m.file for m in models if m.folder == "checkpoints"), None)
        out = Path.cwd() / "build/smoke.png"
        try:
            if ckpt is None:
                raise RuntimeError("nessun checkpoint in models.yaml")
            seconds = smoke(cfg.comfyui.url, ckpt, out, client)
            typer.echo(f"OK      smoke test: {out} in {seconds:.1f} s")
        except (httpx.HTTPError, RuntimeError) as e:
            typer.echo(f"ERRORE  smoke test: {e}")
            failed = True
    if failed:
        raise typer.Exit(1)


@models_app.command("download")
def models_download(
    only: str | None = typer.Option(None, "--only", help="Scarica solo il modello con questo nome."),
) -> None:
    """Scarica i modelli di models.yaml, verifica lo sha256 e collega la cartella a ComfyUI."""
    cfg, models = _load()
    try:
        download_models(cfg, models, only=only, echo=typer.echo)
    except (ValueError, httpx.HTTPError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    typer.echo(f"scritto       {write_extra_model_paths(cfg)}")


def _parse_lora(value: str) -> Lora:
    """Interpreta `nome:peso` dell'opzione --lora."""
    name, _, weight = value.rpartition(":")
    try:
        if not name:
            raise ValueError
        return Lora(name=name, weight=float(weight))
    except ValueError:
        raise ValueError(f"--lora {value}: usa la forma nome:peso, es. aiko_v1:0.8") from None


@app.command()
def gen(
    prompt: str = typer.Option(help="Tag Danbooru separati da virgole; quelli dello stile bw si aggiungono da soli."),
    seed: int = typer.Option(min=0, max=MAX_SEED, help="Stesso seed e stessi parametri: stessa immagine."),
    lora: list[str] = typer.Option([], "--lora", help="LoRA di models/loras come nome:peso; ripetibile."),
) -> None:
    """Genera un'immagine di prova in build/gen/, col primo checkpoint di models.yaml."""
    cfg, models = _load()
    try:
        ckpt = next((m.name for m in models if m.folder == "checkpoints"), None)
        if ckpt is None:
            raise ValueError("nessun checkpoint in models.yaml")
        request = GenRequest(prompt=prompt, checkpoint=ckpt, seed=seed, loras=[_parse_lora(v) for v in lora])
        result = generate(request, cfg, models, Path("build/gen"), ComfyClient(cfg.comfyui.url))
    except (ValueError, ComfyError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    typer.echo(f"{'già presente' if result.cached else 'generata':<13} {result.path}")


def _project_dir(nome: str) -> Path:
    """Cartella del progetto; il nome segue le regole degli id, così resta dentro projects/."""
    if not re.fullmatch(ID_PATTERN, nome):
        typer.echo(f"ERRORE  nome non valido: {nome} (solo minuscole, cifre, - e _)", err=True)
        raise typer.Exit(1)
    return PROJECTS / nome


@app.command()
def new(nome: str = typer.Argument(help="Nome del progetto, creato in projects/<nome>.")) -> None:
    """Crea un progetto con file di esempio commentati."""
    root = _project_dir(nome)
    try:
        new_project(root)
    except FileExistsError as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    typer.echo(f"creato        {root}")


@app.command()
def validate(nome: str = typer.Argument(help="Nome del progetto in projects/.")) -> None:
    """Valida tutti i file YAML del progetto e i riferimenti tra loro."""
    try:
        p = load_project(_project_dir(nome), LAYOUTS)
    except ProjectError as e:
        for error in e.errors:
            typer.echo(f"ERRORE  {error}")
        raise typer.Exit(1)
    typer.echo(
        f"OK      {nome}: {len(p.characters)} personaggi, {len(p.props)} oggetti, "
        f"{len(p.locations)} luoghi, {len(p.pages)} pagine"
    )


def _load_settings(root: Path) -> Project:
    """Carica solo project.yaml: un errore in una pagina dello storyboard non blocca gli altri comandi."""
    path = root / "project.yaml"
    if not path.exists():
        raise ProjectError([f"{path}: file mancante"])
    errors: list[str] = []
    project, _ = load_yaml(path, Project, errors)
    if project is None:
        raise ProjectError(errors)
    return project


@app.command()
def review(
    nome: str = typer.Argument(help="Nome del progetto in projects/."),
    target: str | None = typer.Option(
        None, "--target", help="Solo un elemento o un gruppo, es. panels/p001 o characters/aiko/dataset."
    ),
) -> None:
    """Avvia la pagina locale per scegliere le varianti e ne stampa l'indirizzo; si ferma con Ctrl+C."""
    root = _project_dir(nome)
    cfg, models = _load()
    try:
        project = _load_settings(root)
        if not list_elements(root, target):
            raise ValueError(f"nessuna variante da scegliere in {root / 'build' / (target or '')}")
    except (ValueError, ProjectError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    server = ReviewServer(
        root,
        target,
        project.variants,
        lambda request, out_dir: generate(request, cfg, models, out_dir, ComfyClient(cfg.comfyui.url)),
    )
    typer.echo(f"pagina        {server.url}  (Ctrl+C per chiudere)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


@app.command()
def select(
    nome: str = typer.Argument(help="Nome del progetto in projects/."),
    elemento: str = typer.Argument(help="Id mostrato nella pagina, es. panels/p001/1."),
    n: list[int] = typer.Argument(help="Numero della variante; più numeri per un dataset."),
) -> None:
    """Registra una scelta in selections.yaml senza aprire la pagina, al posto della precedente."""
    root = _project_dir(nome)
    try:
        element = find_element(root, elemento)
        count = len(element.variants)
        wrong = [i for i in n if not 1 <= i <= count]
        if wrong:
            raise ValueError(f"{elemento}: variante {wrong[0]} inesistente (sono da 1 a {count})")
        files = [element.variants[i - 1].file for i in dict.fromkeys(n)]
        choose(root, element, files)
    except (ValueError, ProjectError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    for file in files:
        typer.echo(f"scelta        {element.folder / file}")


def _generate_all(requests: list[GenRequest], out_dir: Path) -> set[str]:
    """Genera le immagini mancanti stampando l'avanzamento; restituisce le chiavi di tutte.

    Se si interrompe, il comando ripetuto riparte dall'immagine a cui era arrivato.
    """
    cfg, models = _load()
    client = ComfyClient(cfg.comfyui.url)
    keys = set()
    for i, request in enumerate(requests, 1):
        result = generate(request, cfg, models, out_dir, client)
        keys.add(result.path.stem)
        typer.echo(f"{'già presente' if result.cached else 'generata':<13} [{i}/{len(requests)}] {result.path}")
    return keys


_PROGETTO = typer.Argument(help="Nome del progetto in projects/.")
_ID = typer.Argument(metavar="ID", help="Id della scheda in characters/ o props/.")


@character_app.command("candidates")
def character_candidates(nome: str = _PROGETTO, id_: str = _ID) -> None:
    """Genera dalla scheda i 12 candidati tra cui scegliere l'immagine canonica."""
    root = _project_dir(nome)
    try:
        project = _load_settings(root)
        sheet = load_sheet(root, id_)
        element = f"{sheet.element}/candidates"
        _generate_all(candidate_requests(nome, sheet, project.checkpoint), root / "build" / element)
    except (ValueError, ProjectError, ComfyError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    typer.echo(f"ora scegli    manga review {nome} --target {element}")


@character_app.command("dataset")
def character_dataset(nome: str = _PROGETTO, id_: str = _ID) -> None:
    """Fissa il canonico scelto e genera il dataset; ripetuto dopo la scelta, copia le immagini in selected/."""
    root = _project_dir(nome)
    try:
        project = _load_settings(root)
        sheet = load_sheet(root, id_)
        canonical = fix_canonical(root, sheet)
        element = f"{sheet.element}/dataset"
        requests = dataset_requests(nome, sheet, project.checkpoint, canonical, POSES)
        keys = _generate_all(requests, root / "build" / element)
        count = select_dataset(root, sheet, keys)
    except (ValueError, ProjectError, ComfyError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    if count:
        typer.echo(f"pronte        {count} immagini in {canonical.parent}")
    else:
        typer.echo(
            f"ora scegli    almeno {MIN_CHOSEN[sheet.kind]} immagini con manga review {nome} --target {element}, "
            "poi ripeti questo comando (le scelte fatte con un canonico o una scheda precedenti non contano)"
        )


@lora_app.command("caption")
def lora_caption(nome: str = _PROGETTO, id_: str = _ID) -> None:
    """Scrive le didascalie delle immagini di selected/, senza i tratti fissi; sostituisce quelle esistenti."""
    root = _project_dir(nome)
    cfg, models = _load()
    try:
        count = write_captions(root, load_sheet(root, id_), load_tagger(cfg, models))
    except (ValueError, ProjectError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    typer.echo(f"scritte       {count} didascalie, da correggere a mano se serve")
    typer.echo(f"ora addestra  manga lora train {nome} {id_}")


@lora_app.command("train")
def lora_train(
    nome: str = _PROGETTO,
    id_: str = _ID,
    config: Path | None = typer.Option(
        None, "--config", help="TOML con i parametri da cambiare rispetto ad assets/training/sdxl_character.toml."
    ),
) -> None:
    """Addestra una nuova versione della LoRA in models/loras/, senza toccare le precedenti."""
    root = _project_dir(nome)
    cfg, models = _load()
    try:
        name = _load_settings(root).checkpoint
        sheet = load_sheet(root, id_)
        checkpoint = next((m for m in models if m.folder == "checkpoints" and m.name == name), None)
        if checkpoint is None:
            raise ValueError(f"checkpoint {name} non presente in models.yaml")
        check_vram(cfg.comfyui.url, httpx.Client())
        path = train(root, sheet, cfg, checkpoint, config)
    # OSError: il file di --config non si legge.
    except (ValueError, OSError, ProjectError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    typer.echo(f"addestrata    {path}")
    typer.echo(f"ora prova     manga lora test {nome} {id_}")


@lora_app.command("test")
def lora_test(nome: str = _PROGETTO, id_: str = _ID) -> None:
    """Genera 4 immagini di prova con l'ultima versione della LoRA."""
    root = _project_dir(nome)
    cfg, _ = _load()
    try:
        project = _load_settings(root)
        sheet = load_sheet(root, id_)
        version = latest_version(cfg.models_dir, id_, nome)
        if not version:
            raise ValueError(f"nessuna LoRA di {id_} per {nome}: manga lora train {nome} {id_}")
        # Una cartella per versione, così si confrontano nella pagina.
        element = f"{sheet.element}/lora/v{version}"
        requests = evaluation_requests(nome, sheet, project.checkpoint, version, POSES)
        _generate_all(requests, root / "build" / element)
    except (ValueError, ProjectError, ComfyError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    typer.echo(f"ora guardale  manga review {nome} --target {element}")
    typer.echo(f"se va bene    manga lora approve {nome} {id_} {version}")


@lora_app.command("approve")
def lora_approve(
    nome: str = _PROGETTO, id_: str = _ID, versione: int = typer.Argument(help="Versione da usare nelle vignette.")
) -> None:
    """Scrive nella scheda la versione della LoRA che le vignette useranno."""
    root = _project_dir(nome)
    cfg, _ = _load()
    try:
        approve(root, load_sheet(root, id_), cfg.models_dir, versione)
    except (ValueError, ProjectError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    typer.echo(f"approvata     {id_} v{versione}")


@app.command()
def render(
    nome: str = _PROGETTO,
    pagina: str = typer.Argument(help="Nome della pagina in pages/, es. p001."),
    panel: int | None = typer.Option(None, "--panel", help="Solo la vignetta di questa cella, anche se già scelta."),
    variants: int | None = typer.Option(None, "--variants", min=1, help="Varianti per vignetta; default di project.yaml."),
) -> None:
    """Genera le varianti delle vignette di una pagina, saltando quelle già scelte."""
    root = _project_dir(nome)
    try:
        project = load_project(root, LAYOUTS)
        page = project.pages.get(pagina)
        if page is None:
            raise ValueError(f"pagina {pagina} inesistente in {root / 'pages'}")
        selections = load_selections(root)
        panels = panels_to_render(root, pagina, page, selections, panel)
        for p in panels:
            element = f"panels/{pagina}/{p.cell}"
            chosen = selections.get(element, Entry()).chosen
            requests = panel_requests(project, pagina, p, variants or project.project.variants, POSES, chosen)
            _generate_all(requests, root / "build" / element)
    except (ValueError, ProjectError, ComfyError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    if panels:
        typer.echo(f"ora scegli    manga review {nome} --target panels/{pagina}")
    else:
        typer.echo(f"già scelte    tutte le vignette di {pagina}: --panel ne rigenera una")


@pose_app.command("extract")
def pose_extract(
    immagine: Path = typer.Argument(help="Vignetta o foto con una sola persona."),
    nome: str = typer.Argument(help="Nome della nuova posa, da usare nelle pagine con pose: <nome>."),
    force: bool = typer.Option(False, "--force", help="Sostituisce una posa esistente."),
) -> None:
    """Ricava lo scheletro da un'immagine e lo aggiunge alla libreria di pose."""
    cfg, _ = _load()
    try:
        path = extract_pose(immagine, nome, POSES, ComfyClient(cfg.comfyui.url), force)
    except (ValueError, ComfyError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    typer.echo(f"salvata       {path} e {path.with_suffix('.png').name}")


@autoreview_app.command("prepare")
def autoreview_prepare(
    nome: str = _PROGETTO,
    pagina: str = typer.Argument(help="Pagina, es. p001, oppure un dataset, es. characters/aiko/dataset."),
) -> None:
    """Stampa in JSON le varianti da controllare e l'aspetto atteso dalle schede."""
    try:
        summaries = prepare(_project_dir(nome), pagina, LAYOUTS)
    except (ValueError, ProjectError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    typer.echo(json.dumps(summaries, indent=2, ensure_ascii=False))


@autoreview_app.command("write")
def autoreview_write(
    nome: str = _PROGETTO, elemento: str = typer.Argument(help="Id dato da prepare, es. panels/p001/1.")
) -> None:
    """Legge gli esiti in JSON dallo standard input, li controlla e li salva in review.json."""
    try:
        discarded, total = write_review(_project_dir(nome), elemento, typer.get_text_stream("stdin").read())
    except (ValueError, ProjectError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    typer.echo(f"salvata       {elemento}: scartate {discarded} di {total}")


_PAGINA = typer.Argument(help="Nome della pagina in pages/, es. p001.")


def _compose(project: MangaProject, pagina: str) -> None:
    """Compone la pagina senza testo e dice dov'è."""
    cfg, models = _load()
    client = ComfyClient(cfg.comfyui.url)
    path = compose_page(
        project, pagina, lambda source: upscale(source, project.root / "build/upscale", models, client)
    )
    typer.echo(f"composta      {path}")


def _letter(project: MangaProject, pagina: str, detector: Detector) -> None:
    """Aggiunge i balloon alla pagina composta, dice dov'è e stampa gli avvisi."""
    path, warnings = letter_page(project, pagina, detector, FONTS)
    for warning in warnings:
        typer.echo(f"AVVISO  {warning}", err=True)
    typer.echo(f"con testo     {path}")


@app.command()
def compose(nome: str = _PROGETTO, pagina: str = _PAGINA) -> None:
    """Compone la pagina senza testo dalle vignette scelte: ritaglio, retini e bordi, alla risoluzione di stampa."""
    try:
        _compose(load_project(_project_dir(nome), LAYOUTS), pagina)
    except (ValueError, ProjectError, ComfyError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)


@app.command()
def letter(nome: str = _PROGETTO, pagina: str = _PAGINA) -> None:
    """Aggiunge i balloon con i dialoghi alla pagina già composta."""
    try:
        _letter(load_project(_project_dir(nome), LAYOUTS), pagina, load_detector(*_load()))
    except (ValueError, ProjectError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)


@app.command()
def page(nome: str = _PROGETTO, pagina: str = _PAGINA) -> None:
    """Pagina finale dalle vignette scelte: compose e poi letter."""
    try:
        project = load_project(_project_dir(nome), LAYOUTS)
        # Prima di comporre: se manca il modello lo si scopre senza aspettare l'ingrandimento.
        detector = load_detector(*_load())
        _compose(project, pagina)
        _letter(project, pagina, detector)
    except (ValueError, ProjectError, ComfyError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)


@app.command()
def export(
    nome: str = _PROGETTO,
    pages: str | None = typer.Option(None, "--pages", help="Una pagina o un intervallo, es. 1-10; senza, tutte."),
    formats: str = typer.Option(",".join(FORMATS), "--format", help="Formati separati da virgole."),
    no_build: bool = typer.Option(False, "--no-build", help="Errore se una pagina è da rifare, invece di rifarla."),
) -> None:
    """Esporta il capitolo in PNG, PDF e CBZ, dopo aver rifatto le pagine mancanti o superate."""
    try:
        chosen = [f.strip() for f in formats.split(",")]
        if unknown := [f for f in chosen if f not in FORMATS]:
            raise ValueError(f"--format {unknown[0]}: formato sconosciuto (sono {', '.join(FORMATS)})")
        project = load_project(_project_dir(nome), LAYOUTS)
        names = select_pages(project, pages)
        stale = stale_pages(project, names, LAYOUTS)
        if stale and no_build:
            raise ValueError(f"pagine mancanti o superate: {', '.join(stale)} (manga page {nome} <pagina>)")
        if stale:
            detector = load_detector(*_load())
            for pagina in stale:
                _compose(project, pagina)
                _letter(project, pagina, detector)
        paths = export_chapter(project, names, chosen)
    except (ValueError, ProjectError, ComfyError) as e:
        typer.echo(f"ERRORE  {e}", err=True)
        raise typer.Exit(1)
    for path in paths:
        typer.echo(f"esportato     {path}")
