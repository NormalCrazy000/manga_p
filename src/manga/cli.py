"""CLI `manga`: punto d'ingresso dei comandi della pipeline."""

import re
from pathlib import Path

import httpx
import typer

from manga.comfy.client import ComfyClient, ComfyError
from manga.config import ConfigError, load_config, load_models
from manga.doctor import format_check, run_checks, smoke
from manga.generate import MAX_SEED, GenRequest, Lora, generate
from manga.models import download_models, write_extra_model_paths
from manga.project import ProjectError, load_project, new_project
from manga.schema import ID_PATTERN

app = typer.Typer(no_args_is_help=True, help="Pipeline locale per creare manga da YAML.")
models_app = typer.Typer(no_args_is_help=True, help="Gestione dei modelli in models_dir.")
app.add_typer(models_app, name="models")

# config.yaml, models.yaml, projects/ e assets/ stanno alla radice del repo: i comandi si lanciano da lì.
CONFIG = Path("config.yaml")
MODELS = Path("models.yaml")
PROJECTS = Path("projects")
LAYOUTS = Path("assets/layouts")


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
    """Verifica driver NVIDIA, CUDA, ComfyUI, nodi custom e modelli."""
    cfg, models = _load()
    client = httpx.Client()
    checks = run_checks(cfg, models, client)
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
