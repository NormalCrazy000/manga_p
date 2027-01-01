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

Per avviare ComfyUI:

```bash
cd ~/Documents/ComfyUI && .venv/bin/python main.py --disable-dynamic-vram
```

Con ComfyUI v0.50.0 e NoobAI XL 1.1, le vignette con due LoRA regionali possono fermarsi in
`KSampler` con l’errore `Half and BFloat16`. L’opzione `--disable-dynamic-vram` usa fin dall’avvio
la modalità di caricamento richiesta dalle LoRA regionali. Se ComfyUI è già aperta, riavviala
con questa opzione e ripeti `manga render` per riutilizzare le varianti già salvate.

### 3. Pacchetto `manga`

Serve [uv](https://docs.astral.sh/uv/). Dalla radice del repo:

```bash
uv sync
```

Percorso e URL di ComfyUI e la cartella dei modelli stanno in `config.yaml`.
I comandi si lanciano dalla radice del repo, dove si trovano `config.yaml`, `models.yaml` e `custom_nodes.yaml`.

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

### 5. sd-scripts (per addestrare le LoRA)

L'addestramento gira in un container Docker, isolato dal resto del computer. Servono
[Docker](https://docs.docker.com/engine/install/ubuntu/), utilizzabile senza `sudo`, e il
[NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html), che dà
la GPU ai container. Dopo averli installati:

```bash
sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker
bash scripts/setup_sd_scripts.sh
```

Lo script costruisce l'immagine `manga-sd-scripts` con [kohya-ss sd-scripts](https://github.com/kohya-ss/sd-scripts): scarica
alcuni GB e ne occupa circa 12. Serve solo a `manga lora train`. Va rilanciato quando cambia `docker/sd-scripts/`.

### 6. Verifica

```bash
uv run manga doctor
```

Controlla modulo kernel `nvidia`, `nvidia-smi`, VRAM, torch CUDA nell'ambiente di
ComfyUI, ComfyUI raggiungibile, nodi custom (presenza e commit), modelli (presenza e sha256), Docker e la GPU nel container
di sd-scripts. Nel container verifica anche che Transformers riesca a importare CLIP. Sia il controllo
sia l'addestramento usano la cache temporanea di TorchInductor in `/tmp/torchinductor`, così funzionano
anche quando l'utente numerico non è registrato nel container. Ogni controllo stampa `OK` o `ERRORE` con un suggerimento; esce con codice 1 se qualcosa non va.
Non corregge nulla da solo.

```bash
uv run manga doctor --smoke
```

Fa anche una generazione di prova 1024×1024 col checkpoint base (ComfyUI deve essere
avviata), la salva in `build/smoke.png` e stampa il tempo impiegato.

### 7. Nodi custom di ComfyUI

I tre nodi richiesti sono in `custom_nodes.yaml`, ciascuno bloccato a un commit. Per ogni nodo mancante
o diverso, esegui il comando Git stampato da `uv run manga doctor`. Quando tutti e tre i nodi risultano
`OK`, installa le loro librerie e `onnxruntime` nell'ambiente di ComfyUI, poi riavvia ComfyUI.
FaceDetailer usa `onnxruntime` per cercare i volti.

Dalla radice del repository entra nella cartella indicata da `comfyui.path` in `config.yaml`.
Se hai installato ComfyUI nel repository, usa `cd ./ComfyUI` al posto del primo comando.

```bash
cd ~/Documents/ComfyUI
# ComfyUI_IPAdapter_plus non ha librerie sue.
uv pip install --python .venv/bin/python onnxruntime \
  -r custom_nodes/comfyui_controlnet_aux/requirements.txt \
  -r custom_nodes/ComfyUI-Impact-Pack/requirements.txt
```

### Sicurezza

Modelli e librerie si scaricano da Internet e girano sul tuo computer. Cosa è protetto:

- **Addestramento**: il container non ha rete né privilegi e non è root. Vede solo il checkpoint, le immagini scelte e le loro
  didascalie, in sola lettura, e scrive solo in `build/<elemento>/training/` del progetto. Se Docker o la GPU nel container
  mancano, `manga lora train` si ferma: non addestra mai senza isolamento.
- **Versioni**: immagine di base, sd-scripts, tutte le sue librerie e i tokenizer sono bloccati con digest, commit o hash; i
  modelli di `models.yaml` con lo sha256.
- **Formati**: i file di `models.yaml` sono `.safetensors`, `.onnx` e un `.csv`, che contengono solo dati. Un `.pt` può eseguire codice
  quando viene caricato, e lo sha256 dice solo che il file è quello previsto, non che è innocuo.

Cosa non lo è:

- **ComfyUI gira fuori dal container**, con tutti i tuoi permessi, insieme ai suoi nodi custom: è il rischio principale che
  resta. `manga doctor` avvisa se i nodi non sono ai commit di `custom_nodes.yaml`, ma non controlla file modificati a mano, e
  le librerie dei nodi non sono bloccate.
- I file in `build/<elemento>/training/` li scrive il container: non eseguirli, e non aprire quella cartella come un repo git,
  perché una `.git` messa lì da un container compromesso può far eseguire comandi.
- Il nodo DWPose, usato da `manga pose extract`, scarica da solo i suoi modelli, senza hash; uno è un `.pt`.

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

I file si scrivono a mano, oppure in Claude Code con la skill `/testo-a-yaml`: le dai una sceneggiatura o la descrizione
di un personaggio in testo libero, e lei scrive pagine e schede riusando quelle che ci sono già, sceglie i layout e
controlla tutto con `validate`. Prima di creare una scheda nuova chiede conferma, e alla fine elenca le scelte che il
testo lasciava aperte. Claude Code usa l'abbonamento, non un'API a pagamento, ma il testo viene inviato ad Anthropic.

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

## Personaggi e oggetti

Dalla scheda di un personaggio o di un oggetto si arriva alle immagini con cui addestrare la sua LoRA.
In Claude Code la skill `/nuovo-personaggio` guida tutti i passi; a mano, con ComfyUI avviata:

```bash
uv run manga character candidates mio-manga aiko                   # 12 ritratti dalla scheda
uv run manga review mio-manga --target characters/aiko/candidates  # scegli il canonico
uv run manga character dataset mio-manga aiko                      # fissa il canonico e genera il dataset
uv run manga review mio-manga --target characters/aiko/dataset     # scegli le immagini coerenti
uv run manga character dataset mio-manga aiko                      # di nuovo: copia le scelte in selected/
```

L'id può essere di una scheda in `characters/` o in `props/` (per un oggetto i target iniziano con `props/`).

| | Candidati | Dataset | Da scegliere |
|---|---|---|---|
| Personaggio | 12 | 40: 7 viste, 6 espressioni e 7 pose, due volte ciascuna | almeno 15 |
| Oggetto | 12 | 20: 10 angolazioni, due volte ciascuna | almeno 10 |

Le immagini sono a colori su sfondo bianco: il bianco e nero si applica solo nelle vignette. I candidati
indossano il primo outfit della scheda; nel dataset gli outfit si alternano. L'aspetto viene dal canonico
(IP-Adapter), le pose dei personaggi dagli scheletri (ControlNet OpenPose).
Nei dataset dei personaggi con NoobAI-XL 1.1 il peso di IP-Adapter è 0,2 per limitare la saturazione dei colori.
Nei mezzi busti del dataset il generatore omette dal prompt i tag comuni delle calzature per evitare che
il personaggio le tenga in mano. La scheda conserva l'intero outfit.

`manga character dataset` copia il canonico in `build/characters/<id>/selected/canonical.png` e lo scrive
nella scheda (`canonical_image`). Un comando interrotto riparte da dove era arrivato: le immagini già fatte
non si rigenerano. Se scegli un altro canonico o cambi la scheda, ripeti il comando: il dataset
si rigenera e le scelte fatte sulle immagini precedenti non contano più. Se cambi i tratti o il primo outfit,
rilancia prima `candidates` e scegli di nuovo il canonico: quello vecchio mostra ancora l'aspetto precedente.
Le immagini superate restano nella galleria. Per tenerle separate, rinomina la vecchia cartella
`dataset/` in `dataset-originale/` prima di rigenerare, scegliendo un nome libero.

Se hai già generato un dataset di un personaggio con NoobAI-XL 1.1 e peso 0,6, il passaggio a 0,2
richiede una nuova selezione anche a scheda e canonico invariati. Prima di rilanciare il comando,
salva una copia di `selected/` e `selections.yaml` se vuoi conservare le vecchie scelte. Il comando
rimuove da `selected/` le copie delle immagini del dataset e ricopia solo le scelte valide per la nuova serie.

### LoRA

La LoRA insegna al modello l'aspetto del personaggio o dell'oggetto e lo lega a una parola, il trigger, uguale
all'id della scheda. Con le immagini in `selected/`:

```bash
uv run manga lora caption mio-manga aiko     # didascalie delle immagini
uv run manga lora train mio-manga aiko       # nuova versione: models/loras/aiko_v1.safetensors
uv run manga lora test mio-manga aiko        # 4 immagini di prova con l'ultima versione
uv run manga review mio-manga --target characters/aiko/lora   # confronta le versioni
uv run manga lora approve mio-manga aiko 1   # scrive la versione 1 nella scheda
```

- **`caption`** scrive un `.txt` accanto a ogni immagine: il trigger e i tag trovati dal tagger WD14, senza quelli
  dei tratti fissi (`appearance` e `marks` della scheda, capelli, occhi, corporatura), che così si legano al trigger.
  Abiti, espressioni, pose e sfondo restano scritti. I file si possono correggere a mano, ma ripetere il comando li
  sostituisce. Se cambi le immagini scelte, ripetilo prima di addestrare.
- **`train`** addestra anche sul ritratto canonico. ComfyUI deve essere chiusa o senza modelli in memoria: se è
  accesa e la GPU è occupata, il comando si ferma e dice come liberarla. Le versioni precedenti non si sovrascrivono mai; accanto a ogni
  LoRA un `.json` riporta sha256, checkpoint, immagini e parametri usati.
- **`test`** richiede ComfyUI avviata e genera quattro prove con pose e seed fissi a peso 1.0. Per i personaggi
  usa il trigger senza suggerire i tratti fisici, così puoi confrontarli con il canonico. Nei due mezzi busti
  omette i tag riconosciuti per gambe e piedi (come jeans e scarpe). Nelle figure intere mantiene l’outfit completo.
  Per rigenerare tutte le prove senza mescolarle alle precedenti, sposta prima la cartella
  `build/characters/<id>/lora/v<versione>/` del progetto fuori dalla galleria.
- **`approve`** scrive `lora` nella scheda, con peso 1.0: se lo avevi ritoccato a mano, va reimpostato. Si può
  approvare di nuovo una versione precedente.

`models/loras/` è comune a tutti i progetti: due personaggi con lo stesso id si dividono la numerazione, ma `test` e
`approve` accettano solo le LoRA addestrate per quel progetto.

I parametri di base, per 16 GB di memoria, sono in `assets/training/sdxl_character.toml`. Per cambiarne alcuni passa
un file con solo quelli: `manga lora train mio-manga aiko --config miei.toml`. Non può indicare altri file del computer, che
il container non vede, né usare `cache_latents_to_disk` e `cache_text_encoder_outputs_to_disk`, che scrivono accanto alle
immagini. Attenzione ai refusi: sd-scripts ignora
in silenzio un parametro che non conosce.

### Pose

`assets/poses/` contiene gli scheletri OpenPose, 832×1216: `<nome>.json` con i 18 punti del corpo e
`<nome>.png`, l'immagine data al ControlNet. Dopo aver modificato un JSON a mano, ridisegna i PNG:

```bash
uv run scripts/render_poses.py
```

Per riusare la posa di una vignetta riuscita o di una foto, con ComfyUI avviata:

```bash
uv run manga pose extract foto.jpg salto      # crea assets/poses/salto.json e salto.png
```

Poi basta `pose: salto` nelle vignette. Si estrae solo il corpo, senza mani né volto, e nell'immagine deve esserci
una persona sola: se sono di più, ritagliala prima. Una posa esistente si sostituisce solo con `--force`: le immagini
che la usano andranno rigenerate. Al primo uso il nodo DWPose scarica da solo i suoi modelli da Hugging Face.
La posa nuova non entra nel dataset dei personaggi.

## Vignette

```bash
uv run manga render mio-manga p001                 # tutte le vignette della pagina non ancora scelte
uv run manga render mio-manga p001 --panel 2       # solo la vignetta della cella 2, anche se già scelta
uv run manga render mio-manga p001 --variants 8    # 8 varianti invece di quelle di project.yaml
uv run manga review mio-manga --target panels/p001 # scegli una variante per vignetta
```

In Claude Code la skill `/genera-pagina` fa tutti i passi. Serve ComfyUI avviata.

Il prompt si compone da solo: inquadratura e angolo, poi per ogni personaggio trigger della LoRA, tratti, outfit,
espressione e posa a testo libero, quindi oggetti, luogo e `prompt_extra`. Chi non ha una LoRA approvata
(`manga lora approve`) si descrive solo con i tag della scheda, e somiglia meno a sé stesso da una vignetta all'altra.

- **Formato**: quello della cella, portato al formato SDXL più vicino (circa 1 megapixel).
- **Più personaggi**: l'immagine si divide in fasce verticali uguali, una a testa, nell'ordine dato da `position`
  (a parità, quello della pagina). Prompt e LoRA di ciascuno valgono solo nella sua. Gli oggetti sono comuni a tutta
  la vignetta: per dire chi li tiene scrivilo nella sua `pose` (es. `holding shinai`).
- **Pose**: con il nome di una posa della libreria lo scheletro si adatta alla vignetta, altrimenti `pose` è testo.
  Usa pose adatte all'inquadratura: `corsa` è una figura intera, `busto-fronte` un busto. Con un solo personaggio
  `position` conta solo se ha una posa della libreria e la cella non è verticale: lì resta al centro. Con più personaggi dalla a tutti o a nessuno: lo scheletro
  guida l'intera immagine, e chi ne è senza può venire male.
- **`over-shoulder`**: con più personaggi si guardano tra loro; chi è di spalle si scrive nella sua `pose`
  (`from behind`).
- **Volti**: in `wide` e `full-body`, dove sono piccoli, vengono ridisegnati ingranditi (FaceDetailer).
- **Luoghi**: la prima immagine di `references` della scheda guida l'atmosfera, con peso basso (IP-Adapter).

Le vignette già scelte si saltano anche se cambi la pagina: per rifarle usa `--panel`. Ripetere il comando senza aver
cambiato nulla non genera immagini nuove: aumenta `--variants` o usa "Rigenera" nella pagina di scelta.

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
| `characters/<id>/lora/v<n>`, `props/<id>/lora/v<n>` | non serve: si approva con `manga lora approve` |

Un clic sceglie la variante, un altro toglie la scelta. La nota si salva con "Salva nota". Le immagini scartate dall'[auto-review](#auto-review)
restano visibili, sbiadite e con il motivo, e si possono scegliere lo stesso. "Rigenera" aggiunge
tante varianti quante ne indica `variants` in `project.yaml`, con la stessa richiesta e seed nuovi:
serve ComfyUI avviata, e non vale per i dataset e le prove delle LoRA. Se nel frattempo un altro
comando aggiunge immagini o scelte, ricarica la pagina per vederle.

`manga select` usa i numeri mostrati nella pagina e sostituisce la scelta precedente: per un dataset indica
ogni volta tutti i numeri. Scelte e note
finiscono in `projects/<nome>/selections.yaml`, da versionare
(formato in [`docs/schema.md`](docs/schema.md#scelte-selectionsyaml)).

### Auto-review

Con `auto_review: true` in `project.yaml`, le skill `/genera-pagina` e `/nuovo-personaggio` fanno controllare a Claude
Code le immagini prima di aprire la pagina di scelta: scarta quelle con errori evidenti e scrive il motivo. La scelta
resta tua, anche tra le scartate. Con la skill `/auto-review` si può chiedere il controllo in qualsiasi momento. Claude
Code usa l'abbonamento, non un'API a pagamento, ma le immagini guardate vengono inviate ad Anthropic.

Controlla tratti e abiti rispetto alla scheda, mani e arti, personaggi mancanti o in più, colore nelle vignette in bianco e
nero, scritte e filigrane. Valgono le vignette e i dataset di personaggi e oggetti. La skill usa due comandi:

```bash
uv run manga autoreview prepare mio-manga p001                      # immagini da controllare e aspetto atteso
uv run manga autoreview prepare mio-manga characters/aiko/dataset
uv run manga autoreview write mio-manga panels/p001/1 < esiti.json  # controlla e salva gli esiti
```

`prepare` elenca solo le immagini senza un esito: dopo "Rigenera" si guardano solo le nuove. Per ripetere tutto cancella
il `review.json` dell'elemento (formato in [`docs/schema.md`](docs/schema.md#scarti-reviewjson)).

## Impaginazione

Quando ogni vignetta di una pagina ha una scelta:

```bash
uv run manga compose mio-manga p001     # projects/mio-manga/build/pages/p001_art.png
```

Il risultato è la pagina senza testo, in scala di grigi e alla risoluzione di stampa. Le vignette si ingrandiscono 4 volte
con il modello `upscale` di `models.yaml`, si ritagliano nelle celle del layout e ricevono retini e bordo nero. Serve
ComfyUI avviata solo la prima volta: le immagini ingrandite restano in `build/upscale/`, così dopo aver cambiato
ritaglio, retini o bordi la pagina si ricompone in pochi secondi. A parità di scelte e impostazioni il file è identico.

Se manca una scelta il comando si ferma e dice quale. Si regola tutto dai file YAML ([`docs/schema.md`](docs/schema.md)):

- **Ritaglio**: riempie la cella partendo dal centro; `focus` nella vignetta sposta il punto da tenere, es. `[0.5, 0.2]`
  se una testa viene tagliata.
- **Retini**: i grigi medi diventano punti; linee, neri pieni e bianco restano. `screentone` in `project.yaml` ne regola
  l'intensità, `screentone: false` in una vignetta li toglie.
- **Bordi e margini**: `page.border_mm` e `page.margin_mm` in `project.yaml`. Cambiare i margini cambia le proporzioni
  delle celle: fallo prima di generare le vignette.

## Balloon

```bash
uv run manga letter mio-manga p001      # dalla pagina composta a projects/mio-manga/build/pages/p001.png
uv run manga page mio-manga p001        # compose e letter insieme
```

`letter` aggiunge alla pagina già composta le battute di `dialogues`: non serve ComfyUI, solo il modello
`anime-face-yolov8s-onnx` (`manga models download --only anime-face-yolov8s-onnx`). Se hai cambiato scelte, ritagli,
layout o formato della pagina usa `page`, che rifà anche la composizione.

- **Forma**: ovale per `speech`, nuvola con bollini per `thought`, bordo a punte per `shout`, riquadro per `narration`.
- **Posizione**: in alto e vicino a chi parla, senza coprire i volti, nell'ordine di lettura di `reading_direction`: scrivi
  le battute nell'ordine in cui vanno lette. `anchor` in una battuta ne fissa il posto, anche sopra un volto. A parità di
  file il risultato è identico.
- **Coda**: va verso il volto di chi parla, riconosciuto dalla sua `position`. Chi non è tra i `characters` della vignetta
  è fuori campo, e il suo balloon non ha coda; manca anche se il balloon è quasi attaccato al volto o al bordo.
- **Testo**: va a capo da solo; se non c'è posto si rimpicciolisce, da 9 a 6,5 punti, in tutta la vignetta.

Un `AVVISO` nomina le battute da sistemare: quelle che non entrano, e che non vengono disegnate, e quelle che coprono un
volto o escono dall'ordine di lettura. Accorcia il testo, spostalo con `anchor` o usa una cella più grande.

I font sono in `assets/fonts/`: quelli predefiniti sono Comic Neue (licenza OFL, in `ComicNeue-OFL.txt`). Per usarne altri
copia lì i file e indicali in `fonts` di `project.yaml`. [Anime Ace](https://blambot.com/pages/licensing) è gratuito per i
fumetti indipendenti ma non si può ridistribuire: i file `anime*` in quella cartella sono ignorati da git. Controlla che il
font scelto abbia le lettere accentate.

## Esportazione

```bash
uv run manga export mio-manga                                 # tutte le pagine, in PNG, PDF e CBZ
uv run manga export mio-manga --pages 1-10 --format pdf,cbz   # da p001 a p010, solo PDF e CBZ
uv run manga export mio-manga --no-build                      # si ferma se una pagina è da rifare
```

I risultati vanno in `projects/mio-manga/build/export/` e sostituiscono quelli dell'esportazione precedente, anche se
era di altre pagine:

- **`png/`**: le pagine finali, una per file, con il loro nome.
- **`mio-manga.pdf`**: una pagina per foglio, alle dimensioni di stampa di `project.yaml` (B6 se non cambiate) e senza
  perdita di qualità.
- **`mio-manga.cbz`**: per i lettori di fumetti, con le pagine numerate di seguito e un `ComicInfo.xml` che riporta
  `title` e il verso di `reading_direction`.

Le pagine mancanti, o più vecchie di `project.yaml`, del loro file, del layout o di `selections.yaml`, si rifanno prima
come con `manga page`; con `--no-build` il comando si ferma e le elenca. Qualsiasi modifica a `selections.yaml`, anche
una nota o la scelta di un ritratto, fa rifare tutte le pagine: ComfyUI serve solo per le vignette non ancora
ingrandite. Se cambi un font in `assets/fonts/` senza cambiarne il nome, rifai le pagine con `manga page`.

`--pages` usa i numeri dei nomi dei file (`p007` è la 7): quelli dell'intervallo devono esistere tutti, e i file con nomi
di altro tipo, es. `p002b`, restano fuori. L'ordine è quello dei nomi.

## Controlli manuali

Dalla radice del repository, esegui i comandi uno alla volta prima del commit. Controlla l’esito di ciascuno
e prosegui con gli altri anche se uno fallisce.

```bash
uv run --locked pytest -q
uv format --check --exclude-newer '7 days' -- --line-length 120 src tests scripts
git diff --check HEAD
scripts/vuln_scan.sh
```

- **Test** — `--locked` impedisce a uv di aggiornare `uv.lock` durante la verifica.
- **Formattazione** — il comando esegue Ruff in sola lettura sui percorsi indicati. Le 120 colonne sono una
  scelta per questo controllo locale. Per limitare il controllo ai file modificati, sostituisci `src tests scripts`
  con i percorsi dei file Python. `git diff --check HEAD` segnala problemi di spaziatura nelle modifiche tracciate.
- **Sicurezza** — lo script scarica al primo uso [OSV-Scanner](https://google.github.io/osv-scanner/) e
  [Trivy](https://trivy.dev), verifica gli hash e richiede accesso alla rete. Analizza `uv.lock` e
  `docker/sd-scripts/requirements.lock`. Verifica che entrambi siano presenti e tracciati da Git.
  La scansione dei lockfile non copre il sistema operativo del container né l’ambiente locale di ComfyUI.

Per vedere il codice di uscita della scansione, esegui `echo $?` subito dopo lo script. Il codice `0` indica
che non sono emersi rilievi dopo i filtri. Se compare `nothing checked`, nessun lockfile è stato verificato.
Il codice `1` indica vulnerabilità rilevate e `2` un controllo incompleto. Leggi anche le esclusioni e le
scadenze in `osv-scanner.toml` e `.trivyignore.yaml`.

In locale avvii tu i controlli. GitHub Actions esegue separatamente la scansione dei lockfile a ogni push e ogni giorno.

### Regola dei sette giorni

Usa solo artefatti pubblicati da almeno 168 ore, anche per gli aggiornamenti di sicurezza. Il progetto configura
`exclude-newer = "7 days"` per uv. Per rigenerare il lock Docker segui il comando in testa al file e scrivi
`--exclude-newer '7 days'`. Il [cooldown di Dependabot](https://docs.github.com/en/code-security/reference/supply-chain-security/dependabot-options-reference)
si applica agli aggiornamenti ordinari. Per le proposte di sicurezza verifica la data prima di accettarle.
Aggiorna subito i database delle vulnerabilità.
