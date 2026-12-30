---
name: auto-review
description: Guarda le varianti generate di una pagina o di un dataset del manga e scarta quelle con errori evidenti, scrivendo il motivo. Da usare quando `auto_review` è true in project.yaml o quando l'utente chiede di controllare le immagini (es. "auto-review", "controlla le varianti", "scarta quelle venute male").
---

# Auto-review

Scarta le immagini con errori evidenti. La scelta finale è dell'utente, che vede anche le scartate: non
scegliere varianti e non cancellare file. I comandi si lanciano dalla radice del repo.

## 1. Riepilogo

`uv run manga autoreview prepare <progetto> <pagina>` (es. `p001`), oppure `<cartella>/<id>/dataset` al posto
della pagina, con `<cartella>` = `characters` o `props`. Per ogni elemento stampa:

- `expected`: ciò che si deve vedere. `canonical_image`, se c'è, è il ritratto di riferimento: guardalo per primo.
  Vale per volto, capelli e corporatura, non per gli abiti: quelli attesi sono in `outfit` nelle vignette e nel
  `prompt` di ogni immagine nei dataset. `position` serve solo a distinguere più personaggi tra loro, da sinistra.
- `variants`: le immagini ancora da controllare, con `n` (il numero nella pagina di scelta), `file` (il nome da usare
  negli esiti) e `path`. Nei dataset `prompt` dice abito, espressione e inquadratura di quella immagine.

`[]` vuol dire che non c'è più nulla da controllare.

## 2. Controlli

Apri ogni immagine con lo strumento di lettura dei file, una per una, e rispondi a tutti i controlli: `true` = va
bene, `false` = errore evidente.

| Controllo | `false` se |
|---|---|
| `traits` | capelli, occhi, abiti o segni particolari diversi da quelli attesi; anche l'aspetto degli oggetti |
| `anatomy` | dita, mani o arti in più, mancanti o deformi |
| `characters` | manca un personaggio atteso o ce n'è uno in più, anche sullo sfondo |
| `color` | `style` è `bw` e c'è del colore; con `style: color` è sempre `true` |
| `text` | scritte, balloon, firme o filigrane; non i segni previsti dalla scheda, come una scritta su un oggetto |

Scarta solo ciò che si vede subito. Non è un errore:
- ciò che l'inquadratura non mostra: un segno coperto, le scarpe in un `close-up`;
- il colore di capelli, occhi e abiti in una vignetta `bw`, dove si giudica solo se il tono è chiaro o scuro;
- ciò che chiedono `prompt_extra`, `location` o `pose`: una folla, un'insegna, un effetto sonoro;
- un'espressione, una posa, una posizione o uno stile che non ti convincono: li giudica l'utente.

Nel dubbio non scartare.

## 3. Esiti

Per ogni elemento, con tutte le immagini guardate:

```bash
uv run manga autoreview write <progetto> <elemento> <<'JSON'
{
  "<file>": {
    "discarded": true,
    "reason": "mano destra con sei dita",
    "checks": {"traits": true, "anatomy": false, "characters": true, "color": true, "text": true}
  },
  "<altro file>": {
    "discarded": false,
    "checks": {"traits": true, "anatomy": true, "characters": true, "color": true, "text": true}
  }
}
JSON
```

`discarded` è `true` se e solo se un controllo è `false`. `reason` è in italiano, breve e preciso: cosa e dove. In un
dataset salva ogni 10 immagini circa: se ti interrompi, `prepare` riparte da quelle mancanti.

## 4. Riepilogo per l'utente

Di' quante immagini hai scartato per elemento e perché, con il numero `n`. Se sono scartate tutte (`scartate 4 di 4`),
proponi di rigenerare la vignetta, con "Rigenera" nella pagina di scelta o correggendo lo storyboard, ma non farlo
senza conferma. In un dataset servono almeno 15 immagini buone (10 per un oggetto): se non bastano, dillo.
Le immagini fatte con un canonico o una scheda precedenti restano nella cartella ma non contano: se il totale dato da
`write` supera 40 (20 per un oggetto), avvisa che alcune sono vecchie e che il numero di quelle buone non è affidabile.
