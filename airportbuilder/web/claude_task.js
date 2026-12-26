/* „Mit Claude“: Fenster für Aufträge aus jedem Reiter (window.AB_task). Links Auftrag und Weg, rechts das Ergebnis.
   Jeder Reiter meldet seine Art mit AB_task.register an. Je Reiter gibt es einen Auftrag, er läuft beim Reiterwechsel weiter.
   Braucht api() und S aus app.js, NAV aus nav.js und AB_claude aus claude.js. Texte kommen nur über textContent in die Seite. */
"use strict";

(() => {
  const KINDS = new Map();              // Bereich -> { kind, ready, ref, take, hide }
  const T = new Map();                  // Bereich -> { open, key, task, greeting, parts, wish, prompt, answer, off, undo, tried, shot, said, busy }
  const el = (id) => document.getElementById("ct-" + id);
  const make = (tag, props = {}, kids = []) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
  const RUN = ["läuft", "frage"];
  let timer = 0;

  /* area: Reiter. kind: Name der Art im Programm (claude_tasks.KINDS). ready(): Knopf „Mit Claude“ ist möglich.
     ref(): Angaben, die den Auftrag bestimmen (JSON-fähig). take(result, objects): Ergebnis von „Übernehmen“ in den Reiter setzen;
     liefert eine Funktion, die genau das wieder zurücknimmt. hide: true blendet das Fenster nach „Übernehmen“ aus.
     data(): schickt dem Programm vor dem Öffnen und Starten den Stand des Reiters. Er gehört nicht zu ref. */
  function register(area, h) { KINDS.set(area, { ready: () => true, ref: () => ({}), ...h }); buttons(); }
  function buttons() {
    for (const b of document.querySelectorAll("[data-task]")) {
      const h = KINDS.get(b.dataset.task), off = !h || !h.ready();
      if (b.disabled !== off) b.disabled = off;
    }
  }
  const here = () => T.get(NAV.area);
  const running = (t) => !!t?.task && RUN.includes(t.task.state) && t.started;
  const wayNow = (t) => (t.started && t.task ? t.task.way : window.AB_claude.chosenWay());

  async function open(area = NAV.area, more = {}) {
    const h = KINDS.get(area);
    if (!h || !h.ready()) return;
    const sent = Promise.resolve(h.data?.());
    sent.catch(() => {});               // wird unten abgewartet; beim Wiederöffnen genügt der alte Stand
    const ref = { ...h.ref(), ...more.ref }, key = JSON.stringify(ref), old = T.get(area);
    if (old?.task && old.key === key) { old.open = true; if (more.wish) old.wish = more.wish; show(); return; }
    if (old && running(old) && !confirm("Hier läuft noch ein anderer Auftrag. Er wird beendet. Fortfahren?")) { old.open = true; show(); return; }
    const t = { open: true, key, area, task: null, greeting: "", parts: [], wish: more.wish || "", prompt: "", answer: "", off: new Set(), chosen: new Map(),
      undo: [], tried: new Set(), shot: "", image: null, said: [], busy: true, started: false };
    T.set(area, t);
    show();
    try {
      await sent;
      const d = await api("/api/task_open", { kind: h.kind, ref, wish: more.wish || "" });
      if (T.get(area) !== t) return;
      Object.assign(t, { task: d.task, greeting: d.greeting, parts: d.parts, wish: d.wish, busy: false });
      show();
      el("wish").focus();
    } catch (e) {
      if (T.get(area) !== t) return;
      T.delete(area); show(); alert(e.message);
    }
  }

  // Das Fenster gehört zum Reiter: beim Wechsel verschwindet es, der Auftrag läuft weiter
  function show() {
    const t = here(), on = !!t?.open;
    el("root").classList.toggle("hidden", !on);
    if (on) { fill(t); draw(t); }
    watch();
  }
  // Eingabefelder nur beim Öffnen und nach einem Schritt füllen, nie während jemand tippt
  function fill(t) {
    el("wish").value = t.wish; el("prompt").value = t.prompt; el("answer").value = t.answer;
    el("parts").replaceChildren(...t.parts.map((p) => {
      const box = make("input", { type: "checkbox", checked: !t.off.has(p.key) });
      box.addEventListener("change", () => { if (box.checked) t.off.delete(p.key); else t.off.add(p.key); });
      return make("label", { className: "check" }, [box, make("span", { textContent: p.label })]);
    }));
  }
  function say(t, who, text) { t.said.push([who, text]); if (t === here()) draw(t); }

  const NOTES = {
    prompt: "Das Programm sendet nichts. Du entscheidest, was du bei Claude einfügst.",
    desktop: "Claude Desktop liest den Auftrag, sobald du dort danach fragst. Das Ergebnis erscheint hier.",
    api: "Auftrag, Angaben und Bilder gehen an Anthropic, abgerechnet über deinen API-Schlüssel. Anthropic speichert Anfragen bis zu 30 Tage.",
  };
  function draw(t) {
    const k = t.task, way = wayNow(t), run = running(t), objects = k?.objects || [];
    el("title").textContent = "Mit Claude" + (k ? `: ${k.title}` : "");
    el("way").textContent = `Weg: ${window.AB_claude.WAYS[way]}`;
    el("note").textContent = NOTES[way];
    const lines = [["claude", t.greeting], ...t.said, ...(k?.text || []).map((x) => ["claude", x])].filter(([, x]) => x);
    const log = el("log"), sig = JSON.stringify(lines);
    if (log.dataset.sig !== sig) {
      log.dataset.sig = sig;
      log.replaceChildren(...lines.map(([who, x]) => make("div", { className: `cl-msg cl-${who}` }, [make("p", { textContent: x })])));
      log.scrollTop = log.scrollHeight;
    }
    const waits = run && k.way === "api";
    el("start").textContent = t.busy ? "Angaben werden gesammelt …" : waits ? "Claude arbeitet …" : t.started ? (way === "api" ? "Weiteren Wunsch senden" : "Auftrag neu starten") : "Auftrag starten";
    el("start").disabled = t.busy || waits || !k;
    el("prompt-box").classList.toggle("hidden", !(t.started && way === "prompt"));
    el("desktop-box").classList.toggle("hidden", !(t.started && way === "desktop"));
    el("count").textContent = !k ? "" : objects.length || t.started ? (k.total ? `${k.item} ${objects.length} von ${Math.max(k.total, objects.length)}` : `${objects.length} ${k.items}`)
      + (run && k.way !== "prompt" ? (k.way === "desktop" && !k.read ? ", warte auf Claude Desktop" : ", Claude arbeitet") : "") : "Noch nichts";
    el("bar").classList.toggle("hidden", !k?.total || !t.started);
    if (k?.total) { el("bar").max = Math.max(k.total, objects.length); el("bar").value = objects.length; }
    const trouble = [k?.problem, k?.rest, k?.old && "Die Erweiterung in Claude Desktop ist zu alt für Aufträge. Speichere sie links noch einmal und installiere sie neu.",
      k?.state === "frage" && "Claude hat schon viele Runden gearbeitet. Soll es weitergehen? Das kostet weiter Guthaben."].filter(Boolean).join(" ");
    el("problem").textContent = trouble; el("problem").classList.toggle("hidden", !trouble);
    el("more").classList.toggle("hidden", k?.state !== "frage");
    list(t, objects);
    const bad = k?.rejected || [];
    el("bad").classList.toggle("hidden", !bad.length);
    el("bad").querySelector("summary").textContent = `${bad.length} abgelehnt`;
    el("bad").querySelector("ul").replaceChildren(...bad.map((r) => make("li", { textContent: `${r.name}: ${r.reason}` })));
    el("shot").classList.toggle("hidden", !t.image);
    if (t.image) { el("img").src = t.image.src; el("img").alt = t.image.alt; }
    const u = k?.usage || {}, sent = (u.input_tokens || 0) + (u.cache_read_input_tokens || 0) + (u.cache_creation_input_tokens || 0);
    el("usage").textContent = sent ? `Verbraucht: ${sent.toLocaleString("de-DE")} Token gelesen, ${(u.output_tokens || 0).toLocaleString("de-DE")} geschrieben` : "Danach wie gewohnt: ansehen, erzeugen, importieren.";
    el("undo").classList.toggle("hidden", !t.undo.length);
    el("stop").textContent = run || !objects.length ? "Abbrechen" : "Verwerfen";
    el("take").disabled = t.taking || !picked(t).length;
  }
  const isOn = (t, o) => !o.applied && (t.chosen.get(o.id) ?? !o.flag);
  const picked = (t) => (t.task?.objects || []).filter((o) => isOn(t, o)).map((o) => o.id);
  function list(t, objects) {
    const sig = JSON.stringify([objects, [...t.chosen], t.shot]);
    if (el("list").dataset.sig === sig) return;
    el("list").dataset.sig = sig;
    el("list").replaceChildren(...objects.map((o) => {
      const box = make("input", { type: "checkbox", checked: o.applied || isOn(t, o), disabled: o.applied });
      box.setAttribute("aria-label", `${o.name} übernehmen`);
      box.addEventListener("change", () => { t.chosen.set(o.id, box.checked); draw(t); });
      const name = make("button", { type: "button", className: "ct-name", textContent: o.name });
      name.addEventListener("click", () => look(t, o));
      const state = o.applied ? ["übernommen", "own"] : o.flag ? [o.flag, "noted"] : ["fertig", "free"];
      return make("li", { className: t.shot === o.id ? "on" : "" }, [box, name, make("span", { className: `pill ${state[1]}`, textContent: state[0] }),
        ...(o.notes.length ? [make("div", { className: "ct-notes muted small", textContent: o.notes.join(" ") })] : [])]);
    }));
  }
  async function look(t, o) {
    t.shot = o.id; t.image = null; draw(t);
    KINDS.get(t.area).look?.(o);
    if (!o.model) return;
    try {
      const d = await api("/api/task_view", { id: t.task.id, object: o.id });
      if (t.shot !== o.id) return;
      t.image = { src: `data:${d.image.type};base64,${d.image.data}`, alt: d.image.caption };
    } catch (e) { say(t, "error", e.message); }
    if (t === here()) draw(t);
  }

  // Ein Aufruf zum Auftrag: Fehler stehen im Fenster, veraltete Antworten fallen weg
  async function call(t, path, body = {}) {
    try {
      const d = await api(path, { id: t.task.id, ...body });
      if (T.get(t.area) !== t) return null;
      if (d.task) t.task = d.task;
      return d;
    } catch (e) { say(t, "error", e.message); return null; }
  }
  async function start() {
    const t = here(), wish = el("wish").value.trim();
    if (!t?.task || t.busy) return;
    t.wish = wish; t.busy = true; draw(t);
    try { await KINDS.get(t.area).data?.(); }
    catch (e) { t.busy = false; say(t, "error", e.message); return; }
    const d = await call(t, "/api/task_start", { wish, without: [...t.off] });
    t.busy = false;
    if (d) {
      t.started = true; t.prompt = d.prompt || ""; t.answer = "";
      say(t, "user", wish);
      if (t === here()) { fill(t); el("prompt").scrollTop = 0; }
    }
    if (t === here()) draw(t);
    watch();
  }
  async function read() {
    const t = here(), text = el("answer").value;
    const d = await call(t, "/api/task_answer", { text });
    if (d) { t.answer = ""; if (t === here()) el("answer").value = ""; await auto(t); }
    if (t === here()) draw(t);
  }
  async function copy() {
    const t = here(), box = el("prompt");
    let ok = true;
    try { await navigator.clipboard.writeText(box.value); }
    catch { box.focus(); box.select(); ok = document.execCommand("copy"); }
    say(t, ok ? "claude" : "error", ok ? "Der Text ist kopiert. Füge ihn bei Claude ein, häng die Bilder an und kopiere die Antwort."
      : "Kopieren ging nicht. Markiere den Text und drücke Strg+C.");
  }

  // Einsetzen: Das Programm bereitet vor, der Reiter setzt ein. Je Aufruf ein Schritt für „Rückgängig“.
  async function take(t, ids) {
    if (t.taking || !ids.length) return false;
    t.taking = true; draw_(t);
    const objects = t.task.objects.filter((o) => ids.includes(o.id));
    const d = await call(t, "/api/task_apply", { ids });
    let ok = !!d;
    if (d) {
      try { t.undo.push({ ids: d.ids, back: await KINDS.get(t.area).take(d.result, objects) }); }
      catch (e) { ok = false; await call(t, "/api/task_apply", { ids: d.ids, undo: true }); say(t, "error", e.message); }
    }
    t.taking = false; draw_(t);
    return ok;
  }
  async function undo() {
    const t = here(), step = t.undo[t.undo.length - 1];
    if (!step || t.taking) return;
    t.taking = true;
    try {
      await step.back?.();
      t.undo.pop();
      for (const id of step.ids) { t.tried.add(id); t.chosen.set(id, false); }       // nicht gleich wieder von selbst einsetzen
      await call(t, "/api/task_apply", { ids: step.ids, undo: true });
    } catch (e) { say(t, "error", e.message); }
    t.taking = false; draw_(t);
  }
  const draw_ = (t) => { if (t === here() && t.open) draw(t); };
  async function auto(t) {
    if (!S.settings?.claude_auto) return;
    for (const o of t.task?.objects || []) {
      if (o.applied || o.flag || o.notes.length || t.tried.has(o.id)) continue;
      t.tried.add(o.id);
      await take(t, [o.id]);
    }
  }

  async function stop() {
    const t = here();
    if (running(t)) { await call(t, "/api/task_stop"); return draw_(t); }
    if ((t.task?.objects || []).some((o) => !o.applied) && !confirm("Das Ergebnis dieses Auftrags verwerfen?")) return;
    drop(t.area);
  }
  // Auftrag ganz beenden, zum Beispiel wenn der Flughafen geschlossen wird. Ohne Angabe: alle.
  function drop(area) {
    for (const [a, t] of [...T]) {
      if (area && a !== area) continue;
      T.delete(a);
      if (t.task) api("/api/task_stop", { id: t.task.id, close: true }).catch(() => {});        // Programm schon beendet: nichts zu tun
    }
    show();
  }

  function watch() {
    clearTimeout(timer);
    if ([...T.values()].some((t) => running(t) && t.task.way !== "prompt" || t.started && t.task?.way === "desktop")) timer = setTimeout(poll, 1000);
  }
  async function poll() {
    for (const t of [...T.values()]) {
      if (!t.started || !t.task || t.task.way === "prompt" || !running(t) && t.task.way !== "desktop") continue;
      try {
        const d = await api("/api/task_poll", { id: t.task.id });
        if (T.get(t.area) !== t) continue;
        if (d.task) { t.task = d.task; await auto(t); }
        else { t.started = false; t.task.state = "gestoppt"; t.task.problem = "Das Programm wurde neu gestartet. Bitte den Auftrag neu öffnen."; }
      } catch { /* Programm gerade nicht erreichbar: weiter versuchen */ }
      draw_(t);
    }
    watch();
  }

  document.addEventListener("click", (e) => { const b = e.target.closest?.("[data-task]"); if (b && !b.disabled) open(b.dataset.task); });
  window.addEventListener("ab-nav", show);
  setInterval(buttons, 400);
  el("root").addEventListener("keydown", (e) => e.stopPropagation());              // keine Kurzbefehle der Karte auslösen
  el("wish").addEventListener("input", () => { const t = here(); if (t) t.wish = el("wish").value; });
  el("prompt").addEventListener("input", () => { const t = here(); if (t) t.prompt = el("prompt").value; });
  el("answer").addEventListener("input", () => { const t = here(); if (t) t.answer = el("answer").value; });
  el("start").addEventListener("click", start);
  el("copy").addEventListener("click", copy);
  el("read").addEventListener("click", read);
  el("images").addEventListener("click", async () => {
    const t = here(), d = await call(t, "/api/task_images");
    if (d?.count) say(t, "claude", `${d.count === 1 ? "1 Bild ist" : `${d.count} Bilder sind`} gespeichert${d.chosen ? "." : ` in ${d.folder}`}`);
  });
  el("ext").addEventListener("click", async () => {
    const t = here(), d = await call(t, "/api/claude_extension");
    if (d?.file) say(t, "claude", d.chosen ? "Airportbuilder.mcpb ist gespeichert." : `Airportbuilder.mcpb ist gespeichert in ${d.file}`);
  });
  el("more").addEventListener("click", async () => { const t = here(); await call(t, "/api/task_answer", { more: true }); draw_(t); watch(); });
  el("take").addEventListener("click", async () => {
    const t = here();
    if (await take(t, picked(t)) && KINDS.get(t.area).hide) { t.open = false; show(); }
  });
  el("undo").addEventListener("click", undo);
  el("stop").addEventListener("click", stop);
  el("close").addEventListener("click", () => { here().open = false; show(); });
  el("settings").addEventListener("click", () => {
    goArea("settings");
    const box = document.getElementById("setg-claude");
    if (box) box.open = true;
  });

  window.AB_task = { register, open, drop, state: (area = NAV.area) => T.get(area)?.task || null, running: () => [...T.values()].some(running) };
})();
