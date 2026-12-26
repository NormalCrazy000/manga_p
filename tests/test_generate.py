"""Test del motore di generazione: normalizzazione, chiave di cache, seed, template e metadati."""

import hashlib
import json

import pytest
from pydantic import ValidationError

from manga.config import ModelEntry
from manga.generate import (
    ControlNet,
    GenRequest,
    IPAdapter,
    Lora,
    Region,
    build_workflow,
    cache_key,
    derive_seed,
    generate,
    normalize,
)

CKPT_SHA = "a" * 64
MODELS = [ModelEntry(name="base", url="http://x", sha256=CKPT_SHA, folder="checkpoints", file="base.safetensors")]


def req(**changes) -> GenRequest:
    """Richiesta minima valida con le modifiche indicate."""
    return GenRequest(**({"prompt": "1girl", "checkpoint": "base", "seed": 7} | changes))


class FakeClient:
    """Al posto di ComfyClient: registra i workflow ricevuti e restituisce un'immagine fissa."""

    def __init__(self):
        self.workflows = []
        self.uploads = []

    def run(self, workflow, uploads):
        """Registra il workflow e le immagini da caricare; restituisce una sola immagine."""
        self.workflows.append(workflow)
        self.uploads.append(uploads)
        return [b"png"]


@pytest.fixture
def lora_files(cfg):
    """Due LoRA in models_dir/loras."""
    folder = cfg.models_dir / "loras"
    folder.mkdir(parents=True)
    for name in ("aiko_v1", "ren_v1"):
        (folder / f"{name}.safetensors").write_bytes(name.encode())
    return folder


# --- richiesta e normalizzazione ---------------------------------------------------


@pytest.mark.parametrize("change", [{"seed": -1}, {"seed": 2**64}, {"width": 1001}, {"steps": 0}, {"stepz": 1}])
def test_request_invalid(change):
    """Valori che ComfyUI rifiuterebbe e campi sconosciuti sono errori."""
    with pytest.raises(ValidationError):
        req(**change)


def test_normalize_adds_bw_tags():
    """Lo stile bw aggiunge i suoi tag in testa, senza ripetere quelli già presenti."""
    n = normalize(req(prompt=" 1girl,  long   hair,, manga ", negative="glasses"))
    assert n.prompt == "monochrome, greyscale, screentone, lineart, 1girl, long hair, manga"
    assert n.negative == "color, glasses"


def test_normalize_without_style():
    """Senza stile (dataset a colori) i prompt restano quelli della richiesta."""
    n = normalize(req(style=None))
    assert (n.prompt, n.negative) == ("1girl", "")


def test_normalize_is_idempotent():
    """Normalizzare due volte non cambia nulla."""
    n = normalize(req())
    assert normalize(n) == n


# --- chiave di cache ---------------------------------------------------------------


def key(r: GenRequest, hashes: dict[str, str] | None = None) -> str:
    """Chiave di cache della richiesta normalizzata."""
    return cache_key(normalize(r), hashes or {"checkpoints/base": CKPT_SHA})


def test_cache_key_ignores_equivalent_spelling():
    """Spazi nei prompt e ordine delle LoRA non cambiano la chiave."""
    a, b = Lora(name="a", weight=1), Lora(name="b", weight=0.5)
    assert key(req(prompt="1girl, smile", loras=[a, b])) == key(req(prompt=" 1girl ,smile", loras=[b, a]))


@pytest.mark.parametrize(
    "change",
    [
        {"prompt": "1boy"},
        {"negative": "glasses"},
        {"seed": 8},
        {"steps": 10},
        {"cfg": 6},
        {"sampler": "euler"},
        {"scheduler": "karras"},
        {"width": 832},
        {"height": 832},
        {"checkpoint": "altro"},
        {"style": None},
        {"loras": [Lora(name="a")]},
        {"face_detail": True},
        {"regions": [Region(x=0, width=512, prompt="1girl")]},
    ],
)
def test_cache_key_depends_on_every_field(change):
    """Ogni campo che cambia l'immagine cambia la chiave."""
    assert key(req(**change)) != key(req())


def test_cache_key_depends_on_lora_weight():
    """La stessa LoRA con un altro peso dà un'altra chiave."""
    assert key(req(loras=[Lora(name="a", weight=0.5)])) != key(req(loras=[Lora(name="a", weight=0.8)]))


def test_cache_key_depends_on_model_hashes():
    """Un modello diverso con lo stesso nome dà un'altra chiave."""
    assert key(req(), {"checkpoints/base": "b" * 64}) != key(req())


# --- seed derivato -----------------------------------------------------------------


def test_derive_seed():
    """Il seed è stabile nel tempo e diverso per ogni progetto, pagina, vignetta e variante."""
    digest = hashlib.sha256(b'["esempio", "p001", 1, 0]').digest()
    assert derive_seed("esempio", "p001", 1, 0) == int.from_bytes(digest[:4])
    args = [("a", "p001", 1, 0), ("b", "p001", 1, 0), ("a", "p002", 1, 0), ("a", "p001", 2, 0), ("a", "p001", 1, 1)]
    assert len({derive_seed(*a) for a in args}) == len(args)


# --- riempimento dei template ------------------------------------------------------


def nodes(workflow: dict, class_type: str) -> list[dict]:
    """Ingressi dei nodi del tipo indicato."""
    return [n["inputs"] for n in workflow.values() if n["class_type"] == class_type]


def test_workflow_txt2img():
    """Ogni segnaposto è sostituito dal valore della richiesta, con il suo tipo."""
    name, wf = build_workflow(req(prompt='dice "ciao" {{seed}}', negative="no", width=832, height=1216), "base.st")
    assert name == "txt2img"
    assert nodes(wf, "CheckpointLoaderSimple") == [{"ckpt_name": "base.st"}]
    assert nodes(wf, "EmptyLatentImage") == [{"width": 832, "height": 1216, "batch_size": 1}]
    sampler = nodes(wf, "KSampler")[0]
    assert (sampler["seed"], sampler["steps"], sampler["cfg"]) == (7, 28, 5.0)
    # Il testo dell'utente passa intatto, anche se somiglia a un segnaposto.
    assert wf[sampler["positive"][0]]["inputs"]["text"] == 'dice "ciao" {{seed}}'
    assert wf[sampler["negative"][0]]["inputs"]["text"] == "no"
    assert not nodes(wf, "LoraLoader")


def test_workflow_chains_loras():
    """Più LoRA vengono concatenate: checkpoint → a → b → campionatore e prompt."""
    name, wf = build_workflow(req(loras=[Lora(name="a", weight=0.8), Lora(name="b", weight=0.5)]), "base.st")
    assert name == "txt2img_lora"
    sampler = nodes(wf, "KSampler")[0]
    last = wf[sampler["model"][0]]["inputs"]
    assert (last["lora_name"], last["strength_model"], last["strength_clip"]) == ("b.safetensors", 0.5, 0.5)
    first = wf[last["model"][0]]["inputs"]
    assert (first["lora_name"], first["strength_model"]) == ("a.safetensors", 0.8)
    assert last["clip"] == [last["model"][0], 1]
    assert wf[first["model"][0]]["class_type"] == "CheckpointLoaderSimple"
    assert first["clip"] == [first["model"][0], 1]
    for prompt in nodes(wf, "CLIPTextEncode"):
        assert prompt["clip"] == [sampler["model"][0], 1]


@pytest.fixture
def guides(tmp_path):
    """Immagine di riferimento e scheletro su disco, come controlli della richiesta."""
    (tmp_path / "canonico.png").write_bytes(b"canonico")
    (tmp_path / "posa.png").write_bytes(b"posa")
    return {
        "ipadapter": IPAdapter(image=tmp_path / "canonico.png", weight=0.6),
        "controlnet": ControlNet(type="openpose", image=tmp_path / "posa.png", strength=0.8),
    }


GUIDE_MODELS = MODELS + [
    ModelEntry(name=f"{folder}-1", url="http://x", sha256=c * 64, folder=folder, file=f"{folder}.st")
    for folder, c in (("ipadapter", "b"), ("clip_vision", "c"), ("controlnet", "d"), ("detect", "e"))
]


def test_generate_ipadapter_pose(cfg, tmp_path, guides):
    """Canonico e scheletro si caricano su ComfyUI e guidano rispettivamente modello e prompt."""
    client = FakeClient()
    result = generate(req(**guides), cfg, GUIDE_MODELS, tmp_path / "out", client)
    wf, uploads = client.workflows[0], client.uploads[0]
    sampler = nodes(wf, "KSampler")[0]
    adapter = wf[sampler["model"][0]]["inputs"]
    assert adapter["weight"] == 0.6 and uploads[wf[adapter["image"][0]]["inputs"]["image"]] == b"canonico"
    assert wf[adapter["ipadapter"][0]]["inputs"] == {"ipadapter_file": "ipadapter.st"}
    assert wf[adapter["clip_vision"][0]]["inputs"] == {"clip_name": "clip_vision.st"}
    control = wf[sampler["positive"][0]]["inputs"]
    assert sampler["negative"] == [sampler["positive"][0], 1]
    assert control["strength"] == 0.8 and uploads[wf[control["image"][0]]["inputs"]["image"]] == b"posa"
    union = wf[control["control_net"][0]]["inputs"]
    assert union["type"] == "openpose"
    assert wf[union["control_net"][0]]["inputs"] == {"control_net_name": "controlnet.st"}
    meta = json.loads(result.path.with_suffix(".json").read_text())
    assert meta["workflow"]["name"] == "ipadapter_pose"
    assert {"ipadapter/ipadapter-1", "clip_vision/clip_vision-1", "controlnet/controlnet-1"} < set(meta["models"])


def test_generate_lora_pose(cfg, lora_files, tmp_path, guides):
    """LoRA e scheletro senza canonico: più LoRA in catena e ControlNet sui prompt."""
    client = FakeClient()
    loras = [Lora(name="aiko_v1", weight=0.8), Lora(name="ren_v1", weight=0.5)]
    result = generate(req(loras=loras, controlnet=guides["controlnet"]), cfg, GUIDE_MODELS, tmp_path / "out", client)
    wf = client.workflows[0]
    sampler = nodes(wf, "KSampler")[0]
    last = wf[sampler["model"][0]]["inputs"]
    assert (last["lora_name"], wf[last["model"][0]]["inputs"]["lora_name"]) == ("ren_v1.safetensors", "aiko_v1.safetensors")
    control = wf[sampler["positive"][0]]["inputs"]
    assert client.uploads[0][wf[control["image"][0]]["inputs"]["image"]] == b"posa"
    assert wf[control["positive"][0]]["inputs"]["clip"] == [sampler["model"][0], 1]
    assert not nodes(wf, "IPAdapterAdvanced")
    assert json.loads(result.path.with_suffix(".json").read_text())["workflow"]["name"] == "lora_pose"


def test_generate_ipadapter_only(cfg, tmp_path, guides):
    """Senza scheletro (oggetti) il ControlNet non serve, nemmeno in models.yaml."""
    client = FakeClient()
    generate(req(ipadapter=guides["ipadapter"]), cfg, GUIDE_MODELS[:3], tmp_path / "out", client)
    assert [list(u.values()) for u in client.uploads] == [[b"canonico"]]
    assert nodes(client.workflows[0], "IPAdapterAdvanced")
    assert not nodes(client.workflows[0], "ControlNetApplyAdvanced")


@pytest.mark.parametrize("name", ["canonico.png", "posa.png"])
def test_generate_guide_content_changes_key(cfg, tmp_path, guides, name):
    """Un canonico o uno scheletro nuovi con lo stesso percorso non riusano la vecchia immagine."""
    client = FakeClient()
    generate(req(**guides), cfg, GUIDE_MODELS, tmp_path / "out", client)
    assert generate(req(**guides), cfg, GUIDE_MODELS, tmp_path / "out", client).cached
    (tmp_path / name).write_bytes(b"nuovo")
    assert not generate(req(**guides), cfg, GUIDE_MODELS, tmp_path / "out", client).cached


def assert_linked(wf: dict) -> None:
    """Ogni collegamento porta a un nodo presente e ogni nodo serve all'immagine finale."""
    reached, queue = set(), ["image"]
    while queue:
        name = queue.pop()
        if name not in reached:
            reached.add(name)
            queue += [v[0] for v in wf[name]["inputs"].values() if isinstance(v, list)]
    assert reached == set(wf)


def test_generate_panel_single(cfg, lora_files, tmp_path, guides):
    """Vignetta con tutto: LoRA → riferimento del luogo → campionatore, scheletro sui prompt, volti rifiniti."""
    client = FakeClient()
    request = req(**guides, loras=[Lora(name="aiko_v1")], face_detail=True)
    result = generate(request, cfg, GUIDE_MODELS, tmp_path / "out", client)
    wf = client.workflows[0]
    assert_linked(wf)
    sampler = nodes(wf, "KSampler")[0]
    adapter = wf[sampler["model"][0]]["inputs"]
    assert adapter["weight"] == 0.6 and wf[adapter["model"][0]]["class_type"] == "LoraLoader"
    assert wf[sampler["positive"][0]]["class_type"] == "ControlNetApplyAdvanced"
    faces = nodes(wf, "FaceDetailer")[0]
    assert wf["image"]["inputs"]["images"] == ["face_detail", 0]
    assert [faces[k] for k in ("positive", "seed")] == [sampler[k] for k in ("positive", "seed")]
    # Il riferimento del luogo non deve arrivare ai volti.
    assert faces["model"] == adapter["model"]
    # Il rilevatore è in ONNX: il nodo dei .pt potrebbe eseguire il codice che contengono.
    detector = wf[faces["bbox_detector"][0]]
    assert (detector["class_type"], detector["inputs"]) == ("ONNXDetectorProvider", {"model_name": "detect.st"})
    meta = json.loads(result.path.with_suffix(".json").read_text())
    assert meta["workflow"]["name"] == "panel_single" and "detect/detect-1" in meta["models"]


@pytest.mark.parametrize(
    "fields, absent",
    [
        ({"controlnet"}, {"IPAdapterAdvanced", "FaceDetailer", "LoraLoader"}),
        ({"face_detail"}, {"IPAdapterAdvanced", "ControlNetApplyAdvanced", "LoraLoader"}),
        ({"ipadapter", "loras"}, {"ControlNetApplyAdvanced", "FaceDetailer"}),
    ],
)
def test_generate_panel_single_partial(cfg, lora_files, tmp_path, guides, fields, absent):
    """Le parti che la vignetta non usa spariscono dal workflow, senza lasciare collegamenti rotti."""
    client = FakeClient()
    everything = guides | {"face_detail": True, "loras": [Lora(name="aiko_v1")]}
    generate(req(**{k: everything[k] for k in fields}), cfg, GUIDE_MODELS, tmp_path / "out", client)
    assert_linked(client.workflows[0])
    assert not absent & {n["class_type"] for n in client.workflows[0].values()}


def test_generate_panel_multi(cfg, lora_files, tmp_path):
    """Ogni regione ha maschera, prompt e LoRA suoi; quella dell'oggetto vale per tutta l'immagine."""
    client = FakeClient()
    regions = [
        Region(x=0, width=400, prompt="aiko, 1girl", negative="glasses", lora=Lora(name="aiko_v1", weight=0.8)),
        Region(x=400, width=624, prompt="1boy"),
    ]
    request = req(prompt="1girl, 1boy", regions=regions, loras=[Lora(name="ren_v1")])
    result = generate(request, cfg, GUIDE_MODELS, tmp_path / "out", client)
    wf = client.workflows[0]
    assert_linked(wf)
    # Dall'ultima regione si risale alla prima e al prompt comune.
    second = wf[nodes(wf, "KSampler")[0]["positive"][0]]["inputs"]
    first = wf[second["positive"][0]]["inputs"]
    assert second["negative"] == [second["positive"][0], 1]
    common = wf[first["positive"][0]]
    assert common["class_type"] == "ConditioningSetAreaStrength" and common["inputs"]["strength"] < 1

    def text(link):
        """Testo del prompt a cui porta il collegamento."""
        return wf[link[0]]["inputs"]["text"]

    # Anche i prompt delle regioni sono in bianco e nero.
    assert text(first["positive_NEW"]) == "monochrome, greyscale, manga, screentone, lineart, aiko, 1girl"
    assert text(first["negative_NEW"]) == "color, glasses"
    assert text(second["positive_NEW"]).endswith("1boy")
    hooked = wf[wf[first["positive_NEW"][0]]["inputs"]["clip"][0]]["inputs"]
    assert wf[hooked["hooks"][0]]["inputs"] == {
        "lora_name": "aiko_v1.safetensors", "strength_model": 0.8, "strength_clip": 0.8,
    }  # fmt: skip
    # Senza LoRA la seconda regione usa il testo comune a tutta l'immagine.
    assert wf[wf[second["positive_NEW"][0]]["inputs"]["clip"][0]]["class_type"] == "LoraLoader"
    masks = [wf[r["mask"][0]]["inputs"] for r in (first, second)]
    assert [(m["x"], wf[m["source"][0]]["inputs"]["width"]) for m in masks] == [(0, 400), (400, 624)]
    meta = json.loads(result.path.with_suffix(".json").read_text())
    assert meta["workflow"]["name"] == "panel_multi"
    assert {"loras/aiko_v1", "loras/ren_v1"} < set(meta["models"])


def test_generate_panel_multi_bare(cfg, tmp_path):
    """Regioni senza alcuna LoRA né guida: bastano checkpoint e prompt."""
    client = FakeClient()
    regions = [Region(x=0, width=512, prompt="1girl"), Region(x=512, width=512, prompt="1boy")]
    generate(req(regions=regions), cfg, MODELS, tmp_path / "out", client)
    assert_linked(client.workflows[0])
    assert not nodes(client.workflows[0], "CreateHookLora") and not nodes(client.workflows[0], "LoraLoader")


def test_generate_guide_errors(cfg, tmp_path, guides):
    """Modello o immagine guida mancanti, e controlli senza workflow: errore prima di ComfyUI."""
    client = FakeClient()
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="ipadapter.*models.yaml"):
        generate(req(**guides), cfg, MODELS, out, client)
    depth = guides["controlnet"].model_copy(update={"type": "depth"})
    with pytest.raises(ValueError, match="controlnet"):
        generate(req(**guides | {"controlnet": depth}), cfg, GUIDE_MODELS, out, client)
    (tmp_path / "posa.png").unlink()
    with pytest.raises(ValueError, match="posa.png mancante"):
        generate(req(**guides), cfg, GUIDE_MODELS, out, client)
    assert not client.workflows


# --- generate ----------------------------------------------------------------------


def test_generate_saves_image_and_metadata(cfg, lora_files, tmp_path):
    """Accanto all'immagine c'è un .json con tutto ciò che serve a rifarla."""
    result = generate(req(loras=[Lora(name="aiko_v1")]), cfg, MODELS, tmp_path / "out", FakeClient())
    assert result.cached is False
    assert result.path.read_bytes() == b"png"
    meta = json.loads(result.path.with_suffix(".json").read_text())
    assert result.path.stem == meta["key"]
    assert meta["models"] == {
        "checkpoints/base": CKPT_SHA,
        "loras/aiko_v1": hashlib.sha256(b"aiko_v1").hexdigest(),
    }
    assert meta["workflow"]["name"] == "txt2img_lora" and len(meta["workflow"]["sha256"]) == 64
    assert meta["seconds"] >= 0
    # La richiesta salvata, riletta, porta alla stessa chiave.
    assert cache_key(normalize(GenRequest(**meta["request"])), meta["models"]) == meta["key"]


def test_generate_uses_cache(cfg, tmp_path):
    """La stessa richiesta non viene rigenerata; un'altra sì."""
    client = FakeClient()
    first = generate(req(), cfg, MODELS, tmp_path, client)
    again = generate(req(prompt=" 1girl "), cfg, MODELS, tmp_path, client)
    assert again.cached and again.path == first.path and len(client.workflows) == 1
    assert not generate(req(seed=8), cfg, MODELS, tmp_path, client).cached


def test_generate_lora_named_like_checkpoint(cfg, lora_files, tmp_path):
    """Una LoRA omonima del checkpoint non ne nasconde l'hash: cambiato il checkpoint, si rigenera."""
    (lora_files / "base.safetensors").write_bytes(b"lora")
    request, client = req(loras=[Lora(name="base")]), FakeClient()
    generate(request, cfg, MODELS, tmp_path, client)
    changed = [MODELS[0].model_copy(update={"sha256": "b" * 64})]
    assert not generate(request, cfg, changed, tmp_path, client).cached


def test_generate_ignores_incomplete_image(cfg, tmp_path):
    """Un'immagine senza metadati (salvataggio interrotto) viene rigenerata."""
    client = FakeClient()
    generate(req(), cfg, MODELS, tmp_path, client).path.with_suffix(".json").unlink()
    assert not generate(req(), cfg, MODELS, tmp_path, client).cached


@pytest.mark.parametrize(
    "change, message",
    [
        ({"checkpoint": "altro"}, "checkpoint altro"),
        ({"loras": [Lora(name="manca")]}, "manca.safetensors"),
        ({"controlnet": ControlNet(type="depth", image="posa.png")}, "controlnet"),
        ({"regions": [Region(x=0, width=512, prompt="1girl", lora=Lora(name="manca"))]}, "manca.safetensors"),
    ],
)
def test_generate_rejects(cfg, tmp_path, change, message):
    """Modelli mancanti e controlli non ancora supportati: errore chiaro prima di chiamare ComfyUI."""
    client = FakeClient()
    with pytest.raises(ValueError, match=message):
        generate(req(**change), cfg, MODELS, tmp_path, client)
    assert not client.workflows
