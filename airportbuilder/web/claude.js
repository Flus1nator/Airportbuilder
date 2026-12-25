/* „Claude um Hilfe bitten“: Chat rechts neben dem Baukasten (window.AB_claude).
   Braucht api() aus app.js und goArea() aus nav.js. Texte kommen nur über textContent in die Seite. */
"use strict";

(() => {
  const C = { opts: null, root: null, ui: {}, chat: null, set: false, outcome: [], busy: false, timer: 0, gen: 0, sig: "", bodies: "" };

  const make = (tag, props = {}, kids = []) => {
    const e = Object.assign(document.createElement(tag), props);
    e.append(...kids);
    return e;
  };
  const button = (text, className, onclick) => make("button", { type: "button", textContent: text, className, onclick });

  function build() {
    if (C.root) return;
    const u = C.ui;
    u.back = button("← Zurück zum Baukasten", "btn cl-back", () => { const back = C.opts?.onBack; close(); back?.(); });
    u.fresh = button("Neuer Chat", "btn tiny", () => start());
    u.log = make("div", { className: "cl-log", role: "log" });
    u.wait = make("div", { className: "cl-wait hidden", role: "status" });
    u.send = button("Senden", "btn primary cl-send", send);
    u.input = make("textarea", { rows: 2, placeholder: "Was soll Claude ändern?", maxLength: 8000 });
    u.input.setAttribute("aria-label", "Nachricht an Claude");
    u.input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    });
    u.photos = make("input", { type: "checkbox" });
    u.photoRow = make("label", { className: "check small cl-photos hidden" }, [u.photos, " Fotos mitsenden (höchstens 4)"]);
    u.setup = make("div", { className: "cl-setup hidden" }, [
      make("p", { textContent: "Damit Claude helfen kann, braucht das Programm deinen eigenen API-Schlüssel von Anthropic. Abgerechnet wird dort nach Nutzung, unabhängig von einem Claude-Abo. Den Schlüssel trägst du in den Einstellungen unter „Claude“ ein." }),
      button("Schlüssel in den Einstellungen eintragen", "btn primary", toSettings)]);
    u.compose = make("div", { className: "cl-compose" }, [u.photoRow, make("div", { className: "cl-row" }, [u.input, u.send]),
      make("div", { className: "muted small", textContent: "Enter sendet, Umschalt+Enter beginnt eine neue Zeile" })]);
    C.root = make("aside", { className: "cl-root hidden", tabIndex: -1 }, [
      make("div", { className: "cl-head" }, [make("div", { className: "cl-bar" }, [u.back, u.fresh]),
        make("h2", { textContent: "Claude um Hilfe bitten" }),
        make("div", { className: "muted small", textContent: "Claude sieht dein Modell im Baukasten und schlägt Änderungen vor" })]),
      u.log, u.wait, u.setup, u.compose,
      make("div", { className: "cl-note muted small", textContent: "Deine Nachricht und das Modell gehen an Anthropic, abgerechnet über deinen API-Schlüssel. Anthropic speichert Anfragen bis zu 30 Tage." })]);
    C.root.setAttribute("aria-label", "Claude um Hilfe bitten");
    C.root.addEventListener("keydown", (e) => e.stopPropagation());      // keine Kurzbefehle des Editors auslösen
    document.body.append(C.root);
    window.addEventListener("resize", place);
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

  // Die Einstellungen liegen unter dem Baukasten: ihn solange ausblenden, mit Knopf zurück.
  function toSettings() {
    const opts = C.opts, editor = document.querySelector("#pb-root:not(.hidden)");
    close();
    if (editor) {
      editor.classList.add("hidden");
      document.querySelector(".cl-return")?.remove();
      const ret = button("← Zurück zum Baukasten", "btn primary cl-return", () => {
        ret.remove();
        editor.classList.remove("hidden");
        window.dispatchEvent(new Event("resize"));
        open(opts);
      });
      document.body.append(ret);
    }
    goArea("settings");
    const box = document.getElementById("setg-claude");
    if (box) box.open = true;
    document.getElementById("set-claude")?.focus();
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
      }
      C.outcome.push({ id: p.id, used });
      row.remove();
      state.textContent = used ? "Eingesetzt" : "Verworfen";
    };
    row.append(button("Einsetzen", "btn accent", () => decide(true)), button("Verwerfen", "btn", () => decide(false)));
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
    C.chat = null; C.outcome = [];
    C.ui.log.replaceChildren();
    waiting(false);
    C.ui.setup.classList.add("hidden");
    try {
      const d = await api("/api/claude_open", {});
      if (gen !== C.gen) return;
      C.chat = d.chat; C.set = d.set;
      add("claude", d.greeting);
    } catch (e) {
      if (gen !== C.gen) return;
      C.set = true;
      add("error", e.message);
    }
    C.ui.setup.classList.toggle("hidden", C.set);
    C.ui.compose.classList.toggle("hidden", !C.set);
    if (C.set) C.ui.input.focus();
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
      const d = await api("/api/claude_send", { chat: C.chat, text, recipe, outcome, photos });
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
    document.querySelector(".cl-return")?.remove();
    const u = C.ui;
    u.back.textContent = "← " + (opts.backLabel || "Zurück zum Baukasten");
    u.photoRow.classList.toggle("hidden", !(opts.photos?.() || []).length);
    show(true);
    const r = opts.getRecipe(), sig = signature(r), bodies = JSON.stringify(r.bodies);
    const same = C.chat && C.set && ((sig && sig === C.sig) || bodies === C.bodies);
    C.sig = sig; C.bodies = bodies;
    if (same) u.input.focus();
    else { u.photos.checked = false; start(); }
  }

  function close() {
    if (!C.root || C.root.classList.contains("hidden")) return;
    try { const r = C.opts.getRecipe(); C.sig = signature(r); C.bodies = JSON.stringify(r.bodies); } catch { C.sig = C.bodies = ""; }
    show(false);
  }

  // ------------------------------------------------------------------ Einstellungen
  const el = (id) => document.getElementById(id);
  let saving = Promise.resolve();

  function status(d, text = "", bad = false) {
    if (d) {
      el("setg-claude-sub").textContent = d.set ? "Eingerichtet" : "Kein Schlüssel";
      el("set-claude-clear").classList.toggle("hidden", !d.set);
      el("set-claude").placeholder = d.set ? `Gespeichert (${d.hint})` : "Schlüssel einfügen";
    }
    el("set-claude-status").textContent = text;
    el("set-claude-status").classList.toggle("cl-bad", bad);
  }

  async function settings() {
    if (!el("set-claude")) return;
    try { status(await api("/api/claude_key", {}), el("set-claude-status").textContent); }
    catch (e) { status(null, e.message, true); }
  }

  function save() {
    const key = el("set-claude").value.trim();
    if (!key) return saving;
    saving = api("/api/claude_key", { key }).then((d) => {
      el("set-claude").value = "";
      status(d, "Schlüssel gespeichert.");
      return true;
    }, (e) => { status(null, e.message, true); return false; });
    return saving;
  }

  function wire() {
    if (!el("set-claude")) return;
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

  window.AB_claude = { open, close, settings };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", wire);
  else wire();
})();
