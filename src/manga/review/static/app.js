// Pagina di scelta delle varianti: legge /api/state e invia le azioni al server.
"use strict";

const byId = (id) => document.getElementById(id);

// Id dell'elemento → ha una scelta; serve al conteggio in alto.
const done = new Map();

/** Esegue una richiesta e restituisce il JSON; un errore del server diventa un'eccezione col suo messaggio. */
async function request(path, body) {
  let response;
  try {
    response = await fetch(path, body && {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("Server non raggiungibile: `manga review` è ancora in esecuzione?");
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

/** Mostra un messaggio d'errore in node, o lo nasconde se è vuoto. */
function showError(node, message) {
  node.textContent = message;
  node.hidden = !message;
}

/** Aggiorna il conteggio degli elementi con una scelta. */
function showProgress() {
  const chosen = [...done.values()].filter(Boolean).length;
  byId("progress").textContent = `${chosen} di ${done.size} con una scelta`;
}

/** Crea il riquadro di una variante; onPick è chiamata al clic sull'immagine. */
function variantNode(element, variant, onPick) {
  const node = byId("variant-template").content.cloneNode(true).firstElementChild;
  const url = `/images/${element.id}/${variant.file}`.split("/").map(encodeURIComponent).join("/");
  node.classList.toggle("discarded", variant.discarded);
  node.querySelector("img").src = url;
  node.querySelector("img").alt = `variante ${variant.n}`;
  node.querySelector("a").href = url;
  node.querySelector("strong").textContent = `#${variant.n}`;
  node.querySelector(".seed").textContent = `seed ${variant.seed}`;
  const reason = node.querySelector(".reason");
  reason.hidden = !variant.discarded;
  reason.textContent = `Scartata: ${variant.reason || "senza motivo"}`;
  const pick = node.querySelector(".pick");
  pick.setAttribute("aria-pressed", variant.chosen);
  pick.addEventListener("click", () => onPick(variant.file));
  return node;
}

/** Crea la sezione di un elemento; count è il numero di varianti aggiunte da "rigenera". */
function elementNode(initial, count) {
  let element = initial;
  const node = byId("element-template").content.cloneNode(true).firstElementChild;
  const error = node.querySelector(".error");
  const note = node.querySelector("textarea");
  // Separato da error: una scelta riuscita non deve nascondere una nota non salvata.
  const noteError = node.querySelector(".note-error");
  const regenerate = node.querySelector(".regenerate");
  const label = `Rigenera (${count} nuove)`;

  /** Ridisegna le varianti; la nota no, per non perdere ciò che l'utente sta scrivendo. */
  function update(next) {
    element = next;
    const chosen = element.variants.filter((v) => v.chosen);
    node.querySelector(".status").textContent = element.mode === "pick-many"
      ? `${chosen.length} scelte su ${element.variants.length}`
      : chosen.length ? `scelta la #${chosen[0].n}` : "da scegliere";
    // Il ridisegno toglierebbe il fuoco a chi usa la tastiera: si rimette sulla stessa variante.
    const picks = () => [...node.querySelectorAll(".pick")];
    const focused = picks().indexOf(document.activeElement);
    node.querySelector(".variants").replaceChildren(...element.variants.map((v) => variantNode(element, v, pick)));
    if (focused >= 0) picks()[focused]?.focus();
    done.set(element.id, chosen.length > 0);
    showProgress();
  }

  // Scelte e note partono una dopo l'altra: clic veloci non si sovrascrivono a vicenda.
  let queue = Promise.resolve();
  function enqueue(action, errorNode) {
    queue = queue.then(async () => {
      try {
        update(await action());
        showError(errorNode, "");
      } catch (e) {
        showError(errorNode, e.message);
      }
    });
  }

  /** Sceglie la variante o, se era già scelta, toglie la scelta. */
  function pick(file) {
    enqueue(() => {
      const chosen = !element.variants.find((v) => v.file === file).chosen;
      return request("/api/select", { element: element.id, file, chosen });
    }, error);
  }

  node.querySelector("h2").textContent = element.id;
  note.value = element.note;
  let savedNote = element.note;
  const showUnsaved = () => { node.querySelector(".unsaved").hidden = note.value === savedNote; };
  note.addEventListener("input", showUnsaved);
  node.querySelector(".save-note").addEventListener("click", () => {
    enqueue(async () => {
      const text = note.value;
      const next = await request("/api/note", { element: element.id, note: text });
      // Ciò che si è scritto durante il salvataggio resta segnato come non salvato.
      savedNote = text;
      showUnsaved();
      return next;
    }, noteError);
  });

  regenerate.textContent = label;
  // Le immagini di un dataset o di una prova hanno richieste diverse tra loro: il server non le rigenera.
  regenerate.hidden = element.mode === "pick-many";
  regenerate.addEventListener("click", async () => {
    regenerate.disabled = true;
    showError(error, "");
    try {
      for (let i = 1; i <= count; i++) {
        regenerate.textContent = `Genero ${i} di ${count}…`;
        update(await request("/api/regenerate", { element: element.id }));
      }
    } catch (e) {
      showError(error, e.message);
    }
    regenerate.disabled = false;
    regenerate.textContent = label;
  });

  update(element);
  return node;
}

/** Carica lo stato e costruisce la pagina. */
async function start() {
  try {
    const state = await request("/api/state");
    document.title = `${state.project} · scelta delle varianti`;
    byId("project").textContent = state.project;
    byId("elements").replaceChildren(...state.elements.map((e) => elementNode(e, state.variants)));
  } catch (e) {
    showError(byId("error"), e.message);
  }
}

start();
