---
name: nuovo-personaggio
description: Crea un personaggio o un oggetto ricorrente del manga, dalla scheda YAML al ritratto canonico e al dataset per la LoRA. Da usare quando l'utente vuole aggiungere un personaggio o un oggetto (es. "nuovo personaggio", "creiamo Aiko", "aggiungi un oggetto").
---

# Nuovo personaggio

Guida l'utente dalla scheda al dataset. I comandi si lanciano dalla radice del repo. Le scelte delle
immagini sono sempre dell'utente: non sceglierle al suo posto.

Nei comandi, `<cartella>` è `characters` per un personaggio e `props` per un oggetto.

## 1. Scheda

1. Chiedi il progetto, se non è chiaro (`ls projects/`; se non esiste: `uv run manga new <progetto>`).
2. Leggi in `docs/schema.md` la sezione "Personaggio" o "Oggetto". Dalla descrizione dell'utente scrivi
   `projects/<progetto>/<cartella>/<id>.yaml`: tag Danbooru in inglese, solo i tratti fissi in
   `appearance`, gli abiti in `outfits`. L'id non deve essere già usato in `characters/` o `props/`.
   Se la scheda esiste già, usala; modificala solo se l'utente lo chiede.
3. Chiedi ciò che manca e conta per l'aspetto (capelli, occhi, età apparente, corporatura, abiti) invece
   di inventarlo. Mostra la scheda e aspetta la conferma: cambiarla dopo obbliga a rigenerare.
4. `uv run manga validate <progetto>`: correggi gli errori della scheda; quelli di altri file segnalali
   soltanto, non bloccano i passi seguenti.

## 2. Ritratto canonico

1. `uv run manga character candidates <progetto> <id>` genera 12 candidati. Lancialo in background: può
   durare diversi minuti. Se ComfyUI non risponde, chiedi all'utente di avviarla; per gli altri problemi
   usa `uv run manga doctor`.
2. Apri la scelta (vedi "Review") con target `<cartella>/<id>/candidates`: l'utente ne sceglie uno.
   Se nessuno va bene, "Rigenera" nella pagina ne aggiunge altri; se è sbagliata la descrizione,
   correggi la scheda e ripeti il comando.

## 3. Dataset

1. `uv run manga character dataset <progetto> <id>`, in background: scrive il canonico nella scheda e
   genera 40 immagini (20 per un oggetto). Se `project.yaml` ha `auto_review: true`, poi usa la skill
   `/auto-review` sul dataset.
2. Apri la scelta con target `<cartella>/<id>/dataset`: l'utente tiene solo le immagini in cui tratti
   e proporzioni sono quelli del canonico, almeno 15 (10 per un oggetto). Gli abiti devono essere quelli
   di uno degli outfit della scheda, non per forza quello del canonico: nel dataset si alternano.
3. Ripeti `uv run manga character dataset <progetto> <id>`: non rigenera nulla e copia le scelte in
   `projects/<progetto>/build/<cartella>/<id>/selected/`. Se sono troppo poche lo dice: torna al passo 2.

Alla fine riepiloga scheda, canonico e numero di immagini scelte. Ricorda di versionare la scheda e
`selections.yaml`, senza fare commit da solo. Il passo successivo è la LoRA: vedi "LoRA" nel `README.md`.

## Review

`uv run manga review <progetto> --target <target>` resta attivo finché non viene chiuso: lancialo in
background, dai all'utente l'indirizzo che stampa e aspetta che dica di aver finito, poi fermalo.
Se l'utente preferisce dire i numeri in chat: `uv run manga select <progetto> <target> <n>` (più numeri
per il dataset; ogni volta tutti, perché sostituiscono la scelta precedente).
