# manga-pipeline: Pipeline locale per creare manga da sceneggiatura YAML

L'utente scrive sceneggiatura e schede di personaggi, oggetti e luoghi in YAML; la pipeline genera vignette, pagine impaginate con balloon e il capitolo esportato, tutto in locale.
L'aspetto di personaggi e oggetti resta coerente grazie a schede YAML fisse, una LoRA per personaggio/oggetto, seed registrati e scelte dell'utente salvate.

Decisioni comuni a tutti i punti (ripetute in ciascuno dove servono):
- Tutto in locale sulla RTX 4080 SUPER (16 GB). Claude Code in abbonamento fa da regista tramite skill nel repo; nessuna API a pagamento (né Anthropic né OpenAI).
- Codice: pacchetto Python `manga` gestito con `uv`, CLI `manga` (typer), test con pytest.
- ComfyUI già installata in `~/Documents/ComfyUI`, comandata via API HTTP/websocket; percorso e URL in `config.yaml`.
- Modelli in `models/` alla radice del repo (ignorata da git), elencati in `models.yaml` con URL, sha256 e destinazione.
- Stile: bianco e nero con retini; il campo `style` esiste già nella configurazione (`bw`, `color` in futuro).
- Lettura giapponese (destra→sinistra) predefinita, configurabile.
- Formato pagina B6 (128×182 mm) 600 dpi in scala di grigi; export PNG, PDF e CBZ.

Modelli e strumenti necessari (le versioni esatte si verificano al punto 1, in cerca di release più recenti della stessa famiglia):
- Driver NVIDIA proprietario + PyTorch CUDA nell'ambiente di ComfyUI.
- ComfyUI + ComfyUI-Manager; nodi custom: ComfyUI_IPAdapter_plus, comfyui_controlnet_aux (DWPose/OpenPose), ComfyUI-Impact-Pack (FaceDetailer).
- Checkpoint: famiglia Illustrious XL (NoobAI-XL o Illustrious-XL ultima versione), VAE SDXL incluso.
- ControlNet SDXL: OpenPose, Lineart e Depth (xinsir ControlNet Union SDXL ProMax, o quelli specifici NoobAI).
- IP-Adapter Plus SDXL (ViT-H) + CLIP Vision ViT-H.
- Regional prompting: nodi core di ComfyUI (Conditioning Set Mask + hook LoRA per regione).
- Upscaler: 4x-AnimeSharp (alternativa RealESRGAN_x4plus_anime_6B).
- Tagger: WD14 `wd-eva02-large-tagger-v3` con onnxruntime-gpu.
- Addestramento LoRA: kohya-ss sd-scripts (`sdxl_train_network.py`) in un ambiente `uv` separato in `tools/sd-scripts`.
- Rilevamento volti anime: YOLOv8 anime face (ultralytics).
- Librerie Python: pydantic, ruamel.yaml, typer, httpx, websockets, Pillow, numpy, opencv-python, img2pdf, pytest.
- Font: Comic Neue (OFL) e Anime Ace (Blambot, uso personale) in `assets/fonts/`.

## 1. env-check: Verifica ambiente e scheletro del progetto

Verifica che driver NVIDIA, CUDA e la ComfyUI esistente funzionino e crea lo scheletro del progetto.
Senza GPU attiva nessun altro punto ha senso, quindi è il primo.

### Decisioni
- Pacchetto Python `manga` con `uv` (`pyproject.toml`, `src/manga/`), CLI `manga` con typer, test con pytest.
- ComfyUI non si reinstalla: si usa `~/Documents/ComfyUI`, percorso e URL (default `http://127.0.0.1:8188`) in `config.yaml` alla radice del repo.
- Modelli in `models/{checkpoints,loras,controlnet,ipadapter,clip_vision,upscale,tagger,detect}`, collegati a ComfyUI tramite `extra_model_paths.yaml` generato dalla CLI.
- `models.yaml` elenca ogni modello della sezione "Modelli e strumenti" con nome, URL, sha256, cartella; le versioni esatte si scelgono in questo punto, preferendo release più recenti della stessa famiglia se esistono.
- Ogni controllo stampa OK/ERRORE con un suggerimento di correzione; nessuna correzione automatica del sistema (driver, pacchetti apt).

### Modifiche
- `pyproject.toml`, `src/manga/__init__.py`, `src/manga/cli.py`, `config.yaml`, `models.yaml`, `.gitignore` (build, tools, modelli).
- `manga doctor`: controlla modulo kernel nvidia caricato, `nvidia-smi`, `torch.cuda.is_available()` nell'ambiente di ComfyUI, VRAM, ComfyUI raggiungibile, nodi custom installati, modelli presenti con hash corretto.
- `manga models download [--only nome]`: scarica in `models/`, verifica sha256, salta i file già corretti; scrive `extra_model_paths.yaml` per ComfyUI.
- `manga doctor --smoke`: genera un'immagine 1024×1024 di prova col checkpoint base e la salva in `build/smoke.png`, riportando il tempo.
- Test: parsing di `config.yaml`/`models.yaml`, verifica hash, i controlli di doctor con dipendenze simulate.
- `README.md` con i passi di setup (driver incluso).

## 2. project-schema: Schemi YAML del progetto manga

Definisce e valida tutti i file YAML che l'utente scrive: progetto, personaggi, oggetti, luoghi, pagine e template di layout.
Sono la "memoria deterministica": ogni generazione parte solo da questi file.

### Decisioni
- Modelli pydantic in `src/manga/schema/`; YAML letti con ruamel.yaml; errori con file, riga e campo.
- Un progetto manga sta in `projects/<nome>/`: `project.yaml`, `characters/<id>.yaml`, `props/<id>.yaml`, `locations/<id>.yaml`, `pages/p001.yaml`…; l'output generato va in `projects/<nome>/build/` (ignorato da git), le scelte dell'utente in `projects/<nome>/selections.yaml` (versionato).
- `project.yaml`: titolo, `style: bw` (enum con `color` previsto ma non ancora supportato), `reading_direction: rtl|ltr` (default `rtl`), formato pagina (default B6 600 dpi), checkpoint, numero di varianti per vignetta (default 4), `auto_review: false`, font per tipo di testo.
- Personaggio: `id`, nome, tag di aspetto (stile Danbooru: capelli, occhi, corporatura, età apparente), abiti (più outfit con nome), segni particolari, tag negativi, `lora: {name, version, trigger, weight}` (vuoto finché non addestrata), `canonical_image`.
- Oggetto: come il personaggio, senza abiti. Luogo: tag descrittivi, immagini di riferimento opzionali (per IP-Adapter).
- Template di layout in `assets/layouts/<nome>.yaml`: celle con poligono in coordinate relative alla pagina (bordi obliqui ammessi), ordine di lettura; il formato di ogni vignetta si ricava dalla cella.
- Pagina: `layout`, lista vignette con `cell`, `shot` (es. `close-up`, `medium`, `wide`, `full-body`, `over-shoulder`), `angle`, personaggi presenti con `outfit`, `expression`, `pose` (nome da libreria pose o testo), posizione nella vignetta (`left|center|right`), oggetti, luogo, `prompt_extra`, `negative_extra`, `seed` opzionale; dialoghi con `speaker`, `type` (`speech|thought|shout|narration`), `text`, `anchor` opzionale.
- Riferimenti incrociati verificati (personaggio, outfit, cella, layout esistono).

### Modifiche
- `src/manga/schema/{project,character,prop,location,page,layout}.py`, `src/manga/project.py` (caricamento e validazione dell'intero progetto).
- `manga validate <progetto>`: valida tutto e stampa gli errori.
- `manga new <nome>`: crea un progetto vuoto con file di esempio commentati.
- `assets/layouts/`: almeno `splash`, `2-orizzontali`, `3-orizzontali`, `4-standard`, `grande+2-piccole`, `5-dinamico` (con un bordo obliquo).
- `projects/esempio/`: 2 personaggi, 1 oggetto, 1 luogo, 2 pagine.
- `docs/schema.md`: riferimento di ogni campo con esempi.
- Test: file validi e non validi per ogni schema, riferimenti incrociati, calcolo del formato vignetta dai template.

## 3. comfy-generate: Generazione deterministica via ComfyUI

Client per l'API di ComfyUI e motore di generazione che, a parità di input, rigenera la stessa immagine e registra tutto ciò che serve a rifarla.
È la base su cui personaggi e vignette verranno generati.

### Decisioni
- ComfyUI in `~/Documents/ComfyUI`, URL in `config.yaml`; il client invia workflow in formato API JSON e attende il risultato via websocket.
- Workflow come template JSON versionati in `src/manga/workflows/` con segnaposto; il codice li riempie, non li costruisce da zero.
- Una richiesta di generazione (`GenRequest`) contiene: prompt positivo/negativo, checkpoint, LoRA con pesi, seed, sampler, step, CFG, dimensioni, controlli opzionali (ControlNet, IP-Adapter, regioni). La chiave di cache è lo sha256 della richiesta normalizzata più gli hash dei modelli.
- Ogni immagine salvata con un file `.json` accanto: richiesta completa, hash modelli, versione workflow, tempo. Se la chiave esiste già, non si rigenera.
- Seed: se non è indicato, derivato in modo deterministico da progetto+pagina+vignetta+indice variante.
- Stile `bw`: tag positivi fissi `monochrome, greyscale, manga, screentone, lineart` e negativi `color` aggiunti dal motore.
- Piccole differenze di pixel tra GPU/driver sono accettate: l'immagine scelta resta il file canonico.

### Modifiche
- `src/manga/comfy/client.py` (coda, websocket, download output, errori e timeout chiari se ComfyUI è spento).
- `src/manga/generate.py` (`GenRequest`, cache, metadati, seed derivato, tag di stile).
- `src/manga/workflows/txt2img.json`, `txt2img_lora.json`.
- `manga gen --prompt ... --seed ... [--lora nome:peso]` per prove manuali.
- Test: normalizzazione e chiave di cache, seed derivato, riempimento template, client con server simulato.

## 4. review-ui: Pagina locale per scegliere le varianti

Pagina HTML locale dove l'utente vede le varianti di ogni vignetta (o le immagini di un dataset) e sceglie quella buona; le scelte finiscono in un registro versionato.
Serve sia per le vignette sia per i model sheet dei personaggi.

### Decisioni
- Server locale minimale (standard library `http.server` o `starlette` + uvicorn) avviato da `manga review <progetto> [--target ...]`, solo su 127.0.0.1.
- Due modalità: `pick-one` (una variante per vignetta) e `pick-many` (selezione multipla per i dataset dei personaggi).
- Registro scelte `projects/<nome>/selections.yaml`: per ogni elemento, file scelto, seed, chiave di cache, data. È ciò che rende la pagina ripetibile.
- Le varianti scartate da Claude (modalità auto-review, file `review.json` accanto alle varianti con `discarded: true` e `reason`) restano visibili, in grigio, con il motivo, e l'utente può sceglierle comunque.
- Azioni: scegli, rigenera solo questa vignetta (nuovi seed), annota. Nessuna dipendenza JS esterna.
- In alternativa alla pagina: `manga select <elemento> <n>` da CLI, così Claude può registrare una scelta detta in chat.

### Modifiche
- `src/manga/review/server.py`, `src/manga/review/static/` (HTML/CSS/JS vanilla), `src/manga/selections.py`.
- Comandi `manga review` e `manga select`.
- Test: lettura/scrittura del registro, lettura di `review.json`, endpoint del server.

## 5. character-sheet: Creazione del personaggio e del suo dataset

Dalla scheda YAML di un personaggio o di un oggetto genera i candidati, fa scegliere il ritratto canonico e produce il dataset di immagini coerenti da cui addestrare la LoRA.
Include la skill Claude `/nuovo-personaggio`.

### Decisioni
- Tutto in locale con il checkpoint Illustrious XL; generazione tramite il motore deterministico (cache e metadati) del punto 3 e scelta tramite la review UI del punto 4.
- Flusso: 12 ritratti candidati dalla scheda → l'utente sceglie il canonico (`pick-one`) → dataset di ~40 immagini con IP-Adapter Plus SDXL dal canonico + ControlNet OpenPose: fronte, profilo sx/dx, tre quarti, retro, figura intera, 6 espressioni (neutra, felice, arrabbiata, triste, sorpresa, imbarazzata), qualche posa → l'utente tiene le coerenti (`pick-many`), minimo 15.
- Dataset generato a colori su sfondo bianco (impara meglio i tratti); il bianco e nero si applica solo nelle vignette.
- Per gli oggetti: 12 candidati, poi ~20 immagini da varie angolazioni, minimo 10.
- Libreria di pose OpenPose versionata in `assets/poses/` (scheletri PNG/JSON con nome), riusata poi nelle vignette.
- Output in `projects/<nome>/build/characters/<id>/{candidates,dataset,selected}`; `canonical_image` scritto nella scheda.
- La skill `/nuovo-personaggio` guida l'utente: crea/valida la scheda, lancia i comandi, apre la review.

### Modifiche
- `src/manga/characters/sheet.py` (candidati, dataset, copia delle scelte in `selected/`).
- `src/manga/workflows/ipadapter_pose.json`.
- `assets/poses/` con le pose di base.
- Comandi `manga character candidates <id>`, `manga character dataset <id>`.
- `.claude/skills/nuovo-personaggio/SKILL.md`.
- Test: piano delle inquadrature generato dalla scheda, conteggi minimi, scrittura della scheda.

## 6. lora-training: Addestramento e fissaggio della LoRA

Dalle immagini scelte di un personaggio o oggetto crea le didascalie, addestra la LoRA in locale, la prova su pose fisse e, se approvata, la fissa nella scheda.
È ciò che garantisce che il personaggio abbia sempre lo stesso aspetto.

### Decisioni
- Didascalie automatiche con WD14 `wd-eva02-large-tagger-v3` (onnxruntime-gpu); si toglie ogni tag che descrive tratti fissi del personaggio (capelli, occhi…) e si mette in testa il trigger (`<id>`), così i tratti si legano al trigger.
- Addestramento con kohya-ss sd-scripts (`sdxl_train_network.py`) in un ambiente `uv` separato in `tools/sd-scripts`, versione bloccata; parametri predefiniti per 16 GB (rank 16, bf16, gradient checkpointing, cache latents, risoluzione 1024 con bucket) in `assets/training/sdxl_character.toml`, sovrascrivibili.
- ComfyUI va fermata o scaricata dalla VRAM durante l'addestramento; il comando lo controlla e avvisa.
- LoRA salvata come `models/loras/<id>_v<n>.safetensors` con sha256; mai sovrascritta, si crea sempre una nuova versione.
- Test di approvazione: 4 pose fisse da `assets/poses/` con seed fissi, viste nella review UI; se l'utente approva, la scheda riceve `lora: {name, version, trigger, weight}`.

### Modifiche
- `src/manga/training/caption.py`, `src/manga/training/train.py`, `src/manga/training/evaluate.py`.
- `assets/training/sdxl_character.toml`, `scripts/setup_sd_scripts.sh`.
- Comandi `manga lora caption <id>`, `manga lora train <id>`, `manga lora test <id>`, `manga lora approve <id> <versione>`.
- Aggiornamento di `manga doctor` con il controllo di sd-scripts.
- Test: filtro dei tag, generazione del config di training, versioning e aggiornamento della scheda.

## 7. panel-render: Dallo storyboard alle vignette

Per ogni vignetta di una pagina YAML costruisce prompt e controlli dalle schede, genera le varianti nel formato della cella del layout e le manda alla review.
Include la skill Claude `/genera-pagina`.

### Decisioni
- Tutto in locale con checkpoint Illustrious XL, LoRA approvate dei personaggi/oggetti presenti, motore deterministico (cache, seed derivati) e review UI con registro `selections.yaml`.
- Prompt composto in ordine fisso: tag di stile `bw`, inquadratura e angolo, per ogni personaggio trigger LoRA + tag di aspetto + outfit + espressione, oggetti, luogo, `prompt_extra`; negativi dalle schede più `negative_extra`.
- Dimensione di generazione: formato della cella del template portato al bucket SDXL più vicino (~1 megapixel); il ritaglio esatto avviene in impaginazione.
- Pose: se `pose` è un nome della libreria, ControlNet OpenPose con quello scheletro; altrimenti solo testo.
- Più personaggi: regional prompting con nodi core (maschera per regione da `left|center|right`, LoRA applicata solo alla sua regione) per evitare che i tratti si mescolino; FaceDetailer per rifinire i volti nelle inquadrature larghe.
- Luoghi con immagini di riferimento: IP-Adapter a peso basso sullo sfondo.
- N varianti (da `project.yaml`, default 4) per vignetta; `--panel` per rigenerarne una sola; le vignette già scelte non si rigenerano.
- La skill `/genera-pagina` valida la pagina, genera, apre la review e riepiloga cosa manca.

### Modifiche
- `src/manga/panels/prompt.py`, `src/manga/panels/render.py`, `src/manga/panels/regions.py`.
- `src/manga/workflows/panel_single.json`, `panel_multi.json`.
- Comando `manga render <progetto> <pagina> [--panel n] [--variants n]`.
- `.claude/skills/genera-pagina/SKILL.md`.
- Test: composizione del prompt dalle schede, calcolo di dimensioni e maschere, scelta del workflow, salto delle vignette già scelte.

## 7b. pose-extract: Posa riutilizzabile estratta da un'immagine

Ricava lo scheletro da una vignetta riuscita o da una foto e lo aggiunge alla libreria di pose, per riusare la stessa posa in altre vignette.
Serve quando una posa descritta a testo libero è venuta bene e la si vuole ripetere; il numero 7b lascia invariati i punti successivi.

### Decisioni
- Tutto in locale: estrazione con il nodo DWPose di `comfyui_controlnet_aux` (già richiesto dal punto 1) via ComfyUI; solo corpo, senza mani né volto.
- Si salva in `assets/poses/<nome>.json` nel formato della libreria del punto 5: tela 832×1216, una sola persona, 18 punti in pixel. Le coordinate del nodo si convertono (verificare se sono normalizzate) e lo scheletro si scala sulla tela senza deformarlo.
- Il PNG non è quello del nodo: si disegna dal JSON con lo stesso codice di `scripts/render_poses.py`, così tutte le pose hanno lo stesso stile e un JSON si può ritoccare a mano.
- Errore chiaro se nell'immagine non c'è nessuna persona o ce n'è più di una.
- Una posa esistente non si sovrascrive senza `--force`: cambiarla fa rigenerare le immagini che la usano.
- La posa nuova si usa nelle vignette con `pose: <nome>`; non entra da sola nel dataset dei personaggi.

### Modifiche
- `src/manga/poses.py` (estrazione, conversione, disegno del PNG; `scripts/render_poses.py` riusa lo stesso disegno; Pillow diventa dipendenza del pacchetto).
- `src/manga/workflows/dwpose.json`; il client di ComfyUI restituisce anche il JSON della posa (`openpose_json`), non solo le immagini.
- Comando `manga pose extract <immagine> <nome> [--force]`.
- README, sezione "Pose".
- Test: conversione e scala delle coordinate, punti non visibili, nessuna o più persone, nome non valido, posa già esistente.

## 8. auto-review: Scarto automatico delle varianti da parte di Claude

Modalità opzionale (`auto_review: true` in `project.yaml`) in cui Claude Code guarda le varianti generate e scarta quelle con errori evidenti, motivando ogni scarto.
La scelta finale resta all'utente, che vede anche le varianti scartate.

### Decisioni
- Si fa con Claude Code in abbonamento tramite una skill (Claude legge le immagini con i suoi strumenti); nessuna API a pagamento.
- Controlli: tratti diversi dalla scheda (capelli, occhi, abiti, segni particolari), mani/arti deformi, personaggi mancanti o in più, presenza di colore in stile `bw`, testo o filigrane spurie.
- Esito in `review.json` accanto alle varianti: per ognuna `discarded`, `reason`, `checks`; la review UI mostra le scartate in grigio con il motivo e permette di sceglierle comunque.
- Se tutte le varianti sono scartate, la skill propone di rigenerare la vignetta, senza farlo da sola.
- Vale anche per i dataset dei personaggi.

### Modifiche
- `.claude/skills/auto-review/SKILL.md` (istruzioni, checklist, formato di `review.json`).
- `src/manga/review/autoreview.py`: comando `manga autoreview prepare <progetto> <pagina>` che produce il riepilogo per Claude (scheda attesa, percorsi delle varianti), e `manga autoreview write` che valida e salva `review.json`.
- `/genera-pagina` invoca l'auto-review quando `auto_review: true`.
- Test: schema di `review.json`, preparazione del riepilogo, integrazione con la review UI.

## 9. page-compose: Impaginazione, retini e upscaling

Compone la pagina finale dalle vignette scelte: le ritaglia nelle celle del template, disegna i bordi, applica i retini e porta tutto alla risoluzione di stampa.
Produce il PNG della pagina senza testo.

### Decisioni
- Pagina B6 (128×182 mm) a 600 dpi in scala di grigi, margini e area di sicurezza da `project.yaml`.
- Vignette prese solo da `selections.yaml`; se una manca, errore che la nomina.
- Upscale con 4x-AnimeSharp via ComfyUI fino alla dimensione della cella, poi ritaglio "cover" centrato (punto di fuoco spostabile con `focus` nella vignetta).
- Celle poligonali (anche oblique) con maschera; bordi neri di spessore configurabile, gutter bianchi.
- Retini: conversione dei grigi medi in pattern a punti (halftone) con numpy/opencv, linee e neri pieni preservati; intensità configurabile, disattivabile per vignetta.
- Determinismo: stessa selezione → stesso PNG.

### Modifiche
- `src/manga/compose/page.py`, `src/manga/compose/screentone.py`, `src/manga/workflows/upscale.json`.
- Comando `manga compose <progetto> <pagina>` → `build/pages/p001_art.png`.
- Test: geometria delle celle con bordi obliqui, ritaglio cover, retini su immagini sintetiche, errore per vignetta mancante.

## 10. lettering: Balloon automatici e testo

Aggiunge alla pagina composta i balloon con i dialoghi: posizionati automaticamente lontano dai volti, ordinati secondo il verso di lettura, con coda verso chi parla.
Produce il PNG finale della pagina.

### Decisioni
- Tipi: `speech` (ovale), `thought` (nuvola con bollini), `shout` (bordo a punte), `narration` (riquadro rettangolare); font per tipo da `project.yaml`, default Comic Neue / Anime Ace in `assets/fonts/`.
- Rilevamento volti con YOLOv8 anime face sulle vignette scelte; il parlante si associa al volto tramite la posizione (`left|center|right`) indicata nella pagina YAML.
- Posizionamento: ricerca delle zone libere nella cella (senza volti, lontano dai bordi), ordine di lettura giapponese (destra→sinistra, alto→basso) di default, `ltr` da `project.yaml`; `anchor` (es. `top-left`) sostituisce la posizione automatica.
- Testo con a capo automatico, accenti italiani, dimensione minima leggibile; se non entra, avviso con il nome della battuta.
- Determinismo: stesso input → stessa posizione.

### Modifiche
- `src/manga/lettering/detect.py`, `src/manga/lettering/layout.py`, `src/manga/lettering/balloons.py`.
- `assets/fonts/` con le licenze.
- Comando `manga letter <progetto> <pagina>` → `build/pages/p001.png`; `manga page <progetto> <pagina>` esegue compose + letter.
- Test: ordine di lettura rtl/ltr, posizionamento senza sovrapposizione ai volti, `anchor`, a capo e overflow, forme dei balloon.

## 11. export: Esportazione del capitolo

Raccoglie le pagine finali di un progetto e le esporta come PNG, PDF e CBZ.
È l'ultimo passo della pipeline.

### Decisioni
- Pagine B6 600 dpi in scala di grigi dalle uscite di `manga page`; se una pagina manca o è più vecchia dei suoi YAML/selezioni, la si rigenera prima o si dà errore con `--no-build`.
- PDF con img2pdf (senza ricompressione) alle dimensioni fisiche B6; CBZ con pagine numerate e `ComicInfo.xml` (titolo, verso di lettura `YesAndRightToLeft` se `rtl`).
- Uscite in `projects/<nome>/build/export/`.

### Modifiche
- `src/manga/export.py`.
- Comando `manga export <progetto> [--pages 1-10] [--format png,pdf,cbz] [--no-build]`.
- Test: ordine delle pagine, dimensioni del PDF, contenuto del CBZ e di `ComicInfo.xml`.

## 12. text-to-yaml: Skill da testo libero a YAML (facoltativo)

Skill Claude Code che converte una sceneggiatura o la descrizione di un personaggio scritte in testo libero nei file YAML validi del progetto.
Si usa in una sessione separata; lo YAML resta l'input ufficiale della pipeline.

### Decisioni
- Si fa con Claude Code in abbonamento tramite una skill, nessuna API a pagamento.
- La skill legge gli schemi da `docs/schema.md` e le schede esistenti, riusa `id` di personaggi/oggetti/luoghi già definiti e propone schede nuove solo se servono.
- Sceglie layout dalla libreria `assets/layouts/` in base al numero e all'importanza delle vignette; lettura giapponese di default.
- Scrive i file, esegue `manga validate` e corregge finché non passa; le scelte interpretative dubbie le elenca all'utente invece di inventarle.

### Modifiche
- `.claude/skills/testo-a-yaml/SKILL.md` con esempi di input e output.
- Test: un esempio di testo in `tests/fixtures/` il cui YAML atteso supera `manga validate`.

## 13. model-security: Sicurezza dei modelli e delle librerie

Riduce i danni che un modello o una libreria compromessi possono fare: l'addestramento gira isolato e ciò che si scarica è bloccato a versioni note.
Il punto 6 separa solo gli ambienti Python: sd-scripts gira ancora con tutti i permessi dell'utente.

### Decisioni
- Isolamento dell'addestramento: sd-scripts gira in un container Docker con accesso alla GPU (NVIDIA Container Toolkit), utente non root, senza rete e senza privilegi aggiuntivi.
- Il container vede solo ciò che serve: checkpoint, immagini e didascalie in sola lettura; in scrittura solo la cartella `build/<elemento>/training/` del progetto. Mai la home, il repo intero o il socket di Docker.
- Senza rete i due tokenizer di SDXL, che sd-scripts scarica al primo avvio, si mettono nell'immagine durante la costruzione (`tokenizer_cache_dir`).
- Librerie di sd-scripts bloccate tutte, anche quelle indirette, con versione e hash; immagine di base indicata con il suo digest.
- `manga lora train` usa il container; senza Docker o senza GPU nel container si ferma e dice cosa manca, non ripiega da solo sull'esecuzione non isolata.
- Modelli: preferire `.safetensors`, che contiene solo dati. I `.pt` possono eseguire codice e lo sha256 garantisce solo che il file sia quello previsto: il rilevatore di volti si converte una volta in ONNX, dentro un container senza rete, e si usa quello dove possibile.
- Nodi custom di ComfyUI: commit bloccati ed elencati nel repo; `manga doctor` avvisa se quelli installati sono diversi, senza modificarli.
- ComfyUI resta fuori dal container: è l'installazione esistente dell'utente (punto 1). È il rischio principale che rimane, e il README lo dice.

### Modifiche
- `docker/sd-scripts/Dockerfile` e `docker/sd-scripts/requirements.lock`; `scripts/setup_sd_scripts.sh` costruisce l'immagine al posto dell'ambiente in `tools/sd-scripts`.
- `src/manga/training/train.py`: avvio nel container e percorsi della configurazione visti dal suo interno.
- `models.yaml`: rilevatore di volti in ONNX (da verificare con FaceDetailer, che oggi carica il `.pt`).
- `custom_nodes.yaml` con URL e commit dei nodi richiesti; `src/manga/doctor.py` controlla nodi, Docker e GPU nel container.
- README: setup di Docker, cosa è isolato e cosa no.
- Test: comando del container (cartelle montate, sola lettura, nessuna rete), percorsi nella configurazione, Docker assente, nodi con commit diverso.
