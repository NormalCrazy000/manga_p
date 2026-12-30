# prima-prova: Setup del computer e prima prova di un manga

Porta questo computer da zero a un manga breve finito (2 personaggi, 2 pagine), esportato in PNG, PDF e CBZ.
Serve anche a verificare ciò che finora non si è potuto provare: addestramento sulla GPU e volti rifiniti con il rilevatore ONNX.

## [x] 1. setup-gpu: Driver NVIDIA e GPU nei container

Fa funzionare la RTX 4080 SUPER sia sul computer sia nei container Docker.
Verificare il driver attivo prima di intervenire, anche alla ripresa dopo il riavvio.

### Decisions
- Eseguire la procedura locale dalla radice del repository. Se emerge un bug, fermarsi e segnalarlo per una correzione separata con Forge.
- Attendere le azioni e le approvazioni richieste all'utente. Solo dopo la verifica finale, `forge-plan` registra nel commit
  la spunta in `plan/prima-prova.md`. Escludere dal commit dati locali, configurazioni della macchina e artefatti generati.
- I comandi con `sudo` e il riavvio li esegue l'utente; Codex li prepara uno alla volta e controlla il risultato.
- Driver: quello consigliato da `ubuntu-drivers devices`. Verificare che Secure Boot sia ancora disattivato.
- NVIDIA Container Toolkit dal repository apt ufficiale di NVIDIA, seguendo la guida collegata nel README (passo 5).
- Docker e l'immagine `manga-sd-scripts:0.13.1` ci sono già: l'immagine si ricostruisce solo se manca.
- Riavviare Docker ferma i container accesi: prima si guarda `docker ps` e si chiede conferma.

### Changes
- Controllare `nvidia-smi` e `ubuntu-drivers devices`. Se serve il driver, far eseguire all'utente `sudo ubuntu-drivers install`.
  Dopo il riavvio riprendere dallo stesso punto e verificare che `nvidia-smi` mostri la GPU.
- Se necessario, installare il toolkit e configurare Docker con `sudo nvidia-ctk runtime configure --runtime=docker`.
  Prima di `sudo systemctl restart docker`, mostrare `docker ps` e attendere conferma.
- Solo se l'immagine manca: `bash scripts/setup_sd_scripts.sh`.
- **Verifica finale.** `uv run manga doctor` dà `OK` a: modulo kernel nvidia, nvidia-smi, VRAM, torch CUDA (ambiente ComfyUI), sd-scripts (container).
  Gli altri controlli possono ancora fallire.

## [ ] 2. setup-comfyui: Modelli e nodi di ComfyUI

Scarica i modelli e installa i nodi custom alle versioni bloccate, fino alla prima immagine generata.
Richiede la GPU già funzionante (`nvidia-smi` mostra la scheda).

### Decisions
- Eseguire la procedura locale dalla radice del repository. Se emerge un bug, fermarsi e segnalarlo per una correzione separata con Forge.
- Attendere le azioni e le approvazioni richieste all'utente. Solo dopo la verifica finale, `forge-plan` registra nel commit
  la spunta in `plan/prima-prova.md`. Escludere dal commit dati locali, configurazioni della macchina e artefatti generati.
- Si usa la ComfyUI già installata in `~/Documents/ComfyUI`, con il suo `.venv`: non si reinstalla e non si aggiorna.
- I nodi si installano con git ai commit di `custom_nodes.yaml`, con i comandi stampati da `manga doctor`, mai da ComfyUI-Manager.
- Le librerie si installano nel `.venv` di ComfyUI con il comando del README (passo 7). Se cambiano la versione di torch ci si ferma.
- I modelli pesano circa 15 GB: prima si controlla che ce ne siano almeno 30 liberi.

### Changes
- `uv run manga models download`, in background. Scrive anche `extra_model_paths.yaml` nella cartella di ComfyUI.
- `uv run manga doctor`, poi i comandi `git clone … && git … checkout …` che stampa per i nodi mancanti.
- Librerie dei nodi e `onnxruntime` (README, passo 7).
- Attendere il completamento del download e verificare che i modelli siano disponibili.
- Avvio di ComfyUI in un terminale a parte: `cd ~/Documents/ComfyUI && .venv/bin/python main.py`. Nei messaggi di avvio nessun nodo
  deve risultare `IMPORT FAILED`.
- **Verifica finale.** Con ComfyUI avviata `uv run manga doctor --smoke` dà tutto `OK` e `build/smoke.png` è un'immagine sensata, guardata dall'utente.

## [ ] 3. storia-di-prova: Dal testo allo storyboard

Converte la scena scritta dall'utente nei file YAML del progetto, senza generare immagini.
Non servono né GPU né ComfyUI.

### Decisions
- Eseguire la procedura locale dalla radice del repository. Se emerge un bug, fermarsi e segnalarlo per una correzione separata con Forge.
- Attendere le azioni e le approvazioni richieste all'utente. Solo dopo la verifica finale, `forge-plan` registra nel commit
  la spunta in `plan/prima-prova.md`. Escludere dal commit dati locali, configurazioni della macchina e artefatti generati.
- La storia la scrive l'utente in testo libero: 2 personaggi, 2 pagine, circa 6-10 vignette, almeno una con i due personaggi insieme e
  almeno una a figura intera o in campo largo con un personaggio (`full-body` o `wide`), dove i volti vengono rifiniti.
- Di ogni personaggio il testo dice capelli, occhi, età apparente, corporatura e abiti; un solo abito a testa rende la prova più semplice.
- Il progetto resta solo in locale: `projects/<nome>/` si aggiunge a `.git/info/exclude`, non a `.gitignore`, così il nome non finisce nel
  repo. Non essendo su GitHub, la copia di sicurezza di YAML e `selections.yaml` è a carico dell'utente.
- `auto_review: true` in `project.yaml`: usare la skill `auto-review` di Codex per scartare le varianti con errori evidenti.
  Informare l'utente che le immagini esaminate vengono condivise con il servizio che esegue la revisione, anche se escluse da Git.
- Il resto di `project.yaml` resta ai valori predefiniti: B6, bianco e nero, lettura giapponese, 4 varianti.

### Changes
- Chiedere all'utente il nome del progetto e il testo.
- Aggiungere `/projects/<nome>/` a `.git/info/exclude` e verificare con `git check-ignore projects/<nome>/project.yaml`.
  Creare il progetto con `uv run manga new <nome>` solo se manca. Alla ripresa conservare le scelte già approvate.
- Skill `testo-a-yaml` sul testo: le schede nuove e le scelte dubbie le approva l'utente.
- **Verifica finale.** `uv run manga validate <nome>` dà `OK` con 2 personaggi e 2 pagine, l'utente ha approvato schede e pagine, e `git status` non mostra il
  progetto.

## [ ] 4. personaggi-di-prova: Ritratti e LoRA dei due personaggi

Crea ritratto, dataset e LoRA di entrambi i personaggi, così restano uguali in tutte le vignette.
È la prima prova dell'addestramento nel container con la GPU. Richiede `manga doctor` tutto `OK` e il progetto con le schede approvate.

### Decisions
- Eseguire la procedura locale dalla radice del repository. Se emerge un bug, fermarsi e segnalarlo per una correzione separata con Forge.
- Attendere le azioni e le approvazioni richieste all'utente. Solo dopo la verifica finale, `forge-plan` registra nel commit
  la spunta in `plan/prima-prova.md`. Escludere dal commit dati locali, configurazioni della macchina e artefatti generati.
- Una LoRA per ognuno dei due personaggi; gli oggetti si descrivono solo con i tag.
- Si completa tutto il primo personaggio prima di iniziare il secondo: se l'addestramento non funziona, si scopre con metà del lavoro.
- Le immagini le sceglie sempre l'utente. L'auto-review è attiva: la skill `auto-review` scarta solo gli errori evidenti nei dataset.
- Parametri di addestramento predefiniti, senza `--config`.
- Prima di addestrare si chiude ComfyUI e si controlla con `nvidia-smi` che nessun altro programma, per esempio ollama, occupi la GPU.
- Usare il progetto locale approvato dall'utente come `<nome>`. Se ambiguo, chiedere il nome. Verificare con
  `git check-ignore projects/<nome>/project.yaml` che il progetto sia escluso da Git prima di scrivere.

### Changes
- Ripetere la sequenza seguente per ciascun personaggio, usando il suo identificativo come `<id>`.
- Skill `nuovo-personaggio`, dalla scheda esistente: ritratto canonico, poi dataset con almeno 15 immagini scelte.
- `uv run manga lora caption <nome> <id>`.
- ComfyUI chiusa: `uv run manga lora train <nome> <id>`, in background. Annotare durata e memoria usata.
- ComfyUI riavviata: `uv run manga lora test <nome> <id>`, poi `uv run manga review <nome> --target characters/<id>/lora`.
- Se l'aspetto è quello del canonico, l'utente approva: `uv run manga lora approve <nome> <id> <versione>`. Altrimenti si rivedono le
  immagini scelte e si addestra una nuova versione, una volta sola prima di fermarsi a capire il motivo.
- **Verifica finale.** Entrambe le schede hanno `lora` e `canonical_image`, e `uv run manga validate <nome>` dà `OK`.

## [ ] 5. pagine-di-prova: Vignette, pagine ed esportazione

Genera le vignette delle 2 pagine, le impagina con i balloon ed esporta il manga.
È la prima prova di FaceDetailer con il rilevatore ONNX. Richiede ComfyUI avviata e le LoRA dei due personaggi approvate.

### Decisions
- Eseguire la procedura locale dalla radice del repository. Se emerge un bug, fermarsi e segnalarlo per una correzione separata con Forge.
- Attendere le azioni e le approvazioni richieste all'utente. Solo dopo la verifica finale, `forge-plan` registra nel commit
  la spunta in `plan/prima-prova.md`. Escludere dal commit dati locali, configurazioni della macchina e artefatti generati.
- Prima tutta la pagina 1, poi la 2: ciò che si impara sulla prima si corregge nello storyboard della seconda.
- 4 varianti per vignetta. L'auto-review scarta gli errori evidenti, la scelta è dell'utente.
- Se una vignetta non riesce si usa "Rigenera" una volta, poi si corregge la sua descrizione con l'accordo dell'utente.
- Una vignetta con i due personaggi insieme può restare imperfetta: si annota il limite e si va avanti.
- Usare il progetto locale approvato dall'utente come `<nome>`. Se ambiguo, chiedere il nome. Verificare con
  `git check-ignore projects/<nome>/project.yaml` che il progetto sia escluso da Git prima di scrivere.

### Changes
- Per ogni pagina, prima `p001` e poi `p002`, usare la skill `genera-pagina` e completare i controlli e l’impaginazione prima di passare alla successiva.
- Nella prima vignetta `wide` o `full-body` con un personaggio, controllare che il volto sia rifinito e che ComfyUI non segnali errori.
- `uv run manga page <nome> p001` e `p002`: guardare ritagli, retini, balloon e ogni `AVVISO`, e correggere con `focus` o `anchor`.
- `uv run manga export <nome>`.
- **Verifica finale.** In `projects/<nome>/build/export/` ci sono `png/`, il PDF e il CBZ, e l'utente li ha aperti e controllati.
- Includere nella verifica finale un riepilogo in chat con cosa ha funzionato, tempi, limiti visti e i problemi da correggere con forge, in ordine d'importanza.
