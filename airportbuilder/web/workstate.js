/* Zwischenstand je Reiter: Knopf „Speichern“, Statusbanner über der Überschrift, „Letzten Stand öffnen“
   und das Zurücksetzen aller Reiter. Jeder Reiter meldet sich mit registerArea an. */
"use strict";

const WORK = new Map();                 // Bereich -> Zustand
const WORK_TITLE = { airport: "Flughafen", orthos: "Orthos", landmarks: "Landmarken", route: "Route", tools: "Tools" };
const WORK_BANNER = {
  unsaved: ["nicht gespeichert", "o"], saved: ["gespeichert aber nicht erzeugt", "o"],
  erzeugt: ["erzeugt, noch nicht importiert", "o"], importiert: ["Import abgeschlossen", "g"],
};

/* ready(): „Speichern“ ist möglich. dump(): Stand als JSON-fähiges Objekt. load(data): Stand herstellen,
   load(null) setzt den Reiter auf Anfang. phase(): "leer" | "offen" | "erzeugt" | "importiert".
   Wahlweise: key() liefert einen Text über die Eingaben, jede Änderung daran gilt als touch(area).
   save(): läuft vor dem Speichern (der Flughafen schreibt dort sein Projekt). */
function registerArea(area, h) {
  const w = { h, dirty: false, fresh: false, phase: "leer", key: h.key?.() ?? "", savedAt: null, busy: false };
  WORK.set(area, w);
  document.addEventListener("DOMContentLoaded", async () => {
    try { w.savedAt = (await api("/api/stand_load", { area })).saved_at; } catch (_) { /* ohne Stand geht es auch */ }
    workDraw();
  });
}
// Nach jeder Änderung durch den Nutzer
function touch(area) {
  const w = WORK.get(area);
  if (!w) return;
  w.dirty = true; w.fresh = false;
  workDraw();
}
// Stand einer Änderung unter „Änderungen“ als Phase
function changePhase(id) {
  const states = (typeof CH === "undefined" ? [] : CH.list.find((c) => c.id === id)?.groups || []).map((g) => g.state);
  return states.includes("erzeugt") ? "erzeugt" : states.includes("importiert") ? "importiert" : "offen";
}
function workLook(area, w) {
  if (w.busy) return;                                  // der Stand wird gerade hergestellt
  const key = w.h.key?.() ?? "";
  if (key !== w.key) { w.key = key; w.dirty = true; w.fresh = false; }
  const phase = w.h.phase();
  if (phase === w.phase) return;
  w.phase = phase;
  if (phase === "importiert") w.fresh = true;
  // Erzeugt oder importiert, ohne dass sich sonst etwas geändert hat: Der gespeicherte Stand soll die Änderung kennen
  if ((phase === "erzeugt" || phase === "importiert") && w.savedAt && !w.dirty && w.h.ready()) workSave(area).catch((e) => logLine("FEHLER: " + e.message));
}
function workKind(w) {
  if (w.phase === "leer") return "";
  if (w.phase === "importiert" && (w.fresh || !w.dirty)) return "importiert";
  if (w.dirty) return "unsaved";
  return w.phase === "offen" ? "saved" : w.phase;
}
function workDraw() {
  for (const [area, w] of WORK) workLook(area, w);
  for (const button of document.querySelectorAll("[data-save]")) {
    const w = WORK.get(button.dataset.save), off = !w || !w.h.ready();
    if (button.disabled !== off) button.disabled = off;
  }
  for (const banner of document.querySelectorAll("[data-banner]")) {
    const w = WORK.get(banner.dataset.banner), [text, colour] = WORK_BANNER[w ? workKind(w) : ""] || ["", ""];
    const cls = `work-banner ${colour}${text ? "" : " hidden"}`;
    if (banner.textContent !== text) banner.textContent = text;
    if (banner.className !== cls) banner.className = cls;
  }
  for (const button of document.querySelectorAll("[data-restore]")) {
    const w = WORK.get(button.dataset.restore);
    button.classList.toggle("hidden", !w || !w.savedAt || w.phase !== "leer" || w.busy);
  }
}
async function workSave(area) {
  const w = WORK.get(area);
  if (!w || !w.h.ready()) return false;
  const key = w.h.key?.() ?? "";
  await w.h.save?.();
  const data = w.h.dump();
  w.savedAt = (await api("/api/stand_save", { area, data })).saved_at;
  // Was während des Speicherns geändert wurde, bleibt ungespeichert
  if ((w.h.key?.() ?? "") === key) { w.key = key; w.dirty = false; }
  workDraw();
  return true;
}
async function workOpen(area) {
  const w = WORK.get(area);
  if (!w || w.busy) return;
  w.busy = true; workDraw();
  let ok = false;
  try {
    const d = await api("/api/stand_load", { area, restore: true });
    if (!d.data) { w.savedAt = null; alert("Es gibt keinen lesbaren gespeicherten Stand."); }
    else { await w.h.load(d.data); ok = true; }
  } catch (e) {
    logLine("FEHLER: " + e.message);
    alert("Der letzte Stand ließ sich nicht öffnen: " + e.message);
    try { await w.h.load(null); } catch (_) { /* der Reiter bleibt, wie er ist */ }
  } finally {
    w.busy = false;
    w.key = w.h.key?.() ?? "";
    w.phase = ok ? w.h.phase() : "leer";
    w.dirty = w.fresh = false;
    workDraw();
  }
}
// Reiter mit Arbeit, die seit dem letzten Speichern geändert wurde
function workUnsaved() {
  workDraw();
  return [...WORK].filter(([, w]) => w.dirty && workKind(w) === "unsaved" && w.h.ready()).map(([area]) => area);
}
// Alle Reiter auf Anfang. Gespeicherte Stände, X-Plane und „Änderungen“ bleiben, wie sie sind.
async function finishAll() {
  closeOverlays();
  for (const [area, w] of WORK) {
    w.busy = true;
    try { await w.h.load(null); }
    catch (e) { logLine(`FEHLER beim Zurücksetzen von ${WORK_TITLE[area] || area}: ${e.message}`); }
    w.busy = false;
    w.key = w.h.key?.() ?? "";
    w.phase = w.h.phase(); w.dirty = w.fresh = false;
  }
  workDraw();
}

document.addEventListener("click", async (e) => {
  const save = e.target.closest?.("[data-save]"), restore = e.target.closest?.("[data-restore]");
  if (save && !save.disabled) {
    try { if (await workSave(save.dataset.save)) logLine(`${WORK_TITLE[save.dataset.save]}: Stand gespeichert.`); }
    catch (x) { logLine("FEHLER: " + x.message); alert(x.message); }
  } else if (restore) await workOpen(restore.dataset.restore);
});
// Was sich ohne Meldung ändert (Auftrag fertig, Import), zeigt der nächste Blick
setInterval(workDraw, 400);
for (const type of ["click", "change", "input"]) document.addEventListener(type, () => setTimeout(workDraw));
window.addEventListener("ab-nav", () => setTimeout(workDraw));
window.addEventListener("ab-changes", () => setTimeout(workDraw));
