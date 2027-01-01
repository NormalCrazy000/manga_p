"""Test del client di ComfyUI: websocket locale vero, risposte HTTP simulate."""

import json
import threading

import httpx
import pytest
from websockets.sync.server import serve

from manga.comfy.client import ComfyClient, ComfyError

SUCCESS = {"status": {"status_str": "success", "messages": []}, "outputs": {"9": {"images": [{"filename": "a.png"}]}}}
DONE = json.dumps({"type": "executing", "data": {"node": None, "prompt_id": "p1"}})


@pytest.fixture
def comfy():
    """Avvia una ComfyUI finta; restituisce una funzione che crea il client con il comportamento voluto."""
    servers = []

    def start(messages=(DONE,), history=SUCCESS, prompt=None, hang=False, timeout=5.0):
        queued, release = threading.Event(), threading.Event()
        requests = []

        def ws_handler(ws):
            # I messaggi partono solo dopo l'accodamento, come nel server vero.
            requests.append(ws.request.path)
            queued.wait(5)
            for m in messages:
                ws.send(m)
            if hang:
                release.wait(5)

        def http_handler(request):
            requests.append(request)
            if request.url.path == "/prompt":
                queued.set()
                return prompt or httpx.Response(200, json={"prompt_id": "p1"})
            if request.url.path == "/upload/image":
                return httpx.Response(200, json={"name": "posa.png"})
            if request.url.path == "/history/p1":
                return httpx.Response(200, json={"p1": history})
            return httpx.Response(200, content=b"PNG " + request.url.params["filename"].encode())

        server = serve(ws_handler, "127.0.0.1", 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append((server, queued, release))
        url = f"http://127.0.0.1:{server.socket.getsockname()[1]}"
        http = httpx.Client(transport=httpx.MockTransport(http_handler))
        return ComfyClient(url, http=http, timeout=timeout), requests

    yield start
    for server, queued, release in servers:
        queued.set()
        release.set()
        server.shutdown()


def test_run_returns_images(comfy):
    """Il workflow va in coda con lo stesso client_id del websocket e le immagini vengono scaricate."""
    client, requests = comfy()
    assert client.run({"1": {}}) == [b"PNG a.png"]
    body = json.loads(next(r for r in requests if not isinstance(r, str) and r.url.path == "/prompt").content)
    assert body["prompt"] == {"1": {}}
    assert f"/ws?clientId={body['client_id']}" in requests


def test_run_uploads_images(comfy):
    """Le immagini guida si caricano prima di accodare il workflow, sostituendo quelle con lo stesso nome."""
    client, requests = comfy()
    client.run({}, {"posa.png": b"dati"})
    posts = [r for r in requests if not isinstance(r, str) and r.method == "POST"]
    assert [r.url.path for r in posts] == ["/upload/image", "/prompt"]
    body = posts[0].content
    assert b'name="image"; filename="posa.png"' in body and b"dati" in body
    assert b'name="overwrite"\r\n\r\ntrue' in body


def test_run_pose(comfy):
    """La posa si legge dal JSON che DWPreprocessor lascia nella cronologia."""
    pose = {"people": [], "canvas_width": 640, "canvas_height": 480}
    outputs = {"pose": {"openpose_json": [json.dumps([pose])]}, "image": {"images": [{"filename": "a.png"}]}}
    client, requests = comfy(history=SUCCESS | {"outputs": outputs})
    assert client.run_pose({"1": {}}, {"foto.png": b"dati"}) == pose
    assert any(not isinstance(r, str) and r.url.path == "/upload/image" for r in requests)


def test_run_ignores_other_messages(comfy):
    """Anteprime binarie, avanzamento e fine di altri lavori non terminano l'attesa."""
    other = json.dumps({"type": "executing", "data": {"node": None, "prompt_id": "altro"}})
    step = json.dumps({"type": "executing", "data": {"node": "3", "prompt_id": "p1"}})
    # Senza DONE l'attesa deve scadere: nessuno di questi messaggi vale come fine.
    client, _ = comfy([b"\x00\x01", other, step], hang=True, timeout=0.3)
    with pytest.raises(ComfyError, match="nessun risultato"):
        client.run({})
    client, _ = comfy([b"\x00\x01", other, step, DONE])
    assert client.run({}) == [b"PNG a.png"]


def test_comfyui_off():
    """ComfyUI spenta: errore che nomina l'URL e dice come avviarla."""
    with pytest.raises(ComfyError, match="http://127.0.0.1:1 non raggiungibile.*main.py --disable-dynamic-vram"):
        ComfyClient("http://127.0.0.1:1").run({})


def test_connection_lost(comfy):
    """Se ComfyUI si chiude durante la generazione l'errore lo dice."""
    client, _ = comfy(messages=[])
    with pytest.raises(ComfyError, match="connessione.*chiusa"):
        client.run({})


def test_rejected_workflow(comfy):
    """Il rifiuto riporta il motivo di ogni nodo, es. un checkpoint che ComfyUI non trova."""
    refusal = httpx.Response(
        400,
        json={
            "error": {"message": "Prompt outputs failed validation"},
            "node_errors": {"1": {"errors": [{"message": "Value not in list", "details": "ckpt_name: 'x'"}]}},
        },
    )
    client, _ = comfy(prompt=refusal)
    with pytest.raises(ComfyError, match="Prompt outputs failed validation.*Value not in list: ckpt_name: 'x'"):
        client.run({})


def test_http_error(comfy):
    """Una risposta di errore si riporta com'è: ComfyUI è accesa, non va detto di avviarla."""
    client, _ = comfy(prompt=httpx.Response(500, text="guasto interno"))
    with pytest.raises(ComfyError, match="500.*/prompt.*guasto interno") as e:
        client.run({})
    assert "avviala" not in str(e.value)


def test_websocket_refused():
    """Un altro servizio all'URL configurato rifiuta il websocket: si riporta la sua risposta."""
    with serve(lambda ws: None, "127.0.0.1", 0, process_request=lambda ws, _: ws.respond(404, "altro sito")) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.socket.getsockname()[1]}"
        with pytest.raises(ComfyError, match="404 a /ws: altro sito.*config.yaml") as e:
            ComfyClient(url).run({})
    assert "avviala" not in str(e.value)


def test_slow_handshake(monkeypatch):
    """Il websocket attende l'apertura quanto le richieste HTTP: ComfyUI può essere occupata da un caricamento."""
    seen = {}

    def fake_connect(url, **options):
        seen.update(options)
        raise OSError("basta così")

    monkeypatch.setattr("manga.comfy.client.connect", fake_connect)
    with pytest.raises(ComfyError):
        ComfyClient("http://x").run({})
    assert seen["open_timeout"] == 60


def test_execution_error(comfy):
    """Un errore di esecuzione riporta nodo e messaggio di ComfyUI."""
    history = {
        "status": {
            "status_str": "error",
            "messages": [
                ["execution_start", {}],
                ["execution_error", {"node_type": "KSampler", "exception_message": "out of memory"}],
            ],
        },
        "outputs": {},
    }
    client, _ = comfy(history=history)
    with pytest.raises(ComfyError, match="KSampler: out of memory"):
        client.run({})


def test_interrupted(comfy):
    """Un'interruzione dall'interfaccia di ComfyUI è un errore, non un risultato vuoto."""
    history = {"status": {"status_str": "error", "messages": [["execution_interrupted", {}]]}, "outputs": {}}
    client, _ = comfy(history=history)
    with pytest.raises(ComfyError, match="interrotta"):
        client.run({})


def test_no_images(comfy):
    """Un workflow senza immagini in uscita è un errore."""
    client, _ = comfy(history=SUCCESS | {"outputs": {}})
    with pytest.raises(ComfyError, match="non ha prodotto immagini"):
        client.run({})
