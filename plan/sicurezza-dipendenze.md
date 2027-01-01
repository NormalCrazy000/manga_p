# sicurezza-dipendenze: Dipendenze, container e controlli di sicurezza

Verificare le dipendenze usate da manga, sd-scripts e ComfyUI, dalla scelta delle versioni alla prova di addestramento.
Richiedere almeno sette giorni di anzianità del software e consultare subito i nuovi avvisi di sicurezza.

## [ ] 1. dipendenze-sd-scripts: Aggiornare le librerie di addestramento e pip

Rendere riproducibile la risoluzione delle dipendenze del container Linux x86_64 con Python 3.11.
Verificare insieme le librerie del modello, le dipendenze indirette e il programma di installazione.

### Decisions
- Candidati da verificare su PyPI al momento dell’esecuzione: torch 2.13.0, torchvision 0.28.0, transformers 5.25.0, diffusers 0.43.0, huggingface-hub 2.4.0 e pip 26.2.0. Se servono versioni diverse scegliere la minima combinazione compatibile e motivare ogni cambio. Conservare sd-scripts v0.13.1 e i tokenizer ai commit fissati.
- Accettare solo artefatti pubblicati da almeno 168 ore in UTC, inclusi pip e le dipendenze indirette. Nessuna eccezione per aggiornamenti urgenti. Se manca una versione idonea, segnalare il vincolo e la prima data utile senza forzare l’installazione.
- Non dipendere da patch o rapporti esterni al repository. Mantenere i requisiti diretti separati dal lock generato. Installare pip da un lock dedicato con hash prima delle altre librerie. Non introdurre aggiornamenti liberi durante la build. Nessuna modifica agli ambienti locali di manga e ComfyUI.

### Changes
- Aggiornare `docker/sd-scripts/requirements.in`, rigenerare `requirements.lock` con uv per Python 3.11 e `x86_64-manylinux_2_28`, solo wheel, hash e `--exclude-newer '7 days'`. Limitare la variazione delle dipendenze estranee. Aggiungere `requirements-pip.lock` nello stesso percorso e i comandi ripetibili al README.
- In `docker/sd-scripts/Dockerfile` usare i due lock in ordine con `--no-deps`, `--require-hashes` e `--only-binary :all:`. Eseguire `python -m pip check` al termine. Conservare digest della base, utente non privilegiato e funzionamento offline durante il training.
- Estendere `tests/test_train.py` e verificare che `scripts/vuln_scan.sh` presenti a entrambi gli scanner `uv.lock` e i due lock Docker come input distinti. Usare il nome `requirements.txt` nelle copie temporanee dei lock pip. Bloccare la verifica se manca un input atteso. Usare da subito scansioni senza filtri per il verdetto, anche in CI. Isolare i file di configurazione di esclusione senza eliminarne ancora le annotazioni. Ogni vulnerabilità blocca il job, indipendentemente da gravità e disponibilità di correzione. Riportare in chat i risultati separati per scanner. Verificare con dati sintetici sia il successo sia il blocco atteso. Distinguere il corretto funzionamento dei controlli dalla possibilità di promuovere un candidato.

## [ ] 2. verifica-addestramento: Provare il container con CUDA, CLIP e una LoRA breve

Accertare che le versioni risolte funzionino insieme sulla GPU e producano un file LoRA leggibile.
Separare la prova locale da quella in CI e preservare l’immagine di lavoro fino alla convalida.

### Decisions
- Costruire con tag candidato univoco. Tenere il tag operativo `manga-sd-scripts:0.13.1` e l’ID dell’immagine precedente per il ripristino. Promuovere il candidato soltanto dopo le verifiche funzionali e di sicurezza superate. Nessun push di immagini.
- Usare solo software con almeno 168 ore di anzianità verificate in UTC. La regola riguarda i componenti esterni. La data di creazione dell’immagine locale è irrilevante. Mantenere le opzioni di isolamento di `_docker_run`, compresa la rete disattivata.
- Su GPU locale libera eseguire due passi reali SDXL con `AdamW8bit`, checkpoint verificato, immagini e didascalie già autorizzate in una copia temporanea. Evitare scritture in `models/loras`, nelle schede, nelle selezioni e nei dataset originali. Se mancano risorse dichiarare la prova pendente e non promuovere.

### Changes
- In `scripts/setup_sd_scripts.sh` e `src/manga/training/train.py` permettere di costruire e verificare esplicitamente un candidato, preservando i comandi esistenti. Condividere il percorso di verifica con `src/manga/doctor.py`. Verificare pip, import CLIP, Diffusers e TorchVision, tokenizer locali e caricamento del comando di training senza rete.
- Separare i controlli CPU eseguibili in CI dalla prova locale di CUDA, con operazione su GPU e verifica del risultato. Caricare il file temporaneo con safetensors, verificare tensori presenti e finiti, registrare durata e versioni. Pulire solo le risorse create per la prova anche in caso di errore.
- Testare in `tests/test_train.py` e `tests/test_doctor.py` comandi, isolamento, tag, GPU assente, errore di import, timeout e risultato incompleto. Nel README indicare come ripetere la prova, promuovere e ripristinare per ID. Tenere gli artefatti locali fuori da Git.

## [ ] 3. scansione-immagine: Controllare manualmente l’immagine con OSV-Scanner e Trivy

Eseguire il controllo dell’immagine di addestramento su richiesta, insieme alle verifiche di sviluppo.
Separare il controllo locale della macchina dal job GitHub dei lockfile e rendere visibili gli esiti di entrambi.

### Decisions
- Eseguire la scansione completa sul computer Linux con Docker, senza GPU richiesta né pubblicazione dell’immagine. Usare il runner GitHub per i controlli sui file del repository. Non indicare mai che GitHub ha verificato l’immagine locale. Un risultato locale negativo blocca la promozione, senza falsificare lo stato del job remoto.
- Usare la stessa immagine immutabile per entrambi i motori. Risolvere il tag locale in ID, verificare spazio disponibile per esportazione e analisi, usare un archivio temporaneo privato su disco capiente e cancellarlo anche se la scansione fallisce. Non scaricare immagini sostitutive e non eseguire il container per ispezionarlo.
- Eseguire entrambi i motori anche se il primo rileva problemi. Leggere i risultati strutturati e i codici di uscita specifici dei due strumenti. Restituire 0 soltanto per scansioni complete e pulite, 1 per qualunque vulnerabilità anche bassa, sconosciuta o senza correzione, 2 per scansione fallita o copertura mancante. Il 2 prevale, conservando anche gli eventuali rilievi. Nessuna esclusione dal verdetto.
- Verificare hash e anzianità minima di 168 ore in UTC delle release degli scanner, anche se in cache. Aggiornare subito i database degli avvisi. Separare pacchetti di sistema e Python, segnalazioni per pacchetto e identificativi distinti. Riportare la copertura di ciascun motore senza pretendere identici risultati. Non appiattire gli alias privi di corrispondenza certa.

### Changes
- Estendere `scripts/vuln_scan.sh` con `--image [riferimento-locale]`, di default l’immagine di sd-scripts usata da manga. Passare lo stesso archivio a `osv-scanner scan image --archive` e `trivy image --input`. Verificare che gli inventari attesi ci siano e distinguere i limiti dichiarati degli scanner da un fallimento di estrazione.
- Tenere la scansione separata dalla build. In `scripts/setup_sd_scripts.sh` indicare il comando manuale da eseguire sull’ID appena costruito. Alla promozione verificare che esista un rapporto pulito per quello stesso ID. Se manca o è negativo, fermarsi e stampare il comando da eseguire. Consentire le prove isolate del candidato senza promuoverlo.
- Salvare il rapporto locale in una directory privata per repository e immagine, con data UTC, ID, versioni, conteggi ed eventuali errori. Nessun avvio in background, dopo la build, durante i test o tramite `manga doctor`.
- Documentare nel README, accanto a test e formattazione, come controllare il tag operativo e un candidato per ID, quali prerequisiti servono, dove leggere il rapporto e come interpretare i codici di uscita. Consigliare una nuova scansione prima di promuovere un’immagine e quando cambiano i dati degli scanner.
- Testare con processi simulati un solo motore positivo, entrambi puliti, errore parziale, immagine assente, disco insufficiente, timeout e ID diverso da quello verificato. Provare manualmente entrambi i motori su una build locale e verificare che la sola build non avvii scansioni.

## [ ] 4. confronto-debian: Confrontare le basi Debian di sd-scripts

Valutare una base Debian più recente per l’immagine Python di addestramento.
Cambiare la base predefinita solo dopo un confronto a condizioni equivalenti e verifiche funzionali superate.

### Decisions
- Confrontare la base attualmente fissata con una variante Debian stabile più recente dell’immagine ufficiale Python 3.11 slim per Linux amd64. Fissare tag esplicito e digest. Richiedere prova di pubblicazione del digest da almeno 168 ore in UTC. Se una variante non è disponibile o non è abbastanza vecchia riportare il limite.
- Costruire due candidati separati cambiando solo la base. Mantenere identici lock, pip, commit di sd-scripts, tokenizer, isolamento, comandi e architettura. Usare le stesse versioni degli scanner e dati sugli avvisi aggiornati nello stesso intervallo. Confrontare per scanner, ecosistema, pacchetto, identificativo, gravità e disponibilità di correzione.
- Nessuna soglia di tolleranza. Qualunque vulnerabilità, indipendentemente da gravità e correzione disponibile, impedisce la promozione. Se entrambe le immagini sono bloccate, conservare il riferimento operativo e riportare in chat il confronto. Non nascondere risultati per completare la migrazione.

### Changes
- Preparare in `scripts/` un confronto ripetibile che costruisca da contesti temporanei, senza modificare il checkout durante le prove. Invocare `scripts/vuln_scan.sh --image` per ciascun ID. Completare il confronto anche se una scansione restituisce rilievi. Un controllo incompleto non vale come miglioramento.
- Verificare su entrambi i candidati Python, pip, CLIP, Diffusers, tokenizer offline e permessi. Sul candidato ammesso provare CUDA e due passi reali SDXL con output isolato, senza rete e senza alterare dati o LoRA esistenti. Registrare anche dimensione e tempi.
- Aggiornare `docker/sd-scripts/Dockerfile` e README solo per una base idonea e verificata. In ogni caso documentare come ripetere il confronto e tornare al digest precedente. Testare con rapporti sintetici una regressione, due candidati bloccati, copertura diversa, pari esito e una migrazione ammessa.

## [ ] 5. controlli-repository: Verificare configurazioni e segreti con Trivy

Analizzare la versione corrente dei file Git separatamente dai lockfile e dall’immagine Docker.
Produrre un esito verificabile senza pubblicare le porzioni di testo rilevate.

### Decisions
- Eseguire Trivy con `misconfig` e `secret` sui file tracciati del commit, compresi Dockerfile e configurazioni supportate. Non includere cronologia Git, percorsi esterni raggiunti da link, file ignorati, modelli, dataset o ambienti virtuali. Documentare quali tipi di configurazione sono effettivamente riconosciuti.
- Qualunque segreto rilevato o scansione incompleta blocca il job. Per le configurazioni, bloccare ogni controllo fallito e distinguere i suggerimenti puramente informativi. Nessuna correzione automatica. Mostrare solo percorso relativo, riga, identificativo della regola, gravità e conteggio. Non stampare valori, estratti, variabili o report grezzi.
- Usare il binario Trivy verificato con SHA256, pubblicato da almeno 168 ore in UTC. Aggiornare le informazioni sulle vulnerabilità senza attesa. Non installare plugin o nuove azioni per produrre il rapporto.

### Changes
- Aggiungere `scripts/vuln_scan.sh --repo` e un job indipendente in `.github/workflows/vulnerabilities.yml` per push, pull request, calendario giornaliero e avvio manuale, con permessi di sola lettura e checkout senza credenziali persistenti. Preparare una copia temporanea dei file Git e leggere il risultato strutturato prima di emettere un riepilogo sicuro. Rimuovere sempre la copia e l’output integrale.
- Aggiungere test in `tests/` con repository temporaneo, rilevazioni simulate, nomi con spazi, file ignorati, link esterni, rapporto invalido e controllo che il testo di prova non compaia nei log. Verificare sul checkout reale che il Dockerfile sia analizzato. Documentare nel README la differenza tra un tipo di file non supportato e un controllo senza rilievi.

## [ ] 6. inventario-comfyui: Scansionare i pacchetti effettivamente installati

Offrire un controllo locale esplicito di ComfyUI e dei nodi personalizzati, separato dal runner GitHub.
Confrontare le revisioni attive con quelle previste e distinguere i pacchetti esaminati dalle componenti non identificabili.

### Decisions
- Aggiungere `scripts/vuln_scan.sh --comfyui` dalla radice. Eseguire la scansione solo su richiesta, con esito distinto dall’immagine Docker. Rispettare `comfyui.path`, `comfyui.python` e i relativi valori predefiniti definiti in `src/manga/config.py`. Nessun avvio di ComfyUI, installazione, import dei nodi o modifica degli ambienti. Non richiedere GPU.
- Usare l’inventario delle distribuzioni dell’interprete configurato, inclusi i pacchetti indiretti, tramite uv. Registrare nome e versione. Trattare origini locali, VCS, editable, conflitti e versioni non interpretabili separatamente, senza inventare equivalenze con PyPI. Controllare i commit effettivi di ComfyUI e dei nodi Git contro `custom_nodes.yaml` dove applicabile.
- Preferire database offline aggiornati prima della scansione. Non inviare percorsi, URL privati, credenziali, sorgenti o dati del progetto. Per interrogazioni online opzionali consentire esclusivamente nomi e versioni pubblici oppure commit di progetti pubblici identificati. Un commit senza corrispondenze non certifica la sicurezza del sorgente.
- Applicare i sette giorni ai binari degli scanner e alle nuove versioni installabili, senza ritardare i dati sugli avvisi. Riportare anche le versioni già presenti troppo recenti o non verificabili senza modificarle. Ogni vulnerabilità o errore di copertura richiesto produce un esito non positivo.

### Changes
- Generare un `requirements.txt` temporaneo e sottoporlo a OSV-Scanner e Trivy. Confrontare inventario, elementi effettivamente identificati e risultati. Distinguere ambiente assente, errore di uno scanner, commit divergente e pacchetto non coperto. Non usare il filtro di un altro ambiente per nascondere risultati locali.
- Riutilizzare ove utile le verifiche di `src/manga/doctor.py`. Documentare nel README l’esecuzione dopo installazione o aggiornamento dei nodi, il funzionamento offline e i limiti relativi al codice dei nodi e ai pesi dei modelli.
- Aggiungere test con inventari simulati, interprete personalizzato, dipendenze indirette, pacchetti locali, nodo aggiuntivo, output incompleto e indisponibilità dei database. Verificare su ComfyUI locale che le distribuzioni siano contabilizzate senza alterare la sua cartella.

## [ ] 7. sette-giorni: Verificare l’età degli artefatti prima dell’uso

Applicare la stessa finestra temporale ai cambi manuali e alle proposte automatiche, comprese quelle di sicurezza.
Rendere ripetibile la decisione di ammissione senza ritardare la rilevazione delle vulnerabilità.

### Decisions
- Soglia inclusiva di 168 ore trascorse tra pubblicazione dell’artefatto preciso e istante del controllo, entrambi in UTC. Un solo istante di riferimento per esecuzione. Rifiutare date future, mancanti, ambigue, non verificabili o associate a hash diversi. Mostrare quando diventerà ammissibile un artefatto troppo recente. Nessuna deroga tramite esclusioni, flag o gravità dell’avviso.
- Distinguere software esterno da codice sviluppato nel repository, build locali, modelli addestrati localmente e database di vulnerabilità. Consultare subito gli avvisi aggiornati. Non eseguire software candidato per determinarne l’età.
- Per PyPI controllare data di caricamento e SHA256 dei singoli file ammessi dai lock, incluse dipendenze indirette, sviluppo e pip. Confrontare i dati dei lock con i metadati pubblici. Non basarsi solo sulla prima pubblicazione della versione. Per altri indici usare prove equivalenti o fermare l’adozione.
- Per scanner e azioni GitHub usare release pubblicate, data dell’asset e hash o SHA effettivo. Per immagini base verificare il digest immutabile e la sua pubblicazione nel registro. Per revisioni Git, ComfyUI, nodi, sd-scripts, tokenizer e download esterni in `models.yaml` verificare la revisione o l’hash preciso. Non usare l’ora di modifica del file o la sola data dichiarata dall’autore del commit.
- Se il servizio non espone una data affidabile, accettare come limite prudenziale la prima osservazione verificabile dello stesso hash in uno storico fidato da almeno 168 ore, indipendente dalle modifiche proposte. Se manca anche questa prova, bloccare e indicare come iniziare il periodo di osservazione. Non ricalcolare l’anzianità da un tag mobile.
- Applicare la verifica ai componenti gestiti dal progetto. Un’immagine esterna è valutata per digest, i pacchetti di sistema interni sono coperti dalla scansione del container. Non attribuire al progetto il controllo delle versioni preinstallate sul runner o sull’host.

### Changes
- Introdurre sotto `scripts/` un controllo eseguibile localmente e in CI con la libreria standard, prima di installare le dipendenze, costruire immagini o scaricare componenti. Leggere i riferimenti effettivi nei manifest, nei workflow, nei lock e negli script. Evitare elenchi di versioni duplicati. Raggruppare le richieste per release con timeout e cache indicizzata per artefatto. Segnalare le fonti non disponibili.
- Mantenere `exclude-newer = "7 days"` in `pyproject.toml`, la finestra nella generazione dei lock Docker e il cooldown in `.github/dependabot.yml`. Aggiungere una verifica indipendente sulle pull request, push e avvio manuale, con permessi minimi. Per verificare azioni proposte usare un controllo fidato prima della loro esecuzione, senza eseguire codice della proposta con privilegi. Documentare come rendere obbligatorio il controllo nelle regole del ramo, senza cambiare impostazioni remote.
- Integrare il controllo negli ingressi gestiti dal progetto, compresi setup Docker, installazione degli scanner e download dei modelli. Per installazioni esterne descrivere nel README il controllo preliminare e i limiti dell’applicazione automatica. Mantenere la documentazione coerente con la soglia di 168 ore. Un componente già installato resta inventariabile anche se non ammissibile a un nuovo aggiornamento.
- Testare con orologio e risposte simulate 167 ore e 59 minuti, soglia esatta, fuso diverso, nuovo file di vecchia release, hash discordante, storico assente, API irraggiungibile e proposta di sicurezza. Verificare che un aggiornamento bloccato non nasconda i risultati delle scansioni eseguibili con strumenti già verificati.

## [ ] 8. registro-verifiche: Riesaminare le segnalazioni senza escluderle dal blocco

Separare le annotazioni di revisione dall’esito degli scanner, con scadenze esplicite e controlli periodici.
Conservare il blocco su qualunque vulnerabilità rilevata, anche se già esaminata o senza correzione.

### Decisions
- Le annotazioni sono informative. Nessun identificativo, alias, gravità, componente, data o stato può trasformare un rilievo in un successo. Vietati rinnovi automatici e filtri impliciti o espliciti. Una vulnerabilità con correzione disponibile da meno di 168 ore resta bloccante fino a una nuova scansione pulita con software ammissibile.
- Usare un registro unico locale non versionato per le valutazioni, con identificativo e alias noti, ambito, pacchetto, versione o digest, motivazione, responsabile, data di revisione e scadenza UTC obbligatoria. Nessuna informazione su casi aperti nei piani, nei test o nei log pubblici. In CI pubblicare conteggi e stato, lasciando i dettagli sensibili in locale.
- Verificare le note durante le scansioni manuali locali. Avvisare nei sette giorni precedenti la scadenza e considerare scaduta la nota dall’inizio della data UTC indicata. Segnalare anche note duplicate, non valide, non più pertinenti o da rivalutare dopo cambio di versione. La mancanza di note non esenta dai controlli. Tenere distinto l’esito del registro da quello degli scanner.

### Changes
- In `scripts/vuln_scan.sh`, `osv-scanner.toml` e `.trivyignore.yaml` rimuovere i filtri di accettazione attivi. Prevedere l’importazione locale e verificabile delle annotazioni precedenti prima della rimozione, preservando date e motivi senza proroghe. Verificare che né la directory di lavoro né variabili d’ambiente o configurazioni predefinite escludano risultati.
- In `.github/workflows/vulnerabilities.yml` mantenere indipendenti i controlli disponibili sulla CI, anche quando uno fallisce. Includere il controllo giornaliero della politica senza richiedere il registro privato. Verificare che il job dei lockfile non possa riuscire con input mancanti o scanner incompleti. Il rapporto locale resta separato dal risultato di GitHub.
- Documentare nel README la procedura di revisione, scadenza, verifica della correzione e chiusura manuale. Testare con dati sintetici segnalazioni annotate e non annotate, alias, scadenza al limite, bassa gravità, correzione assente, errore di un motore e ricomparsa dopo la chiusura.
- Verifica finale con `uv run pytest -q`, controlli di sintassi degli script e prove dei comandi per lockfile, repository, immagine e ComfyUI. Distinguere test del software superati, verifiche non eseguite e rilievi effettivi. Confermare in chat tempi, copertura, esiti e attività residue. Non committare report locali, segreti, immagini o dati di addestramento.
