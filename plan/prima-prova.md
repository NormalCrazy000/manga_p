# prima-prova: Setup del computer e prima prova di un manga

Porta questo computer da zero a un manga breve finito (2 personaggi, 2 pagine), esportato in PNG, PDF e CBZ.
Serve anche a verificare ciò che finora non si è potuto provare: addestramento sulla GPU e volti rifiniti con il rilevatore ONNX.

I punti sono passi da eseguire, non codice da scrivere: ognuno si incolla in una sessione nuova di Claude Code aperta nel repo, **senza**
forge. Se un passo scopre un errore nel codice ci si ferma e lo si corregge a parte con forge, poi si riprende dallo stesso punto.

## 1. setup-gpu: Driver NVIDIA e GPU nei container

Fa funzionare la RTX 4080 SUPER sia sul computer sia nei container Docker.
Oggi è attivo il driver libero `nouveau`, con cui CUDA non funziona.

### Decisioni
- I comandi con `sudo` e il riavvio li esegue l'utente; Claude li prepara uno alla volta e controlla il risultato.
- Driver: quello consigliato da `ubuntu-drivers devices` (oggi `nvidia-driver-620-open`). Secure Boot è disattivato: niente chiave MOK.
- NVIDIA Container Toolkit dal repository apt ufficiale di NVIDIA, seguendo la guida collegata nel README (passo 5).
- Docker e l'immagine `manga-sd-scripts:0.13.1` ci sono già: l'immagine si ricostruisce solo se manca.
- Riavviare Docker ferma i container accesi: prima si guarda `docker ps` e si chiede conferma.

### Passi
- `sudo ubuntu-drivers install`, riavvio, poi `nvidia-smi` deve mostrare la GPU.
- Installazione del toolkit, `sudo nvidia-ctk runtime configure --runtime=docker`, `sudo systemctl restart docker`.
- Solo se l'immagine manca: `bash scripts/setup_sd_scripts.sh`.

### Finito quando
- `uv run manga doctor` dà `OK` a: modulo kernel nvidia, nvidia-smi, VRAM, torch CUDA (ambiente ComfyUI), sd-scripts (container).
  Gli altri controlli possono ancora fallire.

## 2. setup-comfyui: Modelli e nodi di ComfyUI

Scarica i modelli e installa i nodi custom alle versioni bloccate, fino alla prima immagine generata.
Richiede la GPU già funzionante (`nvidia-smi` mostra la scheda).

### Decisioni
- Si usa la ComfyUI già installata in `~/Documents/ComfyUI`, con il suo `.venv`: non si reinstalla e non si aggiorna.
- I nodi si installano con git ai commit di `custom_nodes.yaml`, con i comandi stampati da `manga doctor`, mai da ComfyUI-Manager.
- Le librerie si installano nel `.venv` di ComfyUI con il comando del README (passo 7). Se cambiano la versione di torch ci si ferma.
- I modelli pesano circa 15 GB: prima si controlla che ce ne siano almeno 30 liberi.

### Passi
- `uv run manga models download`, in background. Scrive anche `extra_model_paths.yaml` nella cartella di ComfyUI.
- `uv run manga doctor`, poi i comandi `git clone … && git … checkout …` che stampa per i nodi mancanti.
- Librerie dei nodi e `onnxruntime` (README, passo 7).
- Avvio di ComfyUI in un terminale a parte: `cd ~/Documents/ComfyUI && .venv/bin/python main.py`. Nei messaggi di avvio nessun nodo
  deve risultare `IMPORT FAILED`.

### Finito quando
- Con ComfyUI avviata `uv run manga doctor --smoke` dà tutto `OK` e `build/smoke.png` è un'immagine sensata, guardata dall'utente.

## 3. storia-di-prova: Dal testo allo storyboard

Converte la scena scritta dall'utente nei file YAML del progetto, senza generare immagini.
Non servono né GPU né ComfyUI.

### Decisioni
- La storia la scrive l'utente in testo libero: 2 personaggi, 2 pagine, circa 6-10 vignette, almeno una con i due personaggi insieme e
  almeno una a figura intera o in campo largo con un personaggio (`full-body` o `wide`), dove i volti vengono rifiniti.
- Di ogni personaggio il testo dice capelli, occhi, età apparente, corporatura e abiti; un solo abito a testa rende la prova più semplice.
- Il progetto resta solo in locale: `projects/<nome>/` si aggiunge a `.git/info/exclude`, non a `.gitignore`, così il nome non finisce nel
  repo. Non essendo su GitHub, la copia di sicurezza di YAML e `selections.yaml` è a carico dell'utente.
- `auto_review: true` in `project.yaml`: le immagini generate verranno inviate ad Anthropic per scartare quelle con errori evidenti.
- Il resto di `project.yaml` resta ai valori predefiniti: B6, bianco e nero, lettura giapponese, 4 varianti.

### Passi
- Chiedere all'utente il nome del progetto e il testo.
- Aggiungere la cartella a `.git/info/exclude` prima di crearla, poi `uv run manga new <nome>`.
- Skill `/testo-a-yaml` sul testo: le schede nuove e le scelte dubbie le approva l'utente.

### Finito quando
- `uv run manga validate <nome>` dà `OK` con 2 personaggi e 2 pagine, l'utente ha approvato schede e pagine, e `git status` non mostra il
  progetto.

## 4. personaggi-di-prova: Ritratti e LoRA dei due personaggi

Crea ritratto, dataset e LoRA di entrambi i personaggi, così restano uguali in tutte le vignette.
È la prima prova dell'addestramento nel container con la GPU. Richiede `manga doctor` tutto `OK` e il progetto con le schede approvate.

### Decisioni
- Una LoRA per ognuno dei due personaggi; gli oggetti si descrivono solo con i tag.
- Si completa tutto il primo personaggio prima di iniziare il secondo: se l'addestramento non funziona, si scopre con metà del lavoro.
- Le immagini le sceglie sempre l'utente. L'auto-review è attiva: Claude scarta solo gli errori evidenti nei dataset.
- Parametri di addestramento predefiniti, senza `--config`.
- Prima di addestrare si chiude ComfyUI e si controlla con `nvidia-smi` che nessun altro programma, per esempio ollama, occupi la GPU.

### Passi, per ogni personaggio
- Skill `/nuovo-personaggio`, dalla scheda esistente: ritratto canonico, poi dataset con almeno 15 immagini scelte.
- `uv run manga lora caption <nome> <id>`.
- ComfyUI chiusa: `uv run manga lora train <nome> <id>`, in background. Annotare durata e memoria usata.
- ComfyUI riavviata: `uv run manga lora test <nome> <id>`, poi `uv run manga review <nome> --target characters/<id>/lora`.
- Se l'aspetto è quello del canonico, l'utente approva: `uv run manga lora approve <nome> <id> <versione>`. Altrimenti si rivedono le
  immagini scelte e si addestra una nuova versione, una volta sola prima di fermarsi a capire il motivo.

### Finito quando
- Entrambe le schede hanno `lora` e `canonical_image`, e `uv run manga validate <nome>` dà `OK`.

## 5. pagine-di-prova: Vignette, pagine ed esportazione

Genera le vignette delle 2 pagine, le impagina con i balloon ed esporta il manga.
È la prima prova di FaceDetailer con il rilevatore ONNX. Richiede ComfyUI avviata e le LoRA dei due personaggi approvate.

### Decisioni
- Prima tutta la pagina 1, poi la 2: ciò che si impara sulla prima si corregge nello storyboard della seconda.
- 4 varianti per vignetta. L'auto-review scarta gli errori evidenti, la scelta è dell'utente.
- Se una vignetta non riesce si usa "Rigenera" una volta, poi si corregge la sua descrizione con l'accordo dell'utente.
- Una vignetta con i due personaggi insieme può restare imperfetta: si annota il limite e si va avanti.

### Passi
- Skill `/genera-pagina` su `p001`, poi su `p002`.
- Nella prima vignetta `wide` o `full-body` con un personaggio, controllare che il volto sia rifinito e che ComfyUI non segnali errori.
- `uv run manga page <nome> p001` e `p002`: guardare ritagli, retini, balloon e ogni `AVVISO`, e correggere con `focus` o `anchor`.
- `uv run manga export <nome>`.

### Finito quando
- In `projects/<nome>/build/export/` ci sono `png/`, il PDF e il CBZ, e l'utente li ha aperti e controllati.
- C'è un riepilogo in chat: cosa ha funzionato, tempi, limiti visti e i problemi da correggere con forge, in ordine d'importanza.
