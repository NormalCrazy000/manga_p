"""Test degli endpoint del server della pagina di scelta."""

import socket
import struct
import threading

import httpx
import pytest

from conftest import write_variant
from manga.comfy.client import ComfyError
from manga.review.server import ReviewServer
from manga.review.variants import find_element
from manga.selections import choose, load_selections


@pytest.fixture
def requests():
    """Richieste arrivate al motore di generazione finto."""
    return []


@pytest.fixture
def server(root, requests):
    """Server avviato su una porta libera, con un motore finto che scrive la variante."""

    def fake_generate(request, out_dir):
        requests.append(request)
        write_variant(out_dir, f"new{len(requests)}", 100 + len(requests), seed=request.seed)

    s = ReviewServer(root, None, 4, fake_generate)
    threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


@pytest.fixture
def http(server):
    """Client HTTP verso il server."""
    with httpx.Client(base_url=server.url) as client:
        yield client


def test_listens_only_on_localhost(server):
    """Il server non è raggiungibile dalla rete."""
    assert server.server_address[0] == "127.0.0.1"


@pytest.mark.parametrize(("path", "kind"), [("/", "text/html"), ("/app.js", "text/javascript"), ("/style.css", "text/css")])
def test_static(http, path, kind):
    """La pagina e i suoi file, senza risorse esterne."""
    r = http.get(path)
    assert r.status_code == 200 and r.headers["content-type"].startswith(kind)
    assert "http://" not in r.text and "https://" not in r.text


def test_state(http, root):
    """Lo stato elenca elementi e varianti numerate, con scarti e scelte."""
    (root / "build/panels/p001/2/review.json").write_text('{"bbb.png": {"discarded": true, "reason": "sei dita"}}')
    state = http.get("/api/state").json()
    assert state["variants"] == 4 and state["project"] == root.name
    assert [e["id"] for e in state["elements"]] == ["panels/p001/2", "panels/p001/10", "characters/aiko/dataset"]
    first = state["elements"][0]
    assert (first["mode"], first["note"]) == ("pick-one", "")
    assert first["variants"][0] == {
        "n": 1, "file": "bbb.png", "seed": "10", "discarded": True, "reason": "sei dita", "chosen": False,
    }


def test_state_target(root):
    """Con un target la pagina mostra solo quegli elementi."""
    s = ReviewServer(root, "characters", 4, None)
    s.server_close()
    assert [e["id"] for e in s.state()["elements"]] == ["characters/aiko/dataset"]


def test_image(http):
    """Le immagini sono servite dal percorso dell'elemento."""
    r = http.get("/images/panels/p001/2/bbb.png")
    assert (r.content, r.headers["content-type"]) == (b"png-bbb", "image/png")


@pytest.mark.parametrize(
    "path",
    ["/images/panels/p001/2/no.png", "/images/panels/p001/2/bbb.json", "/images/%2e%2e/segreto.png", "/altro"],
)
def test_not_found(http, root, path):
    """Fuori da build/ o su file che non sono immagini la risposta è 404."""
    (root / "segreto.png").write_bytes(b"x")
    assert http.get(path).status_code == 404


def test_select_discarded_variant(http, root):
    """Anche una variante scartata si può scegliere; la risposta è l'elemento aggiornato."""
    (root / "build/panels/p001/2/review.json").write_text('{"bbb.png": {"discarded": true}}')
    r = http.post("/api/select", json={"element": "panels/p001/2", "file": "bbb.png", "chosen": True})
    assert r.status_code == 200 and [v["chosen"] for v in r.json()["variants"]] == [True, False]
    assert load_selections(root)["panels/p001/2"].chosen[0].key == "bbb"


def test_note(http, root):
    """La nota finisce nel registro."""
    r = http.post("/api/note", json={"element": "panels/p001/2", "note": "più luce"})
    assert r.json()["note"] == "più luce"
    assert load_selections(root)["panels/p001/2"].note == "più luce"


def test_regenerate(http, requests):
    """Ogni chiamata aggiunge una variante con la richiesta dell'ultima e un seed mai usato."""
    for expected in (3, 4):
        r = http.post("/api/regenerate", json={"element": "panels/p001/2"})
        assert r.status_code == 200 and len(r.json()["variants"]) == expected
    assert [q.prompt for q in requests] == ["x", "x"]
    assert len({10, 11, *(q.seed for q in requests)}) == 4


def test_regenerate_dataset_refused(http, requests):
    """Le immagini di un dataset hanno richieste diverse tra loro: non si rigenerano da qui."""
    r = http.post("/api/regenerate", json={"element": "characters/aiko/dataset"})
    assert r.status_code == 400 and not requests


def test_regenerate_comfy_error(server, http):
    """ComfyUI spenta: l'errore arriva alla pagina."""

    def fail(request, out_dir):
        raise ComfyError("ComfyUI spenta")

    server.generate = fail
    r = http.post("/api/regenerate", json={"element": "panels/p001/2"})
    assert r.status_code == 400 and r.json() == {"error": "ComfyUI spenta"}


@pytest.mark.parametrize(
    "body",
    [b"", b"{", b"[]", b'{"element": "panels/p001/2"}', b'{"element": "panels/p009/1", "file": "aaa.png", "chosen": true}',
     b'{"element": "panels/p001/2", "file": "no.png", "chosen": true}'],
)
def test_bad_request(http, body):
    """Corpi non validi, elementi e file inesistenti: 400 con il motivo."""
    r = http.post("/api/select", content=body, headers={"content-type": "application/json"})
    assert r.status_code == 400 and r.json()["error"]


def test_other_sites_refused(http, root):
    """Un sito aperto nello stesso browser non può leggere né scrivere: Host estraneo o POST non JSON."""
    assert http.get("/api/state", headers={"host": "evil.example"}).status_code == 403
    body = '{"element": "panels/p001/2", "file": "aaa.png", "chosen": true}'
    assert http.post("/api/select", content=body, headers={"content-type": "text/plain"}).status_code == 400
    headers = {"content-type": "application/json", "host": "evil.example"}
    assert http.post("/api/select", content=body, headers=headers).status_code == 403
    assert not (root / "selections.yaml").exists()


def test_select_keeps_choices_made_elsewhere(http, root):
    """Un clic cambia solo la sua immagine: le scelte fatte intanto con `manga select` restano."""
    element = find_element(root, "characters/aiko/dataset")
    http.get("/api/state")
    choose(root, element, ["d1.png", "d2.png"])
    r = http.post("/api/select", json={"element": element.id, "file": "d3.png", "chosen": True})
    assert [v["chosen"] for v in r.json()["variants"]] == [True, True, True]
    r = http.post("/api/select", json={"element": element.id, "file": "d1.png", "chosen": False})
    assert [v["chosen"] for v in r.json()["variants"]] == [False, True, True]


def test_client_disconnect(server, root):
    """Il browser che chiude la connessione a metà immagine non è un errore da stampare nel terminale."""
    # Più grande dei buffer di rete, così l'invio è ancora in corso alla chiusura.
    (root / "build/panels/p001/2/bbb.png").write_bytes(b"x" * 50_000_000)
    errors, finished = [], threading.Event()
    server.handle_error = lambda *args: errors.append(args)
    close = server.shutdown_request
    server.shutdown_request = lambda request: (close(request), finished.set())
    with socket.create_connection(server.server_address) as s:
        host = f"127.0.0.1:{server.server_port}"
        s.sendall(f"GET /images/panels/p001/2/bbb.png HTTP/1.1\r\nHost: {host}\r\n\r\n".encode())
        s.recv(1000)
        # Attesa zero alla chiusura: la connessione viene interrotta, non terminata con ordine.
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    assert finished.wait(5) and not errors
