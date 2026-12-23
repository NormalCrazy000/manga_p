---
name: genera-pagina
description: Genera le vignette di una pagina del manga dallo storyboard YAML e guida la scelta delle varianti. Da usare quando l'utente vuole le immagini di una pagina (es. "genera pagina", "fai la pagina 2", "rifai la vignetta 3").
---

# Genera pagina

Porta una pagina dallo storyboard alle varianti scelte. I comandi si lanciano dalla radice del repo. La
scelta delle immagini è sempre dell'utente: non sceglierle al suo posto.

## 1. Validazione

1. Chiedi progetto e pagina, se non sono chiari (`ls projects/`, `ls projects/<progetto>/pages/`).
2. `uv run manga validate <progetto>`: se ci sono errori mostrali e proponi la correzione; non cambiare lo
   storyboard senza conferma. Gli errori di qualunque file bloccano la generazione.
3. Leggi la pagina e le schede che usa. Avvisa se un personaggio o un oggetto non ha `lora` nella scheda: il
   suo aspetto cambierà da una vignetta all'altra. Chiedi se procedere o fare prima la LoRA (skill
   `/nuovo-personaggio`, poi "LoRA" nel `README.md`).

## 2. Generazione

`uv run manga render <progetto> <pagina>`, in background: può durare diversi minuti. Salta le vignette già
scelte; per rifarne una sola aggiungi `--panel <cella>`. Se ComfyUI non risponde, chiedi all'utente di
avviarla; per gli altri problemi usa `uv run manga doctor`. Un comando interrotto riparte da dove era arrivato.

Se `project.yaml` ha `auto_review: true`, prima della scelta usa la skill `/auto-review` sulla pagina.

## 3. Scelta

`uv run manga review <progetto> --target panels/<pagina>` resta attivo finché non viene chiuso: lancialo in
background, dai all'utente l'indirizzo che stampa e aspetta che dica di aver finito, poi fermalo. Se
preferisce dire i numeri in chat: `uv run manga select <progetto> panels/<pagina>/<cella> <n>`.

Se nessuna variante va bene, "Rigenera" nella pagina ne aggiunge altre. Con `auto_review: true` chiedi
all'utente di avvisarti quando l'ha usato: ripeti `/auto-review`, che guarda solo le nuove, poi digli di salvare le note
scritte (ricaricando si perdono) e di ricaricare la pagina per vedere gli scarti. Se è sbagliata la descrizione, concorda
la modifica della vignetta (`pose`, `expression`, `prompt_extra`, `negative_extra`) e ripeti il passo 2 con `--panel`.

## 4. Riepilogo

Leggi `projects/<progetto>/selections.yaml` e di' quali vignette della pagina sono scelte e quali mancano, e
quali personaggi o oggetti sono ancora senza LoRA. Ricorda di versionare la pagina e `selections.yaml`, senza
fare commit da solo.
