# Schema dei file YAML

Ogni generazione parte solo da questi file: sono la "memoria" del manga. Si verificano con
`uv run manga validate <progetto>`, che riporta ogni errore come `file:riga: campo: messaggio`.

Regole comuni:
- un campo non previsto è un errore (i refusi non passano in silenzio);
- i tag sono nello stile Danbooru, in inglese: `black hair`, `school uniform`;
- un **id** usa solo minuscole, cifre, `-` e `_`, e coincide con il nome del file
  (`characters/aiko.yaml` → `id: aiko`): diventa anche il trigger della LoRA.

## Struttura di un progetto

```
projects/<nome>/
├── project.yaml          impostazioni del manga
├── characters/<id>.yaml  schede personaggio
├── props/<id>.yaml       schede oggetto
├── locations/<id>.yaml   schede luogo
├── pages/p001.yaml …     storyboard, una pagina per file (in ordine di nome)
├── selections.yaml       scelte delle varianti (versionato)
└── build/                tutto ciò che viene generato (ignorato da git)
```

`uv run manga new <nome>` crea un progetto con file di esempio commentati (il nome segue
le regole degli id: minuscole, cifre, `-` e `_`);
`projects/esempio/` è un progetto completo.

## project.yaml

| Campo | Default | Descrizione |
|---|---|---|
| `title` | obbligatorio | titolo del manga |
| `style` | `bw` | `bw` (bianco e nero con retini); `color` è previsto ma non ancora supportato |
| `reading_direction` | `rtl` | `rtl` giapponese (destra→sinistra) o `ltr` |
| `page.width_mm`, `page.height_mm`, `page.dpi` | `128`, `182`, `600` | formato di stampa (B6 a 600 dpi = 3024×4299 px) |
| `page.margin_mm` | quello del layout (circa 9) | distanza delle vignette dal bordo della pagina |
| `page.border_mm` | `0.5` | spessore del bordo nero delle vignette; `0` = nessuno |
| `screentone` | `1.0` | intensità dei retini, da `0` (grigi originali) a `1` (i grigi medi diventano punti neri su bianco) |
| `checkpoint` | `noobai-xl-1.1` | nome del checkpoint in `models.yaml` |
| `variants` | `4` | varianti generate per ogni vignetta (almeno 1) |
| `auto_review` | `false` | `true`: le skill fanno scartare a Claude le varianti con errori evidenti, in vignette e dataset |
| `fonts.speech`, `.thought`, `.shout`, `.narration` | `ComicNeue-Regular.ttf`, `-Italic`, `-Bold`, `-Regular` | file di font in `assets/fonts/` per tipo di battuta |

```yaml
title: Il club di kendo
reading_direction: rtl
variants: 4
```

## Personaggio: characters/<id>.yaml

| Campo | Default | Descrizione |
|---|---|---|
| `id` | obbligatorio | uguale al nome del file |
| `name` | obbligatorio | nome leggibile |
| `appearance` | obbligatorio, almeno un tag | tratti fissi: capelli, occhi, corporatura, età apparente |
| `outfits` | nessuno | nome dell'outfit → tag degli abiti |
| `marks` | `[]` | segni particolari |
| `negative` | `[]` | tag da evitare sempre |
| `lora` | vuoto | `{name, version, trigger, weight}`; la scrive `manga lora approve`; il file è `models/loras/<name>_v<version>.safetensors`. `version` ≥ 1, `weight` default `1.0` |
| `canonical_image` | vuoto | ritratto canonico scelto, relativo alla cartella del progetto; lo scrive `manga character dataset` |

```yaml
id: aiko
name: Aiko Tanaka
appearance: [1girl, long hair, black hair, ponytail, brown eyes, slim, teenage]
outfits:
  scuola: [school uniform, serafuku, blue neckerchief, pleated skirt]
  kendo: [kendogi, hakama]
marks: [small scar on cheek]
negative: [glasses]
```

## Oggetto: props/<id>.yaml

Come il personaggio, senza `outfits`: `id`, `name`, `appearance`, `marks`, `negative`,
`lora`, `canonical_image`.

```yaml
id: shinai
name: Shinai di Aiko
appearance: [shinai, bamboo sword, red tsuka, white string]
```

## Luogo: locations/<id>.yaml

| Campo | Default | Descrizione |
|---|---|---|
| `id`, `name` | obbligatori | come sopra |
| `tags` | obbligatorio, almeno un tag | descrizione del luogo |
| `references` | `[]` | immagini di riferimento, relative alla cartella del progetto; le vignette usano la prima (IP-Adapter) |

```yaml
id: palestra
name: Palestra della scuola
tags: [indoors, dojo, wooden floor, gymnasium, large windows]
```

## Layout: assets/layouts/<nome>.yaml

Template di pagina condivisi da tutti i progetti. Ogni cella è un poligono (almeno 3 punti)
in coordinate relative alla pagina: `x` da sinistra, `y` dall'alto, da 0 a 1. I bordi
obliqui sono ammessi. Le celle sono elencate **in ordine di lettura**: nella pagina,
`cell: 1` è la prima da leggere. Il formato di ogni vignetta è il riquadro che contiene
la cella, riportato alla dimensione della pagina.

Layout disponibili: `splash`, `2-orizzontali`, `3-orizzontali`, `4-standard`,
`grande+2-piccole`, `5-dinamico` (con un bordo obliquo). I template sono scritti in
ordine di lettura `rtl`: con più colonne la prima cella è quella a destra. In un progetto
con `reading_direction: ltr` le pagine vengono specchiate in orizzontale (x → 1 − x) al
momento dell'impaginazione, così `cell: 1` diventa la cella in alto a sinistra.

Margini di circa 9 mm su ogni lato; spazio tra le vignette 0,02 in larghezza e 0,014 in
altezza, circa 2,6 mm in entrambe le direzioni su B6. Con `page.margin_mm` in `project.yaml` le celle si
allargano o si stringono fino a quel margine, e lo spazio tra le vignette cambia in proporzione.

```yaml
cells:
  - polygon: [[0.07, 0.05], [0.93, 0.05], [0.93, 0.493], [0.07, 0.493]]
  - polygon: [[0.07, 0.507], [0.93, 0.507], [0.93, 0.95], [0.07, 0.95]]
```

## Pagina: pages/pNNN.yaml

| Campo | Default | Descrizione |
|---|---|---|
| `layout` | obbligatorio | nome di un file in `assets/layouts/` |
| `panels` | obbligatorio | una vignetta per ogni cella del layout, né più né meno |

Vignetta:

| Campo | Default | Descrizione |
|---|---|---|
| `cell` | obbligatorio | numero della cella del layout, da 1 in ordine di lettura |
| `shot` | obbligatorio | `close-up`, `medium`, `wide`, `full-body`, `over-shoulder` |
| `angle` | `eye-level` | `eye-level`, `from-above`, `from-below`, `dutch` |
| `characters` | `[]` | personaggi presenti (vedi sotto) |
| `props` | `[]` | id di oggetti; con più personaggi, chi li tiene si scrive nella sua `pose` |
| `location` | nessuno | id di un luogo |
| `prompt_extra`, `negative_extra` | `""` | tag aggiunti al prompt positivo / negativo |
| `seed` | derivato | intero ≥ 0; è quello della prima variante, le altre usano i successivi; se manca si ricava da progetto, pagina e vignetta |
| `focus` | `[0.5, 0.5]` | punto dell'immagine (x da sinistra, y dall'alto, da 0 a 1) da tenere al centro nel ritaglio |
| `screentone` | `true` | `false`: la vignetta conserva i suoi grigi, senza retini |
| `dialogues` | `[]` | battute, nell'ordine in cui si leggono (vedi sotto) |

Personaggio nella vignetta:

| Campo | Default | Descrizione |
|---|---|---|
| `id` | obbligatorio | id del personaggio |
| `outfit` | — | **obbligatorio se la scheda ha outfit**, vietato se non ne ha |
| `expression` | nessuna | es. `smile`, `surprised` |
| `pose` | nessuna | nome di una posa della libreria (`assets/poses/`, es. `camminata`) o testo libero |
| `position` | `center` | `left`, `center`, `right`: ordine dei personaggi da sinistra, usato anche per trovare il volto di chi parla; con uno solo, conta se `pose` è della libreria e la cella non è verticale |

Battuta:

| Campo | Default | Descrizione |
|---|---|---|
| `speaker` | — | id di un personaggio del progetto (anche fuori campo); obbligatorio tranne per `narration` |
| `type` | `speech` | `speech`, `thought`, `shout`, `narration` |
| `text` | obbligatorio | testo della battuta; tra virgolette se contiene caratteri speciali YAML (`:` o ` #` ovunque, `,` in una riga `{...}`) |
| `anchor` | automatico | posto del balloon nella cella, anche sopra un volto: `top-left`, `top`, `top-right`, `left`, `center`, `right`, `bottom-left`, `bottom`, `bottom-right` |

```yaml
layout: grande+2-piccole
panels:
  - cell: 1
    shot: wide
    angle: from-above
    location: palestra
    characters:
      - id: aiko
        outfit: kendo
        pose: kendo stance
        position: right
    props: [shinai]
    dialogues:
      - type: narration
        text: Ogni mattina, prima delle lezioni...
  - cell: 2
    shot: close-up
    characters:
      - {id: aiko, outfit: kendo, expression: determined}
    dialogues:
      - {speaker: aiko, type: shout, text: Men!}
  # … una vignetta per ciascuna cella del layout
```

## Scelte: selections.yaml

Lo scrivono `manga review` e `manga select`: non serve modificarlo a mano, e i commenti aggiunti
vanno persi. Per ogni elemento (il percorso della sua cartella in `build/`):

| Campo | Default | Descrizione |
|---|---|---|
| `chosen` | `[]` | varianti scelte: una sola, tranne per i `dataset` e le prove delle LoRA |
| `chosen[].file` | obbligatorio | immagine, relativa alla cartella del progetto |
| `chosen[].seed`, `chosen[].key` | obbligatori | seed e chiave di cache, per ritrovarla o rigenerarla |
| `chosen[].date` | obbligatorio | quando è stata scelta |
| `note` | `""` | nota dell'utente |

```yaml
panels/p001/1:
  chosen:
  - file: build/panels/p001/1/3f0c….png
    seed: 2874113
    key: 3f0c…
    date: '2026-12-22T10:15:00+01:00'
  note: gli occhi vanno bene, le mani da ritoccare
```

## Scarti: review.json

File facoltativo accanto alle varianti di un elemento, scritto da `manga autoreview write`: nome
dell'immagine → esito dell'auto-review.

| Campo | Default | Descrizione |
|---|---|---|
| `discarded` | obbligatorio | `true` se e solo se almeno un controllo è `false` |
| `reason` | `""` | motivo mostrato nella pagina; obbligatorio se scartata |
| `checks` | obbligatorio | i cinque controlli, `false` = errore evidente |
| `checks.traits` | obbligatorio | capelli, occhi, abiti e segni particolari come nelle schede |
| `checks.anatomy` | obbligatorio | mani e arti |
| `checks.characters` | obbligatorio | nessun personaggio mancante o in più |
| `checks.color` | obbligatorio | niente colore nelle vignette `bw`; sempre `true` nei dataset, che sono a colori |
| `checks.text` | obbligatorio | niente scritte o filigrane |

```json
{
  "3f0c….png": {
    "discarded": true,
    "reason": "mano con sei dita",
    "checks": {"traits": true, "anatomy": false, "characters": true, "color": true, "text": true}
  }
}
```

## Controlli tra file

`manga validate` verifica anche che:
- l'`id` di ogni scheda coincida con il nome del file;
- il `layout` di ogni pagina esista e ogni sua cella abbia esattamente una vignetta;
- personaggi, outfit, oggetti, luoghi e `speaker` citati nelle pagine esistano.

I riferimenti di una pagina si controllano dopo che la pagina stessa è valida: corretti
gli errori di schema, `validate` può segnalarne altri.
