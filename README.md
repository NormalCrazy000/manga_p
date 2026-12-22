# manga

Pipeline locale per creare manga da sceneggiatura YAML: tutto gira sulla propria GPU
(RTX 4080 SUPER, 16 GB) tramite una ComfyUI già installata, senza API a pagamento.
Il piano completo è in [`plan/manga-pipeline.md`](plan/manga-pipeline.md).

## Setup

### 1. Driver NVIDIA

Serve il driver proprietario NVIDIA (il driver libero `nouveau` non basta per CUDA).
Su Ubuntu:

```bash
sudo ubuntu-drivers install
sudo reboot
```

Con Secure Boot attivo, durante l'installazione viene chiesta una password: al riavvio
scegli "Enroll MOK" e inseriscila, altrimenti il modulo `nvidia` non si carica.
Dopo il riavvio `nvidia-smi` deve mostrare la GPU.

### 2. ComfyUI

ComfyUI si usa dove è già installata (default `~/Documents/ComfyUI`), con il suo `.venv`.
PyTorch deve essere la build CUDA: questo comando deve stampare `True`.

```bash
~/Documents/ComfyUI/.venv/bin/python -c "import torch; print(torch.cuda.is_available())"
```

Se torch manca o è la build solo CPU, installa quella CUDA nell'ambiente di ComfyUI:

```bash
cd ~/Documents/ComfyUI
uv pip install --python .venv/bin/python torch torchvision torchaudio \
  --index-url https://download.pytorch.org/whl/cu130
```

Se ComfyUI-Manager non è ancora installato:

```bash
git clone https://github.com/Comfy-Org/ComfyUI-Manager ~/Documents/ComfyUI/custom_nodes/ComfyUI-Manager
```

Da ComfyUI-Manager installa i nodi custom `ComfyUI_IPAdapter_plus`,
`comfyui_controlnet_aux`, `ComfyUI-Impact-Pack` e `ComfyUI-Impact-Subpack` (quest'ultimo
contiene il caricatore dei rilevatori YOLO usati da FaceDetailer), poi riavvia ComfyUI.
Il Subpack carica i file `.pt` solo se elencati nella sua whitelist: aggiungi
`anime-face-yolov8s-v1.4.pt` come indicato nel README del Subpack. Per avviare ComfyUI:

```bash
cd ~/Documents/ComfyUI && .venv/bin/python main.py
```

### 3. Pacchetto `manga`

Serve [uv](https://docs.astral.sh/uv/). Dalla radice del repo:

```bash
uv sync
```

Percorso e URL di ComfyUI e la cartella dei modelli stanno in `config.yaml`.
I comandi si lanciano dalla radice del repo, dove si trovano `config.yaml` e `models.yaml`.

### 4. Modelli

I modelli (checkpoint NoobAI-XL, ControlNet, IP-Adapter, upscaler, tagger, rilevatore
di volti) sono elencati in `models.yaml` con URL e sha256. Pesano circa 15 GB e si
scaricano in `models/` alla radice del repo, ignorata da git (`models_dir` in `config.yaml`):

```bash
uv run manga models download                 # tutti
uv run manga models download --only 4x-animesharp   # uno solo
```

I file già presenti con l'hash giusto vengono saltati. Il comando scrive anche la
sezione `manga` di `extra_model_paths.yaml` di ComfyUI (le altre sezioni restano), così
ComfyUI vede i modelli: riavviala dopo il primo download.

### 5. Verifica

```bash
uv run manga doctor
```

Controlla modulo kernel `nvidia`, `nvidia-smi`, VRAM, torch CUDA nell'ambiente di
ComfyUI, ComfyUI raggiungibile, nodi custom e modelli (presenza e sha256). Ogni controllo
stampa `OK` o `ERRORE` con un suggerimento; esce con codice 1 se qualcosa non va.
Non corregge nulla da solo.

```bash
uv run manga doctor --smoke
```

Fa anche una generazione di prova 1024×1024 col checkpoint base (ComfyUI deve essere
avviata), la salva in `build/smoke.png` e stampa il tempo impiegato.

## Progetti

Un manga sta in `projects/<nome>/`: impostazioni, schede di personaggi, oggetti e luoghi,
e una pagina YAML per ogni pagina dello storyboard. `projects/esempio/` è un progetto
completo; il riferimento di ogni campo è in [`docs/schema.md`](docs/schema.md).

```bash
uv run manga new mio-manga        # crea projects/mio-manga con file di esempio commentati
uv run manga validate mio-manga   # controlla tutti i file e i riferimenti tra loro
```

`validate` stampa ogni errore come `file:riga: campo: messaggio` ed esce con codice 1 se
ne trova. I template di layout delle pagine sono in `assets/layouts/`.

## Generazione di prova

Con ComfyUI avviata e i modelli scaricati:

```bash
uv run manga gen --prompt "1girl, long hair, smile" --seed 42
uv run manga gen --prompt "aiko, smile" --seed 42 --lora aiko_v1:0.8   # --lora è ripetibile
```

Usa il primo checkpoint di `models.yaml` e aggiunge da solo i tag dello stile bianco e nero.
`--lora nome:peso` cerca `nome.safetensors` in `models/loras/`. L'immagine va in
`build/gen/<chiave>.png`, con accanto un `.json` che contiene la richiesta completa, gli hash
dei modelli, la versione del workflow e il tempo impiegato. La chiave dipende dalla richiesta
e dai modelli: ripetendo lo stesso comando l'immagine esistente viene riusata. Una modifica
ai template in `src/manga/workflows/` non cambia la chiave: per rifare un'immagine già
generata, cancella i suoi due file.

## Scelta delle varianti

```bash
uv run manga review mio-manga                                  # stampa l'indirizzo della pagina
uv run manga review mio-manga --target panels/p001             # solo gli elementi di una pagina
uv run manga select mio-manga panels/p001/1 2                  # sceglie la variante 2 senza aprire la pagina
uv run manga select mio-manga characters/aiko/dataset 1 3 4    # più immagini, per un dataset
```

`manga review` avvia un server locale, raggiungibile solo da questo computer, e resta attivo fino
a Ctrl+C. Mostra gli elementi che hanno immagini in `projects/<nome>/build/`:

| Elemento | Scelta |
|---|---|
| `panels/<pagina>/<cella>` | una variante per vignetta |
| `characters/<id>/candidates`, `props/<id>/candidates` | un'immagine |
| `characters/<id>/dataset`, `props/<id>/dataset` | quante se ne vogliono |

Un clic sceglie la variante, un altro toglie la scelta. La nota si salva con "Salva nota". Le immagini scartate dall'auto-review
restano visibili, sbiadite e con il motivo, e si possono scegliere lo stesso. "Rigenera" aggiunge
tante varianti quante ne indica `variants` in `project.yaml`, con la stessa richiesta e seed nuovi:
serve ComfyUI avviata, e non vale per i dataset. Se nel frattempo un altro
comando aggiunge immagini o scelte, ricarica la pagina per vederle.

`manga select` usa i numeri mostrati nella pagina e sostituisce la scelta precedente: per un dataset indica
ogni volta tutti i numeri. Scelte e note
finiscono in `projects/<nome>/selections.yaml`, da versionare
(formato in [`docs/schema.md`](docs/schema.md#scelte-selectionsyaml)).

## Test

```bash
uv run pytest
```
