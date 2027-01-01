# qualita-vignette: Qualità delle vignette e affidabilità della generazione

Migliorare le scene, la revisione e l’impaginazione a partire dai problemi osservati nelle due pagine di «Ultimo treno».
Lavorare in locale con gli strumenti esistenti, senza nuovi modelli, conservando le scelte manuali e gli originali.

## [ ] 1. pose-regionali: Guidare due personaggi nella stessa vignetta

Priorità critica. Nella scena sulla panchina due varianti su quattro hanno perso Nina e nelle altre i corpi si sovrappongono.
Consentire di guidare ogni figura con uno scheletro OpenPose e descriverne contemporaneamente gesto e orientamento.

### Decisions
- Riutilizzare ControlNet, le maschere a fasce, gli hook LoRA regionali e la libreria in `assets/poses/`. Nessun nuovo modello, nodo o addestramento.
- Aggiungere `pose_guide` facoltativo per personaggio in `pages/*.yaml`, identificativo di una posa della libreria. Con guida esplicita, `pose` è testo facoltativo. Se coincide con la guida, omettere il nome dal prompt. Rifiutare nomi di guida inesistenti o una seconda posa di libreria in conflitto, indicando pagina, cella e personaggio.
- Senza `pose_guide` conservare l’interpretazione attuale di `pose`, sia testo sia nome di posa. Nessuna deduzione automatica da testo libero. Con guide parziali mantenere le fasce di tutti e avvisare di quali figure restano senza scheletro.
- La posizione fisica segue `position` da sinistra a destra, a parità di posizione vale l’ordine YAML, indipendentemente dal verso di lettura. Non cambiare LoRA, pesi, dataset o immagini scelte.

### Changes
- Aggiornare `src/manga/schema/page.py`, validazione del progetto, `panels/prompt.py`, `panels/render.py` e, se necessario, `panels/regions.py` sotto `src/manga/`. Risolvere guida e testo una volta per personaggio. Usare lo stesso ordinamento per maschera, scheletro, testo e LoRA. Disegnare le guide in una sola mappa, senza deformazioni o punti fuori fascia.
- Documentare in `docs/schema.md` e nelle skill `testo-a-yaml` e `genera-pagina` di Codex e Claude un esempio con due guide `seduto`, Nina a sinistra ed Elio a destra con sguardi opposti. Non modificare lo storyboard approvato.
- Verificare con pytest in `tests/test_schema.py`, `test_project.py`, `test_panels.py` e `test_generate.py` usando ordine YAML invertito, guide mancanti, parziali e complete, stessi input e chiavi delle richieste preesistenti. Controllare due scheletri, due LoRA a 1.0 e assenza di scambi.
- Prova visiva su copia locale ignorata da Git con ComfyUI avviata esternamente e `--disable-dynamic-vram`. Confrontare la scena della panchina con e senza guide a parità dei quattro seed, formato e LoRA. Contare presenze, identità corrette e corpi distinti. Riportare l’esito prima di dichiarare un miglioramento. Se la GPU o il progetto mancano, dichiarare la verifica pendente.

## [ ] 2. prompt-inquadratura: Rispettare primi piani e mezzi busti

Priorità alta. Nei primi piani di Elio il prompt richiedeva anche jeans e scarpe e la figura appariva intera.
Adattare i tag automatici dell’abbigliamento alla porzione visibile in ogni inquadratura.

### Decisions
- Filtrare esclusivamente i tag degli outfit automatici per `close-up`, `medium` e `over-shoulder`. Eliminare i capi di gambe e piedi già riconosciuti nelle prove LoRA. Nei primi piani mantenere gli accessori del volto e gli indumenti superiori. Conservare tutti i tag per `full-body` e `wide`.
- Mantenere tratti, segni, trigger, espressioni, pose e richieste esplicite dell’autore, compreso `prompt_extra`. Segnalare nella skill eventuali conflitti tra posa e inquadratura senza riscrivere lo storyboard.
- Applicare la regola sia alla figura singola sia a ogni regione. Preservare i prompt delle prove LoRA e dei dataset e le selezioni già registrate.

### Changes
- Estrarre in `src/manga/characters/` la logica comune da `training/evaluate.py` e il riconoscimento delle calzature di `characters/sheet.py`. Usarla in `src/manga/panels/prompt.py` prima di unire i tag, senza mutare le liste della scheda.
- Documentare la precedenza dei tag manuali in `docs/schema.md` e nelle due copie della skill `genera-pagina`. Spiegare in README che `render --panel` rilegge lo storyboard mentre la galleria può riusare richieste precedenti.
- Testare in `tests/test_panels.py`, `test_evaluate.py` e `test_sheet.py` tutte le inquadrature, due personaggi, assenza di outfit, `light blue jeans`, `knee-length skirt`, `black shoes`, `jeans jacket` e `hood down`. Verificare che cambino solo le chiavi dei prompt modificati. Confrontare su copia di prova quattro seed del primo piano di Elio e annotare quanti mostrano davvero il volto in primo piano.

## [ ] 3. riprova-vignetta: Controllare l’anatomia e ripartire da una variante

Priorità alta. Mani deformate, piedi staccati e arti confusi fra personaggi richiedono un controllo prima dell’impaginazione.
Permettere di generare una nuova alternativa di una sola vignetta a partire dalla variante indicata dall’utente.

### Decisions
- Mantenere la verifica visiva nella skill `auto-review` con gli strumenti attuali. Controllare mani, piedi e continuità degli arti per ciascuna figura visibile. Distinguere difetti certi da occlusioni, scorci e parti fuori campo. Citare personaggio e zona nel motivo, senza dedurre difetti da elementi invisibili.
- Aggiungere nella galleria solo per `panels/` l’azione «Riprova da qui». Ogni clic produce una variante dell’intera vignetta con nuovo seed e la richiesta salvata della sorgente, inclusi pose, maschere e pesi. Non è un ritocco locale e non preserva pixel o composizione esatta. Nessun inpainting, modello o ciclo automatico.
- Mantenere «Rigenera» e il suo comportamento predefinito. Non sostituire scelte, originali, note o verdetti. Lasciare all’utente la scelta finale anche se tutte le alternative sono segnalate.

### Changes
- In `src/manga/review/server.py` estendere `/api/regenerate` con `file` facoltativo da risolvere fra le varianti dell’elemento. Riutilizzare blocco di generazione e seed deterministico inutilizzato. Rifiutare riferimenti estranei e richieste incomplete con errore leggibile, senza ripiegare sull’ultima variante.
- Aggiornare `review/static/`, README e le skill `auto-review` e `genera-pagina` in `.agents/` e `.claude/`. Con auto-review attiva controllare soltanto le nuove immagini. Se il difetto persiste dopo un tentativo proporre una modifica della posa o descrizione da concordare.
- Verificare in `tests/test_review_server.py` e `test_autoreview.py` sorgente diversa dall’ultima, errore di generazione, doppia richiesta, dataset esclusi, nessuna perdita di scelte, controlli nuovi e preesistenti. Provare dalla galleria che una sola immagine venga aggiunta alla sola cella richiesta.

## [ ] 4. toni-vignette: Ridurre i colori residui già in generazione

Priorità media. I jeans azzurri di Elio e la giacca di Nina spingono il modello verso il colore anche nelle scene in bianco e nero.
Esprimere i capi tramite il tono quando si compongono i prompt delle vignette e conservarne il contrasto.

### Decisions
- Solo per vignette `bw`, tradurre negli outfit i prefissi cromatici noti in descrittori di luminosità. Partire da una tabella esplicita e limitata con `light blue` → `light`, `dark blue` e `navy` → `dark`, `blue` → `grey`. Mantenere `black`, `white`, grigi, tag sconosciuti e nomi dei capi. Applicare prima i prefissi più lunghi, solo a parole intere.
- Conservare tag di identità, capelli, occhi, oggetti, luoghi e testo esplicito, senza alterare schede, dataset, ritratti, valutazione LoRA o file originali. Mantenere i tag di stile del motore e la conversione in scala di grigi in impaginazione.
- L’obiettivo è ridurre il colore residuo, senza promettere immagini grezze sempre monocromatiche. Un nuovo prompt produce una nuova chiave, senza eliminare varianti precedenti.

### Changes
- In `src/manga/panels/prompt.py` trasformare i soli tag automatici dell’outfit rimasti dopo il filtro di inquadratura, sia per una figura sia per le singole regioni. Riutilizzare la normalizzazione di `generate.py`. Documentare esempi e limiti nel README.
- In `tests/test_panels.py` e `test_generate.py` verificare capi chiari e scuri, tag non riconosciuti, testo manuale, più regioni, idempotenza e stabilità delle richieste estranee alle vignette.
- Su una copia locale confrontare a parità di seed quattro varianti a figura intera per ciascuno dei due personaggi di «Ultimo treno». Riportare quante presentano colore visibile prima e dopo e controllare il contrasto in scala di grigi. Se il confronto non migliora o altera l’identità, riportarlo prima di estendere la tabella.

## [ ] 5. revisione-colore: Distinguere gli avvisi dagli scarti

Priorità media. La revisione ha oscurato intere serie per colori che spariscono in stampa.
Mostrare quanto resta visibile in scala di grigi e riservare lo scarto ai difetti evidenti.

### Decisions
- Per `panels/` in stile `bw`, se fallisce solo `checks.color`, mostrare «Avviso colore» con motivo, senza attenuare la variante o conteggiarla fra gli scarti. Se fallisce anche uno tra `traits`, `anatomy`, `characters` e `text`, prevale lo scarto con motivo. Tutte le varianti restano selezionabili.
- Mantenere i cinque controlli. Centralizzare il calcolo dell’esito conoscendo tipo dell’elemento e stile della richiesta salvata. Per i nuovi esiti con colore residuo richiedere motivo e coerenza di `discarded`. Per dataset, prove LoRA e richieste fuori da `bw` mantenere le regole attuali.
- Leggere i vecchi `review.json` senza riscriverli. Riclassificare solo i casi dimostrabili dai cinque controlli completi e dallo stile. Se i dati mancano conservare il verdetto storico. Nessuna modifica alle scelte, nessuna nuova generazione.

### Changes
- Aggiornare `src/manga/review/autoreview.py`, `variants.py`, `server.py` e `cli.py` per mantenere coerenti lettura, validazione, conteggi, output di `autoreview write` e stato della galleria. Conservare la scrittura atomica e il comportamento incrementale di `prepare`.
- In `review/static/` distinguere visivamente «Avviso colore» e «Scartata». Per le vignette in bianco e nero offrire un interruttore tra anteprima in grigi e originale. Lasciare accessibile il file sorgente e chiarire che retini e ritaglio vengono applicati dopo.
- Allineare README e le skill `auto-review` e `genera-pagina` in `.agents/` e `.claude/`. Verificare in `tests/test_autoreview.py`, `test_review_server.py` e `test_cli.py` serie di soli avvisi, esiti misti, input incoerenti, vecchi file e dataset. Provare nella galleria un cambio di vista senza perdita di note e selezioni.

## [ ] 6. ripresa-comfyui: Diagnosticare le interruzioni e riprendere dalla cache

Priorità media. Durante la prima prova si sono verificati arresti di ComfyUI e un errore di precisione nelle scene a due LoRA.
Rendere visibili le condizioni di avvio e indicare come completare il lavoro già iniziato.

### Decisions
- ComfyUI rimane un processo esterno. Il programma non deve installare servizi, avviare o fermare ComfyUI né modificare la configurazione della macchina. Usare URL e percorso configurati e il comando consigliato con `--disable-dynamic-vram`.
- Usare il campo `system.argv` di `/system_stats` quando disponibile. Con ComfyUI 0.50.0 segnalare l’assenza del flag come rischio per le LoRA regionali. In assenza di dati indicare «modalità non verificabile». Non stampare gli altri argomenti e non bloccare flussi funzionanti per un avviso.
- Distinguere server irraggiungibile, connessione interrotta o timeout, errore di un nodo e incompatibilità Half/BFloat16 nel campionamento regionale. Conservare nodo e messaggio originali. Non scambiare ogni errore di precisione per un guasto di rete.
- Ripresa esplicita su comando dell’utente. Nessun reinvio automatico dopo timeout o disconnessione a esito incerto. Se disponibile, mostrare l’identificativo della richiesta da controllare nella coda prima di riprovare.

### Changes
- Estendere `src/manga/doctor.py`, `comfy/client.py` e `cli.py`. Riutilizzare la risposta di diagnostica, senza aggiungere una richiesta di rete per ogni immagine. Suggerire il riavvio esterno appropriato e il comando da ripetere per `render` o `page`, conservando progetto, pagina, `--panel` e `--variants` dove presenti. Per la galleria indicare come verificare le varianti già prodotte.
- Riutilizzare le cache di generazione e ingrandimento esistenti. Al rilancio saltare i risultati completi e ricalcolare quelli incompleti senza invalidare le scelte. Aggiornare README e skill `genera-pagina` di Codex e Claude.
- Simulare in `tests/test_doctor.py`, `test_comfy_client.py`, `test_cli.py`, `test_generate.py` e `test_compose.py` flag presente, assente e dati parziali, errori di nodo, interruzione alla terza immagine e rilancio. Verificare due sole chiamate mancanti su quattro, seed invariati, nessuna doppia richiesta automatica e nessuna gestione del processo.

## [ ] 7. balloon-dialoghi: Separare le battute e proteggere i volti

Priorità media. Nella scena finale un balloon sfiorava la testa di Elio e si trovava fra lui e la propria battuta.
Migliorare il posizionamento automatico e segnalare quando serve una correzione manuale.

### Decisions
- Mantenere il rilevatore ONNX, il verso di lettura RTL o LTR, le celle poligonali e le regole esistenti per caratteri, dimensioni e margini. Gli `anchor` manuali hanno precedenza. Non riscrivere YAML, dialoghi o immagini.
- Per due battute con parlanti visibili distinti valutare anche i due angoli superiori in ordine di lettura. Confrontare le coppie con la disposizione attuale, evitando combinazioni esaustive di tutti i punti della griglia.
- Privilegiare soluzioni dentro la cella, senza sovrapposizioni o volti coperti e in ordine di lettura. A parità di condizioni preferire code libere e distanze leggibili rispetto a volti e altri balloon. Conservare una scelta deterministica.
- Se mancano volti affidabili o il parlante è fuori campo mantenere le regole esistenti per l’assenza di coda. Per conflitti irrisolti segnalare cella, battuta e possibile `anchor` senza nascondere testo. Non inventare una coda per chi è fuori scena.

### Changes
- In `src/manga/lettering/layout.py` e `balloons.py` riutilizzare i controlli geometrici esistenti, includendo il percorso delle code nella valutazione delle alternative. Conservare l’associazione fra parlanti e volti di `detect.py`. Documentare priorità e avvisi nel README e in `docs/schema.md`.
- In `tests/test_lettering.py` usare volti simulati per la panchina, dialoghi lunghi, un solo ancoraggio, entrambi fissi, volti assenti, lettura invertita, cella stretta e più di due battute. A parità di input verificare posizioni identiche e rispetto delle scelte manuali.
- Confrontare su una copia locale di pagina 2 il risultato automatico senza gli ancoraggi finali con quello a due angoli. Controllare i balloon alla dimensione di lettura, annotando eventuali limiti dovuti ai volti in ombra. Riutilizzare gli ingrandimenti disponibili.

## [ ] 8. statistiche-render: Misurare tempi e memoria per vignetta

Priorità bassa. La scena con due LoRA è risultata più lenta delle vignette singole e le interruzioni hanno reso difficile stimare la durata.
Raccogliere dati locali confrontabili per cella, separando il lavoro della GPU dai risultati già disponibili.

### Decisions
- Riutilizzare `seconds` nei metadati di `src/manga/generate.py`. È il tempo osservato dal client, che può includere la coda. Non presentarlo come solo tempo di calcolo. Non modificare la richiesta normalizzata, le chiavi di cache o le scelte.
- Aggiungere `manga stats <nome> <pagina>` per un riepilogo offline di tutte le varianti salvate, comprese le rigenerazioni. Per cella mostrare numero di varianti, tempi disponibili, totale e media in secondi, massimo di VRAM osservato in MiB e numero di misurazioni valide. Indicare dati mancanti con «n.d.», escludendoli dalle medie.
- Rendere il campionamento facoltativo con `manga render <nome> <pagina> --vram`. Usare soltanto `nvidia-smi` già disponibile su una singola GPU locale, con timeout e intervallo di circa un secondo. Misurare la memoria complessiva usata sul dispositivo, inclusi altri processi. Non chiamarla memoria esclusiva della vignetta. In caso di server remoto, più GPU o strumento indisponibile proseguire senza stime arbitrarie.
- Nessun servizio, dipendenza o invio esterno. Conservare solo il massimo osservato e il numero di campioni nel JSON della variante, fuori dalla richiesta. Non aggiornare i dati storici durante un riuso della cache.

### Changes
- In `src/manga/cli.py` e `generate.py` delimitare la misura alla chiamata effettiva di generazione e chiudere il campionamento anche su errore o interruzione. Nel riepilogo di `render` distinguere nuove immagini, riusi e durata del comando. Non sommare tempi storici al tempo appena trascorso.
- Leggere per `stats` le coppie PNG e JSON valide in `build/panels/<pagina>/<cella>/`, escludendo `review.json`, duplicati e file incompleti. Segnalare i metadati illeggibili senza interrompere le altre celle. Documentare comandi, unità e limiti nel README.
- Testare in `tests/test_cli.py` e `test_generate.py` con orologio e campionatore simulati, cache completa e parziale, dati vecchi e assenti, comando non disponibile, errore e arresto del campionamento. Verificare che `stats` funzioni con ComfyUI spenta e senza GPU.
- Verifica finale del piano con `uv run pytest -q`. Su copia di prova, con gli strumenti locali disponibili, validare due pagine, confrontare le varianti con gli stessi seed, verificare la selezione manuale, impaginare ed esportare PNG, PDF e CBZ. Riportare esiti e tempi per scena singola e doppia, verifiche non eseguite e difetti rimasti. Non includere nel commit copie locali, configurazioni della macchina o artefatti generati.
