"""Server locale della pagina di scelta delle varianti, con la sola libreria standard."""

import itertools
import json
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel

from manga.comfy.client import ComfyError
from manga.generate import GenRequest, derive_seed
from manga.project import ProjectError
from manga.review.variants import Element, find_element, list_elements
from manga.selections import Entry, annotate, load_selections, set_chosen

STATIC = Path(__file__).parent / "static"
# Percorso → (file, tipo); l'elenco chiuso evita di servire altro.
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


class _ElementBody(BaseModel):
    """Corpo delle richieste su un elemento."""

    element: str


class _SelectBody(_ElementBody):
    """Corpo di /api/select: una sola variante, così una pagina non aggiornata non tocca le altre scelte."""

    file: str
    chosen: bool


class _NoteBody(_ElementBody):
    """Corpo di /api/note."""

    note: str


class ReviewServer(ThreadingHTTPServer):
    """Serve la pagina di un progetto su 127.0.0.1, a una porta libera scelta dal sistema."""

    def __init__(
        self, root: Path, target: str | None, variants: int, generate: Callable[[GenRequest, Path], object]
    ):
        """variants: quante ne aggiunge "rigenera"; generate: scrive l'immagine della richiesta nella cartella."""
        super().__init__(("127.0.0.1", 0), _Handler)
        self.root = root
        self.target = target
        self.variants = variants
        self.generate = generate
        # Le richieste arrivano su thread diversi: una scrittura del registro alla volta, e una
        # generazione alla volta. Due lock, così si può scegliere mentre ComfyUI lavora.
        self.registry_lock = Lock()
        self.generate_lock = Lock()

    @property
    def url(self) -> str:
        """Indirizzo della pagina."""
        return f"http://127.0.0.1:{self.server_port}"

    def state(self) -> dict:
        """Tutto ciò che la pagina mostra, riletto dai file a ogni richiesta."""
        selections = load_selections(self.root)
        return {
            "project": self.root.name,
            "variants": self.variants,
            "elements": [_element_json(e, selections) for e in list_elements(self.root, self.target)],
        }

    def select(self, body: _SelectBody) -> None:
        """Sceglie una variante o le toglie la scelta."""
        with self.registry_lock:
            set_chosen(self.root, find_element(self.root, body.element), body.file, body.chosen)

    def note(self, body: _NoteBody) -> None:
        """Registra la nota."""
        with self.registry_lock:
            annotate(self.root, find_element(self.root, body.element), body.note.strip())

    def regenerate(self, body: _ElementBody) -> None:
        """Genera una variante in più: stessa richiesta dell'ultima, seed nuovo.

        Una sola per chiamata: la pagina ripete la chiamata e mostra ogni immagine appena è pronta.
        """
        with self.generate_lock:
            element = find_element(self.root, body.element)
            if element.mode != "pick-one":
                raise ValueError(f"{element.id}: le immagini di un dataset o di una prova non si rigenerano da qui")
            used = {v.seed for v in element.variants}
            # Seed derivati anche qui: a parità di varianti esistenti si ottengono le stesse nuove.
            # L'id dell'elemento contiene già la cella: lo 0 riempie solo l'argomento panel.
            seeds = (derive_seed(self.root.name, element.id, 0, i) for i in itertools.count())
            seed = next(s for s in seeds if s not in used)
            request = GenRequest.model_validate(element.variants[-1].request | {"seed": seed})
            self.generate(request, element.folder)


# Azioni della pagina: percorso → (forma del corpo, metodo del server).
_ACTIONS = {
    "/api/select": (_SelectBody, ReviewServer.select),
    "/api/note": (_NoteBody, ReviewServer.note),
    "/api/regenerate": (_ElementBody, ReviewServer.regenerate),
}


def _element_json(element: Element, selections: dict[str, Entry]) -> dict:
    """Elemento nella forma usata dalla pagina."""
    entry = selections.get(element.id, Entry())
    chosen = {c.key for c in entry.chosen}
    return {
        "id": element.id,
        "mode": element.mode,
        "note": entry.note,
        "variants": [
            {
                "n": n,
                "file": v.file,
                # Testo: un seed oltre 2^53 perderebbe cifre in JavaScript.
                "seed": str(v.seed),
                "discarded": v.discarded,
                "reason": v.reason,
                "chosen": v.key in chosen,
            }
            for n, v in enumerate(element.variants, 1)
        ],
    }


class _Handler(BaseHTTPRequestHandler):
    """Instrada le richieste della pagina."""

    server: ReviewServer

    def log_message(self, *args) -> None:
        """Niente log delle richieste: nel terminale resta visibile l'indirizzo della pagina."""

    def handle(self) -> None:
        """Gestisce la connessione; se il browser la chiude a metà non c'è nulla da segnalare."""
        try:
            super().handle()
        except ConnectionError:
            pass

    def do_GET(self) -> None:
        """Pagina, stato e immagini."""
        self._handle(self._get)

    def do_POST(self) -> None:
        """Azioni sugli elementi."""
        self._handle(self._post)

    def _handle(self, action: Callable[[str], None]) -> None:
        """Esegue action col percorso richiesto; gli errori previsti arrivano alla pagina come JSON."""
        # Un sito esterno può far puntare il proprio nome a 127.0.0.1 (DNS rebinding): si
        # risponde solo a chi usa l'indirizzo locale.
        port = self.server.server_port
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return self._json({"error": "host non ammesso"}, 403)
        try:
            action(urlsplit(self.path).path)
        except (ValueError, ProjectError, ComfyError) as e:
            self._json({"error": str(e)}, 400)

    def _get(self, path: str) -> None:
        """Risponde a una GET."""
        if path == "/api/state":
            return self._json(self.server.state())
        if path in STATIC_FILES:
            file, content_type = STATIC_FILES[path]
            return self._send((STATIC / file).read_bytes(), content_type)
        if path.startswith("/images/"):
            build = (self.server.root / "build").resolve()
            image = (build / unquote(path.removeprefix("/images/"))).resolve()
            # Un percorso con ".." o assoluto non deve uscire da build/.
            if image.is_relative_to(build) and image.suffix == ".png" and image.is_file():
                return self._send(image.read_bytes(), "image/png")
        self._json({"error": "non trovato"}, 404)

    def _post(self, path: str) -> None:
        """Esegue un'azione e risponde con l'elemento aggiornato."""
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        # Un altro sito può inviare JSON solo dopo un permesso (CORS) che qui non viene mai dato.
        if self.headers.get_content_type() != "application/json":
            raise ValueError("il corpo deve essere application/json")
        if path not in _ACTIONS:
            return self._json({"error": "non trovato"}, 404)
        model, action = _ACTIONS[path]
        data = model.model_validate_json(body)
        action(self.server, data)
        root = self.server.root
        self._json(_element_json(find_element(root, data.element), load_selections(root)))

    def _json(self, data: dict, status: int = 200) -> None:
        """Risponde con un JSON."""
        self._send(json.dumps(data).encode(), "application/json", status)

    def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
        """Risponde con un corpo qualsiasi."""
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        # I file cambiano mentre la pagina è aperta.
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
