"""Client dell'API di ComfyUI: accoda un workflow, attende via websocket e scarica le immagini, o la posa trovata."""

import json
import time
import uuid
from collections.abc import Callable

import httpx
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException
from websockets.sync.client import ClientConnection, connect


# Secondi di attesa per una singola risposta: mentre carica un modello ComfyUI può tardare.
_RESPONSE_TIMEOUT = 60.0

# Con le LoRA regionali evitiamo il cambio di modalità di caricamento durante il campionamento.
COMFY_START = ".venv/bin/python main.py --disable-dynamic-vram"


class ComfyError(Exception):
    """ComfyUI non raggiungibile, workflow rifiutato o generazione fallita."""


class ComfyClient:
    """Esegue workflow in formato API sulla ComfyUI all'URL indicato."""

    def __init__(self, url: str, http: httpx.Client | None = None, timeout: float = 600.0):
        """timeout: secondi massimi per un workflow, compresa l'attesa in coda e il caricamento dei modelli."""
        self.url = url.rstrip("/")
        self.http = http or httpx.Client(timeout=_RESPONSE_TIMEOUT)
        self.timeout = timeout

    def run(self, workflow: dict, uploads: dict[str, bytes] | None = None) -> list[bytes]:
        """Esegue il workflow e restituisce le immagini prodotte, come file PNG.

        uploads: nome → file delle immagini che i nodi LoadImage del workflow leggono.
        """
        return self._execute(workflow, uploads, self._images)

    def run_pose(self, workflow: dict, uploads: dict[str, bytes]) -> dict:
        """Esegue un workflow con DWPreprocessor su un'immagine; restituisce la posa in formato OpenPose."""
        return self._execute(workflow, uploads, self._pose)

    def _execute[T](
        self, workflow: dict, uploads: dict[str, bytes] | None, read: Callable[[dict], T]
    ) -> T:
        """Esegue il workflow e ne legge il risultato con read, che riceve le uscite dei nodi."""
        client_id = uuid.uuid4().hex
        ws_url = f"{self.url.replace('http', 'ws', 1)}/ws?clientId={client_id}"
        try:
            for name, data in (uploads or {}).items():
                self._upload(name, data)
            # Il websocket si apre prima di accodare, così nessun messaggio va perso.
            # Niente ping: mentre carica un modello ComfyUI può non rispondere per molti
            # secondi, e la connessione verrebbe chiusa a metà di una generazione valida.
            # Niente limite ai messaggi: arrivano anche le anteprime delle immagini.
            with connect(
                ws_url, open_timeout=_RESPONSE_TIMEOUT, ping_interval=None, max_size=None
            ) as ws:
                prompt_id = self._queue(workflow, client_id)
                self._wait(ws, prompt_id)
            return read(self._outputs(prompt_id))
        except ConnectionClosed as e:
            raise ComfyError(
                "connessione con ComfyUI chiusa durante la generazione: controlla il suo terminale"
            ) from e
        except httpx.HTTPStatusError as e:
            # ComfyUI è accesa e ha risposto: il motivo è nella risposta.
            r = e.response
            raise ComfyError(f"ComfyUI ha risposto {r.status_code} a {r.request.url.path}: {r.text}") from e
        except InvalidStatus as e:
            # Qualcosa risponde a quell'URL ma rifiuta il websocket: probabilmente non è ComfyUI.
            text = (e.response.body or b"").decode(errors="replace")
            raise ComfyError(
                f"{self.url} ha risposto {e.response.status_code} a /ws: {text} "
                "(controlla comfyui.url in config.yaml)"
            ) from e
        except (OSError, WebSocketException, httpx.HTTPError) as e:
            raise ComfyError(
                f"ComfyUI a {self.url} non raggiungibile ({e}): "
                f"avviala con `{COMFY_START}` nella sua cartella"
            ) from e

    def _upload(self, name: str, data: bytes) -> None:
        """Mette un'immagine nella cartella input/ di ComfyUI, al posto di una con lo stesso nome."""
        r = self.http.post(
            f"{self.url}/upload/image", files={"image": (name, data, "image/png")}, data={"overwrite": "true"}
        )
        r.raise_for_status()

    def _queue(self, workflow: dict, client_id: str) -> str:
        """Accoda il workflow e restituisce il suo prompt_id."""
        r = self.http.post(f"{self.url}/prompt", json={"prompt": workflow, "client_id": client_id})
        if r.status_code == 400:
            # ComfyUI spiega il rifiuto nodo per nodo, es. un modello che non trova.
            body = r.json()
            details = [
                f"{err['message']}: {err['details']}"
                for node in body["node_errors"].values()
                for err in node["errors"]
            ]
            raise ComfyError("; ".join([f"workflow rifiutato: {body['error']['message']}", *details]))
        r.raise_for_status()
        return r.json()["prompt_id"]

    def _wait(self, ws: ClientConnection, prompt_id: str) -> None:
        """Attende la fine del workflow: il messaggio `executing` senza nodo, inviato anche in caso di errore."""
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                message = ws.recv(timeout=max(0, deadline - time.monotonic()))
            except TimeoutError as e:
                raise ComfyError(f"nessun risultato da ComfyUI dopo {self.timeout:.0f} s") from e
            if isinstance(message, bytes):
                continue  # anteprima di un'immagine
            event = json.loads(message)
            if event["type"] == "executing" and event["data"]["node"] is None:
                if event["data"].get("prompt_id") == prompt_id:
                    return

    def _outputs(self, prompt_id: str) -> dict:
        """Uscite dei nodi del workflow concluso; solleva l'errore che lo ha fermato."""
        r = self.http.get(f"{self.url}/history/{prompt_id}")
        r.raise_for_status()
        history = r.json()[prompt_id]
        if history["status"]["status_str"] == "error":
            for event, data in history["status"]["messages"]:
                if event == "execution_error":
                    message = data["exception_message"].strip()
                    raise ComfyError(f"errore di ComfyUI in {data['node_type']}: {message}")
            raise ComfyError("generazione interrotta da ComfyUI")
        return history["outputs"]

    def _images(self, outputs: dict) -> list[bytes]:
        """Scarica le immagini prodotte."""
        images = []
        for output in outputs.values():
            for image in output.get("images", []):
                r = self.http.get(f"{self.url}/view", params=image)
                r.raise_for_status()
                images.append(r.content)
        if not images:
            raise ComfyError("ComfyUI non ha prodotto immagini")
        return images

    def _pose(self, outputs: dict) -> dict:
        """Posa trovata da DWPreprocessor: un JSON con una voce per immagine, e qui l'immagine è una."""
        text = next(o["openpose_json"][0] for o in outputs.values() if "openpose_json" in o)
        return json.loads(text)[0]
