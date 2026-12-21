"""CLI `manga`: punto d'ingresso dei comandi della pipeline."""

from pathlib import Path

import httpx
import typer

from manga.config import ConfigError, load_config, load_models
from manga.doctor import format_check, run_checks, smoke
from manga.models import download_models, write_extra_model_paths

app = typer.Typer(no_args_is_help=True, help="Pipeline locale per creare manga da YAML.")
models_app = typer.Typer(no_args_is_help=True, help="Gestione dei modelli in models_dir.")
app.add_typer(models_app, name="models")

# config.yaml e models.yaml stanno alla radice del repo: i comandi si lanciano da lì.
CONFIG = Path("config.yaml")
MODELS = Path("models.yaml")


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
