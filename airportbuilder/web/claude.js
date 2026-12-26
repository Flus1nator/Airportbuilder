/* „Claude um Hilfe bitten“: Chat rechts neben dem Baukasten (window.AB_claude), auf drei Wegen:
   Prompt kopieren, Claude Desktop oder API-Schlüssel. Es gilt immer genau der in den Einstellungen gewählte.
   Braucht api() und S aus app.js und goArea() aus nav.js. Texte kommen nur über textContent in die Seite. */
"use strict";

(() => {
  const C = { opts: null, root: null, ui: {}, chat: null, set: false, outcome: [], busy: false, timer: 0, gen: 0, sig: "", bodies: "",
    way: "prompt", last: "", bridge: "", sent: "", seen: "", poll: 0 };
  const WAYS = { prompt: "Prompt kopieren", desktop: "Claude Desktop", api: "API-Schlüssel" };
  const NOTES = {
    prompt: "Das Programm sendet nichts. Du entscheidest, was du bei Claude einfügst.",
    desktop: "Der Chat läuft in Claude Desktop. Fragst du dort nach dem Gebäude, bekommt Claude Modell, Standort, Fotos und ein Luftbild. Claude Desktop gibt es für Windows und macOS, für Linux nennt Anthropic solche Erweiterungen nicht.",
    api: "Deine Nachricht, das Modell und sein Standort gehen an Anthropic, abgerechnet über deinen API-Schlüssel. Anthropic speichert Anfragen bis zu 30 Tage.",
  };
  const chosenWay = () => (Object.hasOwn(WAYS, S.settings?.claude_way) ? S.settings.claude_way : "prompt");

  const make = (tag, props = {}, kids = []) => {
    const e = Object.assign(document.createElement(tag), props);
    e.append(...kids);
    return e;
  };
  const button = (text, className, onclick, id = "") => make("button", { type: "button", textContent: text, className, onclick, ...(id && { id }) });
  const actions = (...kids) => make("div", { className: "cl-acts" }, kids);

  function build() {
    if (C.root) return;
    const u = C.ui;
    u.back = button("← Zurück zum Baukasten", "btn cl-back", () => { const back = C.opts?.onBack; hide(); back?.(); }, "cl-back");
    u.fresh = button("Neuer Chat", "btn tiny", () => start(), "cl-new");
    u.way = make("span");
    u.log = make("div", { className: "cl-log", role: "log", id: "cl-log" });
    u.wait = make("div", { className: "cl-wait hidden", role: "status" });
    buildApi();
    buildPrompt();
    buildDesktop();
    u.setup = make("div", { className: "cl-setup hidden" }, [
      make("p", { textContent: "Damit Claude helfen kann, braucht das Programm deinen eigenen API-Schlüssel von Anthropic. Abgerechnet wird dort nach Nutzung, unabhängig von einem Claude-Abo. Den Schlüssel trägst du in den Einstellungen unter „Claude“ ein." }),
      button("Schlüssel in den Einstellungen eintragen", "btn primary", toSettings, "cl-setup-key")]);
    u.compose = make("div", { className: "cl-compose" });
    u.note = make("div", { className: "cl-note muted small" });
    C.root = make("aside", { className: "cl-root hidden", tabIndex: -1 }, [
      make("div", { className: "cl-head" }, [make("div", { className: "cl-bar" }, [u.back, u.fresh]),
        make("h2", { textContent: "Claude um Hilfe bitten" }),
        make("div", { className: "muted small", textContent: "Claude sieht dein Modell im Baukasten und schlägt Änderungen vor" }),
        make("div", { className: "cl-way" }, [u.way, button("in den Einstellungen ändern", "cl-link", toSettings, "cl-change")])]),
      u.log, u.wait, u.setup, u.compose, u.note]);
    C.root.setAttribute("aria-label", "Claude um Hilfe bitten");
    C.root.addEventListener("keydown", (e) => e.stopPropagation());      // keine Kurzbefehle des Editors auslösen
    document.body.append(C.root);
    window.addEventListener("resize", place);
  }

  function wishBox() {
    const input = make("textarea", { id: "cl-wish", rows: 2, placeholder: "Was soll Claude ändern?", maxLength: 8000 });
    input.setAttribute("aria-label", "Was soll Claude ändern?");
    return input;
  }

  function buildApi() {
    const u = C.ui;
    u.send = button("Senden", "btn primary cl-send", send, "cl-send");
    u.input = wishBox();
    u.input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    });
    u.photos = make("input", { type: "checkbox", id: "cl-with-photos" });
    u.photoRow = make("label", { className: "check small cl-photos hidden" }, [u.photos, " Fotos mitsenden (höchstens 4)"]);
    u.apiBox = [u.photoRow, make("div", { className: "cl-row" }, [u.input, u.send]),
      make("div", { className: "muted small", textContent: "Enter sendet, Umschalt+Enter beginnt eine neue Zeile" })];
  }

  // Prompt kopieren: erst den Wunsch, dann den ganzen Text zum Ansehen und Ändern, oder die Antwort einfügen
  function buildPrompt() {
    const u = C.ui;
    u.wish = wishBox();
    u.prompt = make("textarea", { id: "cl-prompt", rows: 15, spellcheck: false });
    u.answer = make("textarea", { id: "cl-answer", rows: 4, placeholder: "Antwort hier einfügen (Strg+V)" });
    u.wishView = [make("div", { className: "cl-row" }, [u.wish]), actions(
      button("Prompt anzeigen", "btn primary", showPrompt, "cl-show"),
      button("Antwort einfügen", "btn", () => view("pasteView", u.answer), "cl-paste"))];
    u.promptView = [make("label", { htmlFor: "cl-prompt", textContent: "Dieser Text geht an Claude. Du kannst ihn ändern." }), u.prompt, actions(
      button("Kopieren", "btn primary", copyPrompt, "cl-copy"),
      button("Fotos speichern", "btn", savePhotos, "cl-photos"),
      button("Zurück", "btn", () => view("wishView", u.wish), "cl-prompt-back"))];
    u.pasteView = [make("label", { htmlFor: "cl-answer", textContent: "Antwort von Claude" }), u.answer, actions(
      button("Übernehmen", "btn primary", readAnswer, "cl-read"),
      button("Abbrechen", "btn", () => view("wishView", u.wish), "cl-cancel"))];
  }

  function buildDesktop() {
    const u = C.ui;
    u.state = make("div", { className: "small", id: "cl-state", role: "status" });
    const step = (...kids) => make("li", {}, kids);
    u.desktopBox = [make("ol", { className: "cl-steps small" }, [
      step("Beim ersten Mal und nach einem Update des Airportbuilders: die Erweiterung speichern.", make("br"),
        button("Erweiterung speichern", "btn tiny", saveExtension, "cl-ext")),
      step("Danach in Claude Desktop unter Einstellungen → Erweiterungen → Erweiterte Einstellungen auf „Erweiterung installieren“ klicken und Airportbuilder.mcpb wählen. Ein Doppelklick auf die Datei reicht unter Windows nicht."),
      step("In Claude Desktop schreiben, was sich ändern soll, zum Beispiel: „Lies das Gebäude im Airportbuilder und bau es nach den Fotos nach.“"),
      step("Den Vorschlag hier einsetzen oder verwerfen.")]), u.state];
  }

  function view(name, focus) {
    C.ui.compose.replaceChildren(...C.ui[name]);
    focus?.focus();
  }

  // Ein Aufruf für die Wege ohne Schlüssel: Fehler erscheinen im Verlauf, veraltete Antworten fallen weg
  async function ask(path, body) {
    const gen = C.gen;
    try {
      const d = await api(path, body);
      return gen === C.gen ? d : null;
    } catch (e) {
      if (gen === C.gen) add("error", e.message);
      return null;
    }
  }

  const recipeNow = () => structuredClone(C.opts.getRecipe());
  const placeNow = () => C.opts.place?.() || {};
  // Alles, was Claude Desktop sieht: ändert es sich, wird das Gebäude neu gemeldet
  const stateKey = (r) => JSON.stringify([r.bodies, r.photos, r.site, r.name, placeNow()]);

  async function showPrompt() {
    const wish = C.ui.wish.value.trim();
    if (wish || !C.last) {
      const d = await ask("/api/claude_prompt", { recipe: recipeNow(), place: placeNow(), wish });
      if (!d) return;
      C.ui.prompt.value = d.prompt;
    } else C.ui.prompt.value = C.last;
    view("promptView", C.ui.prompt);
    C.ui.prompt.setSelectionRange(0, 0);             // von vorn lesen, nicht beim Schema am Ende
    C.ui.prompt.scrollTop = 0;
  }

  async function toClipboard(box) {
    try { await navigator.clipboard.writeText(box.value); return true; }
    catch {                                          // ältere Fenster ohne diese Schnittstelle
      box.focus(); box.select();
      return document.execCommand("copy");
    }
  }

  async function copyPrompt() {
    const u = C.ui, wish = u.wish.value.trim();
    if (!await toClipboard(u.prompt)) { add("error", "Kopieren ging nicht. Markiere den Text und drücke Strg+C."); return; }
    if (wish) add("user", wish);
    add("claude", "Der Prompt ist kopiert. Füge ihn bei Claude ein, häng die Fotos an und kopiere die Antwort.");
    C.last = u.prompt.value;
    u.wish.value = "";
    view("wishView");
  }

  async function savePhotos() {
    const r = recipeNow();
    const d = await ask("/api/claude_photos", { photos: (C.opts.photos?.() || []).map((p) => p.id), name: r.name });
    if (!d || !d.count) return;
    const what = d.count === 1 ? "1 Foto ist" : `${d.count} Fotos sind`;
    add("claude", d.chosen ? `${what} gespeichert.` : `${what} gespeichert in ${d.folder}`);
  }

  async function readAnswer() {
    const recipe = recipeNow();
    const d = await ask("/api/claude_answer", { recipe, text: C.ui.answer.value });
    if (!d) return;
    C.ui.answer.value = "";
    view("wishView");
    propose("Die Antwort ist eingelesen.", d, JSON.stringify(recipe.bodies));
  }

  function propose(text, p, sentBodies) {
    const bubble = add("claude", text);
    bubble.append(card(p, sentBodies));
    for (const n of p.notes || []) bubble.append(make("p", { className: "muted small", textContent: n }));
    C.ui.log.scrollTop = C.ui.log.scrollHeight;
  }

  async function saveExtension() {
    const d = await ask("/api/claude_extension", {});
    if (d?.file) add("claude", d.chosen ? "Airportbuilder.mcpb ist gespeichert." : `Airportbuilder.mcpb ist gespeichert in ${d.file}`);
  }

  // ------------------------------------------------------------------ Claude Desktop: Gebäude melden, Vorschläge abholen
  async function bridgeOpen() {
    const recipe = recipeNow(), sent = JSON.stringify(recipe.bodies), seen = stateKey(recipe);
    const d = await api("/api/bridge/open", { recipe, place: placeNow(), id: C.bridge });
    C.bridge = d.id; C.sent = sent; C.seen = seen;
  }

  function bridgeClose() {
    clearTimeout(C.poll);
    const id = C.bridge;
    C.bridge = C.sent = "";
    if (id) api("/api/bridge/open", { recipe: null, id }).catch(() => {});          // Programm schon beendet: nichts zu tun
  }

  const watching = () => C.way === "desktop" && !C.root.classList.contains("hidden");

  async function watch() {
    clearTimeout(C.poll);
    const gen = C.gen, turn = C.turn = (C.turn || 0) + 1;
    try {
      if (!C.bridge || stateKey(C.opts.getRecipe()) !== C.seen) await bridgeOpen();
      const d = await api("/api/bridge/poll", { id: C.bridge });
      if (!d.open) C.bridge = "";                    // Programm neu gestartet: beim nächsten Mal wieder melden
      else if (!C.ui.state.textContent) C.ui.state.textContent = "Das Gebäude ist für Claude Desktop geöffnet. Warte auf einen Vorschlag …";
      for (const p of d.proposals) {
        C.ui.state.textContent = "Vorschlag ist angekommen.";
        propose("Aus Claude Desktop ist ein Vorschlag angekommen.", p, C.sent);
      }
    } catch { /* Programm gerade nicht erreichbar: weiter versuchen */ }
    if (gen === C.gen && turn === C.turn && watching()) C.poll = setTimeout(watch, 1000);
  }

  function place() {
    if (!C.root || C.root.classList.contains("hidden")) return;
    C.root.style.top = (document.querySelector(".topbar")?.offsetHeight || 0) + "px";
    C.root.style.bottom = (document.querySelector(".logbar")?.offsetHeight || 0) + "px";
  }

  function show(on) {
    C.root.classList.toggle("hidden", !on);
    document.body.classList.toggle("cl-open", on);
    place();
    window.dispatchEvent(new Event("resize"));          // die 3D-Ansicht passt ihre Breite an
  }

  // Die Einstellungen sind ein anderer Reiter: Der Baukasten wird geparkt, ein Knopf führt zurück.
  function toSettings() {
    const opts = C.opts, editor = document.querySelector("#pb-root:not(.hidden)"), from = NAV.area;
    hide();
    if (editor) {
      document.querySelector(".cl-return")?.remove();
      const ret = button("← Zurück zum Baukasten", "btn primary cl-return", () => {
        ret.remove();
        goArea(from);
        open(opts);
      }, "cl-return");
      document.body.append(ret);
    }
    goArea("settings");
    const box = document.getElementById("setg-claude");
    if (box) box.open = true;
    (C.way === "api" ? document.getElementById("set-claude") : document.querySelector(`input[name="claude-way"][value="${C.way}"]`))?.focus();
  }

  function add(who, text) {
    const bubble = make("div", { className: "cl-msg cl-" + who });
    for (const part of String(text).split(/\n{2,}/)) if (part.trim()) bubble.append(make("p", { textContent: part.trim() }));
    C.ui.log.append(bubble);
    C.ui.log.scrollTop = C.ui.log.scrollHeight;
    return bubble;
  }

  function card(p, sentBodies) {
    const state = make("div", { className: "muted small" });
    const row = make("div", { className: "cl-actions" });
    const decide = (used) => {
      if (used) {
        const now = C.opts.getRecipe();
        if (JSON.stringify(now.bodies) !== sentBodies
          && !confirm("Das Modell wurde seit deiner Anfrage geändert. Der Vorschlag ersetzt diese Änderungen. Trotzdem einsetzen?")) return;
        try { C.opts.apply({ ...now, bodies: structuredClone(p.recipe.bodies) }); }
        catch (e) { add("error", e.message); return; }
        C.bodies = JSON.stringify(C.opts.getRecipe().bodies);
        C.last = "";                                 // der alte Prompt beschreibt das Gebäude nicht mehr
      }
      C.outcome.push({ id: p.id, used });
      row.remove();
      state.textContent = used ? "Eingesetzt" : "Verworfen";
    };
    const use = button("Einsetzen", "btn accent", () => decide(true)), drop = button("Verwerfen", "btn", () => decide(false));
    use.dataset.use = drop.dataset.drop = p.id || "";
    row.append(use, drop);
    // Auf Wunsch gleich einsetzen, aber nie mit Hinweis und nie über eine Änderung von Hand hinweg
    if (S.settings?.claude_auto && !(p.notes || []).length && JSON.stringify(C.opts.getRecipe().bodies) === sentBodies) queueMicrotask(() => decide(true));
    return make("div", { className: "cl-card" }, [make("p", { textContent: p.summary }), row, state]);
  }

  function waiting(on) {
    C.busy = on;
    clearInterval(C.timer);
    C.ui.send.disabled = C.ui.fresh.disabled = on;
    C.ui.wait.classList.toggle("hidden", !on);
    if (!on) return;
    const from = Date.now();
    const tick = () => { C.ui.wait.textContent = `Claude überlegt … ${Math.round((Date.now() - from) / 1000)} s`; };
    tick();
    C.timer = setInterval(tick, 1000);
  }

  async function start() {
    const gen = ++C.gen;
    C.chat = null; C.outcome = []; C.last = "";
    C.ui.log.replaceChildren();
    waiting(false);
    C.ui.setup.classList.add("hidden");
    C.ui.compose.replaceChildren();
    for (const box of [C.ui.input, C.ui.wish, C.ui.prompt, C.ui.answer, C.ui.state]) box[box === C.ui.state ? "textContent" : "value"] = "";
    try {
      const d = await api("/api/claude_open", {});
      if (gen !== C.gen) return;
      C.chat = d.chat; C.set = C.way !== "api" || d.set;
      add("claude", d.greeting);
    } catch (e) {
      if (gen !== C.gen) return;
      C.set = true;
      add("error", e.message);
    }
    C.ui.setup.classList.toggle("hidden", C.set);
    C.ui.compose.classList.toggle("hidden", !C.set);
    if (!C.set) return;
    if (C.way === "api") view("apiBox", C.ui.input);
    else if (C.way === "prompt") view("wishView", C.ui.wish);
    else { view("desktopBox"); watch(); }
  }

  async function send() {
    const text = C.ui.input.value.trim();
    if (!text || C.busy || !C.chat) return;
    const gen = C.gen, outcome = C.outcome.slice();
    let recipe;
    try { recipe = structuredClone(C.opts.getRecipe()); } catch (e) { add("error", e.message); return; }
    const photos = C.ui.photos.checked ? (C.opts.photos?.() || []).slice(0, 4).map((p) => p.id) : [];
    const mine = add("user", text);
    C.ui.input.value = "";
    waiting(true);
    try {
      const d = await api("/api/claude_send", { chat: C.chat, text, recipe, place: placeNow(), outcome, photos });
      if (gen !== C.gen) return;
      C.outcome.splice(0, outcome.length);
      const bubble = add("claude", d.reply);
      for (const p of d.proposals || []) bubble.append(card(p, JSON.stringify(recipe.bodies)));
      C.ui.log.scrollTop = C.ui.log.scrollHeight;
    } catch (e) {
      if (gen !== C.gen) return;
      mine.classList.add("cl-failed");                 // nicht angekommen: Text zum erneuten Senden zurück
      if (!C.ui.input.value) C.ui.input.value = text;
      add("error", e.message);
    }
    waiting(false);
  }

  // Dasselbe Gebäude wie beim Schließen? Dann bleibt der Verlauf stehen.
  function signature(r) {
    const ids = (r.photos || []).map((p) => p.id).join(",");
    return r.name || ids ? `${r.name}|${r.category}|${ids}` : "";
  }

  function open(opts) {
    build();
    C.opts = opts;
    if (C.way !== chosenWay()) { bridgeClose(); C.chat = null; C.way = chosenWay(); }
    C.ui.way.textContent = `Weg: ${WAYS[C.way]}`;
    C.ui.note.textContent = NOTES[C.way];
    document.querySelector(".cl-return")?.remove();
    const u = C.ui;
    u.back.textContent = "← " + (opts.backLabel || "Zurück zum Baukasten");
    u.photoRow.classList.toggle("hidden", !(opts.photos?.() || []).length);
    show(true);
    const r = opts.getRecipe(), sig = signature(r), bodies = JSON.stringify(r.bodies);
    const same = C.chat && C.set && ((sig && sig === C.sig) || bodies === C.bodies);
    C.sig = sig; C.bodies = bodies;
    if (!same) { u.photos.checked = false; bridgeClose(); start(); }
    else if (C.way === "api") u.input.focus();
    else if (C.way === "desktop") watch();
  }

  // Panel zu, Gebäude bleibt im Baukasten offen
  function hide() {
    clearTimeout(C.poll);
    if (!C.root || C.root.classList.contains("hidden")) return;
    try { const r = C.opts.getRecipe(); C.sig = signature(r); C.bodies = JSON.stringify(r.bodies); } catch { C.sig = C.bodies = ""; }
    show(false);
  }

  // Der Baukasten wird mit seinem Reiter geparkt: Panel ausblenden, das Gespräch bleibt
  function park() {
    if (!C.root || C.root.classList.contains("hidden")) return false;
    clearTimeout(C.poll);
    C.root.classList.add("hidden");
    document.body.classList.remove("cl-open");
    return true;
  }
  function unpark() {
    show(true);
    if (C.way === "desktop") watch();
  }

  // Der Baukasten schließt: Claude Desktop hat dann kein Gebäude mehr
  function close() {
    hide();
    bridgeClose();
  }

  // ------------------------------------------------------------------ Einstellungen
  const el = (id) => document.getElementById(id);
  let saving = Promise.resolve(), savingKey = "";

  // app.js füllt die Einstellungen manchmal, bevor wire() gelaufen ist: den Hinweis erst bei Bedarf anlegen
  function extensionHint() {
    if (!el("claude-ext-hint")) {
      el("claude-ways").after(make("div", { id: "claude-ext-hint", className: "muted small",
        textContent: "Die Erweiterung speicherst du im Baukasten unter „Claude um Hilfe bitten“ oder im Fenster „Mit Claude“." }));
    }
    return el("claude-ext-hint");
  }

  function showWay() {
    const way = chosenWay();
    const radio = document.querySelector(`input[name="claude-way"][value="${way}"]`);
    if (radio) radio.checked = true;
    el("setg-claude-sub").textContent = WAYS[way];
    el("claude-key-box").classList.toggle("hidden", way !== "api");
    extensionHint().classList.toggle("hidden", way !== "desktop");
    if (el("claude-auto")) el("claude-auto").checked = !!S.settings?.claude_auto;
  }

  async function chooseWay(e) {
    try {
      const d = await api("/api/settings", { claude_way: e.target.value });
      S.settings = d.settings;
    } catch (ex) { alert(ex.message); }
    showWay();
  }

  function status(d, text = "", bad = false) {
    if (d) {
      el("set-claude-clear").classList.toggle("hidden", !d.set);
      el("set-claude").placeholder = d.set ? `Gespeichert (${d.hint})` : "Schlüssel einfügen";
    }
    el("set-claude-status").textContent = text;
    el("set-claude-status").classList.toggle("cl-bad", bad);
  }

  async function settings() {
    if (!el("set-claude")) return;
    showWay();
    try { status(await api("/api/claude_key", {}), el("set-claude-status").textContent); }
    catch (e) { status(null, e.message, true); }
  }

  function save() {
    const key = el("set-claude").value.trim();
    if (!key || key === savingKey) return saving;      // Feld verlassen und „Testen“ sind ein Klick, gespeichert wird einmal
    savingKey = key;
    saving = api("/api/claude_key", { key }).then((d) => {
      el("set-claude").value = "";
      status(d, "Schlüssel gespeichert.");
      return true;
    }, (e) => { status(null, e.message, true); return false; }).finally(() => { if (savingKey === key) savingKey = ""; });
    return saving;
  }

  function wire() {
    if (!el("set-claude")) return;
    for (const r of document.querySelectorAll('input[name="claude-way"]')) r.addEventListener("change", chooseWay);
    el("claude-auto").addEventListener("change", async (e) => {
      try { S.settings = (await api("/api/settings", { claude_auto: e.target.checked })).settings; }
      catch (ex) { alert(ex.message); }
      showWay();
    });
    el("set-claude").addEventListener("change", save);
    el("set-claude-test").addEventListener("click", async () => {
      if (await (el("set-claude").value.trim() ? save() : saving) === false) return;
      status(null, "Wird geprüft …");
      el("set-claude-test").disabled = true;
      try { await api("/api/claude_test", {}); status(null, "Der Schlüssel funktioniert."); }
      catch (e) { status(null, e.message, true); }
      el("set-claude-test").disabled = false;
    });
    el("set-claude-clear").addEventListener("click", async () => {
      try { status(await api("/api/claude_key", { clear: true }), "Schlüssel entfernt."); el("set-claude").value = ""; saving = Promise.resolve(); }
      catch (e) { status(null, e.message, true); }
    });
    settings();
  }

  window.AB_claude = { WAYS, chosenWay, open, close, park, unpark, settings, sent: () => C.sent, reported: () => C.seen };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", wire);
  else wire();
})();
