/* Airportbuilder – Oberfläche (Leaflet + Geoman). */
"use strict";

const TOKEN = window.AB_TOKEN;
const COLORS = {
  hangar: "#4f9dff", terminal: "#c77dff", office: "#00c2c7", commercial: "#3fbf7f",
  industrial: "#f0b429", residential: "#ff7b7b", small: "#9aa3b2", tower: "#ff5ad1", generic: "#b0b8c8",
};
const S = {
  categories: {}, heights: {}, settings: {},
  layout: null, project: null, ortho: [],
  bLayers: new Map(),       // building id -> L.Polygon
  selected: null, editing: null,
  dirty: false, logNext: 0, placing: null, group: "",
};

// ------------------------------------------------------------------ Hilfen
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// Zahl für die Anzeige: deutsches Komma, höchstens eine Nachkommastelle
const num1 = (v) => Number(v).toLocaleString("de-DE", { maximumFractionDigits: 1 });
// fetch scheitert nur, wenn der Server nicht antwortet (beendet oder abgestürzt)
let JOB = null;               // Vorgang, der sich abbrechen lässt: { id, ctl, why }
async function serverFetch(path, opt) {
  try { return await fetch(path, opt); } catch (_) { if (opt?.signal?.aborted) throw new Stopped(opt.signal.reason); throw new Error("Der Airportbuilder läuft nicht mehr. Bitte neu starten."); }
}
class Stopped extends Error {}
async function api(path, body) {
  const opt = body === undefined ? { headers: { "X-Token": TOKEN } }
    : { method: "POST", headers: { "X-Token": TOKEN, "Content-Type": "application/json" }, body: JSON.stringify(body) };
  if (JOB && /^\/api\/(packs|trees|bridges)/.test(path)) {
    if (JOB.asked) throw new Stopped("Abgebrochen. Es wurde nichts geändert.");
    opt.headers["X-Job"] = JOB.id; opt.signal = JOB.ctl.signal;
  }
  const r = await serverFetch(path, opt);
  const data = await r.json().catch(() => ({}));
  if (data.stopped) throw new Stopped(data.error);
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}
function busy(on, text) {
  $("#busy").classList.toggle("hidden", !on);
  if (text) $("#busy-text").textContent = text;
}
function logLine(msg) {
  const el = $("#log");
  el.textContent += msg + "\n";
  el.scrollTop = el.scrollHeight;
  $("#log-last").textContent = msg;
}
// Unbehandelte Fehler sonst nirgends zu sehen: ins Protokoll schreiben und es aufklappen
function showUiError(err, text) {
  logLine(`Fehler in der Oberfläche: ${err?.message || text || err}`);
  $("#log").classList.remove("hidden");
}
window.addEventListener("error", (e) => showUiError(e.error, e.message));
window.addEventListener("unhandledrejection", (e) => showUiError(e.reason));
async function readLog() {
  const since = S.logNext;
  try {
    const d = await api(`/api/log?since=${since}`);
    if (S.logNext !== since) return;                 // inzwischen begann etwas Neues, diese Zeilen gehören zum Alten
    if (d.next < since) { S.logNext = 0; return readLog(); }
    d.lines.forEach(logLine);
    S.logNext = d.next;
  } catch (_) { /* egal */ }
}
// Nie zwei Abfragen zugleich: Auf langsamen Rechnern stauten sie sich, belegten alle Verbindungen und zeigten Zeilen doppelt
let polling = null;
async function pollLog() {
  while (polling) await polling;
  polling = readLog().finally(() => { polling = null; });
  await polling;
}
async function withBusy(text, fn, stoppable = false) {
  const before = JOB, job = stoppable ? { id: Math.random().toString(36).slice(2), ctl: new AbortController() } : null;
  busy(true, text);
  JOB = job;
  $("#busy-stop").classList.toggle("hidden", !job);
  const timer = setInterval(() => polling || pollLog(), 700), watch = job && setInterval(() => watchJob(job, text), 3000);
  try { return await fn(); }
  catch (e) {
    if (e instanceof Stopped && !job?.late) return void logLine(e.message);
    logLine("FEHLER: " + e.message); alert(e.message);
  } finally { clearInterval(timer); clearInterval(watch); JOB = before; $("#busy-stop").classList.toggle("hidden", !JOB); await pollLog(); busy(false); }
}
// Der Server bricht an der nächsten Stelle ab. Hängt er, wartet die Oberfläche nicht länger auf ihn.
function stopJob(job, why) {
  api("/api/work_stop", { job: job.id }).catch(() => {});
  $("#busy-text").textContent = "Wird abgebrochen …";
  setTimeout(() => job.ctl.abort(why), job.late ? 0 : 5000);
}
async function watchJob(job, text) {
  const s = await api("/api/work_state", { job: job.id }).catch(() => null);
  if (!s || JOB !== job || job.asked) return;
  if (s.step) $("#busy-text").textContent = `${text} ${s.step}`;
  if (s.idle <= s.limit) return;
  job.asked = job.late = true;
  stopJob(job, `Seit ${Math.round(s.limit / 60)} Minuten kein Fortschritt${s.step ? ` (${s.step})` : ""}. Der Vorgang wurde abgebrochen, an X-Plane ist nichts geändert.`);
}
$("#busy-stop").addEventListener("click", () => { if (JOB) { JOB.asked = true; stopJob(JOB, "Abgebrochen. Es wurde nichts geändert."); } });
function setDirty(v = true) {
  S.dirty = v;
  if (v) { S.imported = false; touch("airport"); }
  setTimeout(reportUnsaved);
  if (v) scheduleXpPreview();
  $("#dirty").textContent = v ? "● ungespeichert" : "";
  if (v) S.builtNote = "";
  drawAirportBar();
}
function hint(text) {
  const h = $("#map-hint");
  h.textContent = text || "";
  h.classList.toggle("hidden", !text);
  $("#map").classList.toggle("modal-mode", !!text && !window.RT?.drawing);      // Flughafen-Marker fangen dann keine Klicks ab; beim Zeichnen werden sie zu Wegpunkten
}

// ------------------------------------------------------------------ Karte
const map = L.map("map", { zoomControl: true, maxZoom: 21, preferCanvas: false }).setView([51.3, 7.5], 8);
const baseOsm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 21, maxNativeZoom: 19, attribution: "© OpenStreetMap-Mitwirkende", className: "osm-dim",
});
const baseNone = L.layerGroup();
baseOsm.addTo(map);
const orthoGroup = L.layerGroup().addTo(map);
const layoutGroup = L.layerGroup().addTo(map);
const labelGroup = L.layerGroup().addTo(map);
const signGroup = L.layerGroup().addTo(map);
const pointGroup = L.layerGroup().addTo(map);
const buildingGroup = L.featureGroup().addTo(map);
const highlightGroup = L.layerGroup().addTo(map);
const xpGroup = L.layerGroup().addTo(map);
const importGroup = L.layerGroup().addTo(map);
const treeGroup = L.layerGroup().addTo(map);
const layerControl = L.control.layers(
  { "OpenStreetMap (online)": baseOsm, "Keine Grundkarte": baseNone },
  { "Luftbilder (Ortho4XP)": orthoGroup, "Airport-Layout": layoutGroup, "Rollweg-Namen": labelGroup,
    "Schilder": signGroup, "Lichter & Objekte": pointGroup, "Gebäude": buildingGroup,
    "So baut X-Plane (Vorschau)": xpGroup, "Importierte Modelle": importGroup, "Baumflächen": treeGroup },
  { collapsed: true },
).addTo(map);
L.control.scale({ imperial: false }).addTo(map);
map.pm.setLang("de");
map.pm.setGlobalOptions({ snappable: true, snapDistance: 12, allowSelfIntersection: false });

// Reiter mit eigener Karte: Dort ist der geöffnete Flughafen nur ausgeblendet, er bleibt offen
const airportAway = () => ["orthos", "landmarks", "route", "tools"].includes(NAV.area);
let awayLayers = null;
window.addEventListener("ab-nav", () => {
  if (airportAway() && !awayLayers) {
    stopEditing(); stopPlacing(); if (S.project) stopImportMove();
    map.pm.disableDraw(); map.closePopup();
    if (S.placing || S.placingImport) { S.placing = S.placingImport = null; hint(""); }
    awayLayers = [orthoGroup, layoutGroup, labelGroup, signGroup, pointGroup, buildingGroup, highlightGroup, xpGroup, importGroup, treeGroup].filter((g) => map.hasLayer(g));
    awayLayers.forEach((g) => map.removeLayer(g));
  } else if (!airportAway() && awayLayers) {
    awayLayers.forEach((g) => map.addLayer(g));
    awayLayers = null;
    updateLabelVisibility();
  }
});

function updateLabelVisibility() {
  if (airportAway()) return;
  const z = map.getZoom();
  const show = (g, opt, minZ) => {
    const want = $(opt).checked && z >= minZ;
    if (want && !map.hasLayer(g)) map.addLayer(g);
    if (!want && map.hasLayer(g)) map.removeLayer(g);
  };
  show(labelGroup, "#opt-labels", 15);
  show(signGroup, "#opt-signs", 16);
}
map.on("zoomend", updateLabelVisibility);

// ------------------------------------------------------------------ Layout zeichnen
function drawLayout() {
  layoutGroup.clearLayers(); labelGroup.clearLayers(); signGroup.clearLayers();
  const feats = fieldFeatures();
  const style = {
    boundary: { color: "#8b93a3", weight: 1, dashArray: "4 4", fill: false },
    pavement: { color: "#7a8496", weight: 1, fillColor: "#3a404b", fillOpacity: 0.25 },
    runway: { color: "#dfe3ea", weight: 1.2, fillColor: "#2a2e36", fillOpacity: 0.35 },
    runway_grass: { color: "#8fd18f", weight: 1.2, dashArray: "6 4", fillColor: "#4a7a4a", fillOpacity: 0.15 },
  };
  const order = ["boundary", "pavement", "runway", "line", "taxi_edge"];
  for (const kind of order) {
    for (const f of feats.filter((x) => x.properties.kind === kind)) {
      const p = f.properties;
      if (kind === "line") {
        L.geoJSON(f, { style: { color: p.lit ? "#5fa8ff" : (p.types || []).some((t) => t >= 20 && t < 50) ? "#f4f4f4" : "#f2c744", weight: p.lit ? 2.5 : 1.2, opacity: 0.9 },
          interactive: false }).addTo(layoutGroup);
      } else if (kind === "taxi_edge") {
        L.geoJSON(f, { style: { color: p.runway ? "#ff6b6b" : "#33d6c4", weight: 1.5, dashArray: "6 5", opacity: 0.8 },
          interactive: false }).addTo(layoutGroup);
      } else {
        const st = kind === "runway" && /Gras|Schotter|Kies/.test(p.surface) ? style.runway_grass : style[kind];
        const lyr = L.geoJSON(f, { style: st }).addTo(layoutGroup);
        if (kind === "runway") lyr.bindTooltip(`Runway ${esc(p.name)} (${esc(p.surface)})`, { sticky: true });
        if (kind === "pavement" && p.name) lyr.bindTooltip(esc(p.name), { sticky: true });
      }
    }
  }
  // Rollweg-Namen: je Name höchstens ein Etikett pro ~120 m
  const placed = [];
  for (const f of feats.filter((x) => x.properties.kind === "taxi_edge" && x.properties.name)) {
    const c = f.geometry.coordinates;
    const mid = L.latLng((c[0][1] + c[1][1]) / 2, (c[0][0] + c[1][0]) / 2);
    if (placed.some((q) => q.name === f.properties.name && q.ll.distanceTo(mid) < 120)) continue;
    placed.push({ name: f.properties.name, ll: mid });
    L.tooltip({ permanent: true, direction: "center", className: "twy-label" })
      .setLatLng(mid).setContent(esc(f.properties.name)).addTo(labelGroup);
  }
  for (const f of feats.filter((x) => x.properties.kind === "sign")) {
    const [lon, lat] = f.geometry.coordinates;
    const txt = f.properties.text.replace(/\{@[A-Z],?/g, "").replace(/[{}]/g, " ").trim();
    L.tooltip({ permanent: true, direction: "center", className: "sign-label" })
      .setLatLng([lat, lon]).setContent(esc(txt)).addTo(signGroup);
  }
  updateLabelVisibility();
  renderLayoutTab();
  renderFieldList();
}

// ------------------------------------------------------------------ Luftbilder
function drawOrtho() {
  orthoGroup.clearLayers();
  for (const o of S.ortho) {
    L.imageOverlay(`/ortho/${o.key}.jpg?t=${TOKEN}`, o.bounds, { opacity: 1, interactive: false,
      attribution: "Luftbild: lokale Ortho4XP-Kacheln" }).addTo(orthoGroup);
  }
  if (S.ortho.length && map.hasLayer(baseOsm)) { /* OSM bleibt darunter als Rand */ }
}

// ------------------------------------------------------------------ X-Plane-Vorschau
// Zeigt, welche Fläche die gewählte X-Plane-Facade tatsächlich bebaut (Hallen und Garagen
// haben eine feste Breite und werden entlang der Längsachse gesetzt).
let xpTimer = null;
function scheduleXpPreview() {
  clearTimeout(xpTimer);
  xpTimer = setTimeout(refreshXpPreview, 700);
}
async function refreshXpPreview() {
  if (!S.project) return;
  try {
    const project = S.project, d = await api("/api/placement", { project });
    if (S.project !== project) return;                   // inzwischen geschlossen oder gewechselt
    S.xp = d.items || {};
    showHeading();
    S.replaced = new Set(d.replaced || []);
    S.baseHidden = new Set(d.base_hidden || []); S.baseReplaces = d.base_replaces || {};
    renderBase(d.base);
    for (const b of S.project.buildings) {
      const lyr = S.bLayers.get(b.id);
      if (lyr && (S.replaced.has(b.id) || S.baseHidden.has(b.id))) lyr.setStyle({ dashArray: "2 4", fillOpacity: 0.05 });
      else if (lyr) lyr.setStyle(bStyle(b, b.id === S.selected));
    }
    drawXpOutlines();
    showXpNote();
  } catch (e) { logLine("Vorschau: " + e.message); }
}
function drawXpOutlines() {
  xpGroup.clearLayers();
  for (const [id, it] of Object.entries(S.xp || {})) {
    const b = findB(id);
    if (b && !inGroup(b) && id !== S.selected) continue;
    for (const ring of it.outlines || []) {
      L.polygon(ringToLatLngs(ring), { color: "#ffb347", weight: 1.5, dashArray: "5 4", fill: false, interactive: false }).addTo(xpGroup);
    }
  }
}
function showXpNote() {
  const el = $("#be-xp");
  if (!el) return;
  const b = findB(S.selected);
  const it = b && S.xp ? S.xp[b.id] : null;
  const hidden = b && !b.excluded && S.baseHidden && S.baseHidden.has(b.id);
  const swapped = b && S.baseReplaces && S.baseReplaces[b.id];
  $("#be-base").classList.toggle("hidden", !(hidden || swapped));
  $("#be-base").textContent = hidden ? "Als Alternative verwenden" : "Original wieder verwenden";
  el.textContent = b && b.excluded ? "Wird nicht gebaut."
    : hidden ? "Wird nicht gebaut: hier steht die Ausgangsszenerie oder ein eigenes Gebäude."
    : (b && S.replaced && S.replaced.has(b.id)) ? "Wird durch ein importiertes Modell ersetzt."
    : (it ? it.note : "");
}

// ------------------------------------------------------------------ Ausgangsszenerie
// S.project.base = {kind, pack, fill_gaps, choices}; choices[Schlüssel] = "alt" | "removed"
function drawBaseSources() {
  const cur = `${S.project.base.kind}|${S.project.base.pack || ""}`;
  $("#base-source").innerHTML = S.baseSources.map((s) => {
    const v = `${s.kind}|${s.pack}`;
    return `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(s.title)}</option>`;
  }).join("");
  $("#base-fill").checked = S.project.base.fill_gaps ?? S.project.base.kind !== "custom";
  $("#base-card").classList.remove("hidden");
  $("#extra-card").classList.remove("hidden");
  airportInfo();
}
function baseSummary(i) {
  if (!i || i.kind === "none") return "";
  if ((i.problems || []).length) return `Nicht lesbar: ${i.problems.join("; ")}`;
  if (!i.buildings) return "Für diesen Airport stehen dort keine Gebäude.";
  return `${i.buildings} Gebäude, für ${i.matched} gibt es ein erzeugtes Gegenstück. ${i.exchanged} ausgetauscht oder entfernt.`;
}
function renderBase(info) {
  const none = !info || info.kind === "none";
  $("#base-info").textContent = none ? "Es werden nur die erzeugten Gebäude gebaut."
    : baseSummary(info) + (info.kind === "custom" ? " Beim Bauen wird das Paket selbst geändert, das Original wird gesichert." : "");
  $("#base-fill").closest("label").classList.toggle("hidden", none);
  $("#base-3d").classList.toggle("hidden", none);
  $("#base-restore").classList.toggle("hidden", !(info && info.modified));
}
$("#base-source").addEventListener("change", (e) => {
  const i = e.target.value.indexOf("|");
  const kind = e.target.value.slice(0, i), pack = e.target.value.slice(i + 1);
  S.project.base = { ...S.project.base, kind, pack, fill_gaps: kind !== "custom" };
  drawBaseSources(); setDirty();
});
$("#base-fill").addEventListener("change", (e) => { S.project.base.fill_gaps = e.target.checked; setDirty(); });
$("#base-3d").addEventListener("click", () => open3D(null));
$("#base-restore").addEventListener("click", async () => {
  const pack = S.project.base.pack;
  if (!confirm(`„${pack}“ in den Originalzustand zurücksetzen? Deine Auswahl im Projekt bleibt erhalten.`)) return;
  await withBusy("Paket wird zurückgesetzt …", () => api("/api/base_restore", { icao: S.project.icao, pack }));
  refreshXpPreview();
});
// Austausch eines Gebäudes; auch aus der 3D-Vorschau aufgerufen
async function baseChoice(args) {
  const d = await api("/api/base_choice", { project: S.project, ...args });
  S.project.base.choices = d.choices;
  if (d.building && !findB(d.building.id)) { S.project.buildings.push(d.building); addBuildingLayer(d.building); }
  for (const id of d.include) { const b = findB(id); if (b) b.excluded = false; }
  renderBuildingList(); setDirty();
  return d;
}
window.AB_baseChoice = baseChoice;
$("#be-base").addEventListener("click", async () => {
  const id = S.selected;
  if (!id) return;
  try {
    await baseChoice({ action: S.baseHidden.has(id) ? "alt" : "original", building_id: id });
    await refreshXpPreview();
  } catch (err) { alert(err.message); }
});

// ------------------------------------------------------------------ Import (MSFS)
// S.importData[id] = {objects, library, types, old_format}; Bearbeitungen in entry.edits:
// "o:<n>" = umgewandeltes Modell, "l:<n>" = Platzierung eines MSFS-Bibliotheksobjekts.
S.importData = {};
S.impSel = null;          // {eid, kind: "o"|"l", k}
S.impLayers = new Map();  // "eid:o:k" -> Layer
S.libType = null;         // markierte GUID
const IMP_STATE = { excluded: "entfernt", replaced: "ersetzt" };

function impEntry(eid) { return (S.project?.imports || []).find((e) => e.id === eid); }
function impEdit(e, key, create = false) {
  e.edits = e.edits || {};
  if (!e.edits[key] && create) e.edits[key] = {};
  return e.edits[key] || {};
}
function metersPerDeg(lat) { const m = Math.PI * 6371008.8 / 180; return [m * Math.cos(lat * Math.PI / 180), m]; }
// Grundfläche nach Verschieben/Drehen (wie im Backend, Drehung im Uhrzeigersinn)
function movedRing(o, ed) {
  const lon = ed.lon ?? o.lon, lat = ed.lat ?? o.lat, h = ed.heading ?? o.heading ?? 0;
  const d = (h - (o.heading ?? 0)) * Math.PI / 180, c = Math.cos(d), s = Math.sin(d);
  const [mx, my] = metersPerDeg(o.lat), [nx, ny] = metersPerDeg(lat);
  return o.ring.map(([x0, y0]) => {
    const x = (x0 - o.lon) * mx, y = (y0 - o.lat) * my;
    return [lon + (x * c + y * s) / nx, lat + (-x * s + y * c) / ny];
  });
}
function typeOf(e, guid) { return (S.importData[e.id]?.types || []).find((t) => t.guid === guid); }

const typeLabel = (b) => S.subtypes?.[b.category]?.[b.subtype]?.label || S.categories[b.category] || b.category;

function impObjStyle(o, ed, selected) {
  const st = ed.state;
  return { color: selected ? "#ffffff" : st === "excluded" ? "#ff6b6b" : st === "replaced" ? "#f0b429" : "#c77dff",
    weight: selected ? 3 : (o.building ? 2 : 1), fillOpacity: st ? 0.05 : (o.building ? 0.25 : 0.1),
    dashArray: st ? "4 4" : null };
}
function libStyle(t, ed, selected, typeSel) {
  const mapped = t && t.xp;
  const col = ed.state === "excluded" ? "#ff6b6b" : mapped ? "#3fbf7f" : (t && t.label && !t.xp ? "#666" : "#9aa3b2");
  return { radius: selected || typeSel ? 6 : 4, color: selected ? "#ffffff" : typeSel ? "#4f9dff" : col,
    weight: selected || typeSel ? 3 : 1.5, fillColor: col, fillOpacity: ed.state === "excluded" ? 0.15 : 0.8 };
}
function drawImports() {
  importGroup.clearLayers(); S.impLayers.clear();
  for (const e of S.project?.imports || []) {
    if (!e.enabled) continue;
    const d = S.importData[e.id];
    if (!d) continue;
    d.objects.forEach((o, k) => {
      if (o.ring.length < 3) return;
      const ed = impEdit(e, `o:${k}`);
      const sel = S.impSel && S.impSel.eid === e.id && S.impSel.kind === "o" && S.impSel.k === k;
      const poly = L.polygon(ringToLatLngs(movedRing(o, ed)), impObjStyle(o, ed, sel))
        .bindTooltip(`${esc(o.name)} · ${num1(o.height_m)} m (importiert${ed.state ? ", " + IMP_STATE[ed.state] : ""})`, { sticky: true });
      poly.on("click", (ev) => { L.DomEvent.stopPropagation(ev); selectImport(e.id, "o", k); });
      poly.on("pm:dragend", () => {
        const o2 = d.objects[k], ed2 = impEdit(e, `o:${k}`, true);
        const c0 = L.polygon(ringToLatLngs(movedRing(o2, ed2))).getBounds().getCenter();
        const c1 = poly.getBounds().getCenter();
        ed2.lon = (ed2.lon ?? o2.lon) + (c1.lng - c0.lng); ed2.lat = (ed2.lat ?? o2.lat) + (c1.lat - c0.lat);
        setDirty(); showImportEditor();
      });
      poly.addTo(importGroup);
      S.impLayers.set(`${e.id}:o:${k}`, poly);
    });
    if (e.use_library === false) continue;
    d.library.forEach((it, k) => {
      const ed = impEdit(e, `l:${k}`);
      const t = typeOf(e, it.guid);
      const sel = S.impSel && S.impSel.eid === e.id && S.impSel.kind === "l" && S.impSel.k === k;
      const m = L.circleMarker([ed.lat ?? it.lat, ed.lon ?? it.lon], libStyle(t, ed, sel, S.libType === it.guid))
        .bindTooltip(`${esc(libLabel(t, it.guid))}${t && t.xp ? " → " + esc(shortPath(t.xp)) : " (ohne Zuordnung)"}`, { sticky: true });
      m.on("click", (ev) => { L.DomEvent.stopPropagation(ev); selectImport(e.id, "l", k); });
      m.addTo(importGroup);
      S.impLayers.set(`${e.id}:l:${k}`, m);
    });
  }
}
function libLabel(t, guid) { return (t && (t.name || t.label)) || `MSFS-Objekt ${guid.slice(0, 8)}`; }

async function loadImports(force = false) {
  for (const e of S.project?.imports || []) {
    if (S.importData[e.id] && !force) continue;
    try {
      const d = await api("/api/import_data", { entry: e });
      S.importData[e.id] = d;
      if (d.missing) logLine(`Import „${e.title}“ nicht mehr vorhanden – bitte neu importieren.`);
      else if (d.old_format) logLine(`Import „${e.title}“ stammt aus 0.3: für Bibliotheksobjekte und neue Texturen bitte neu importieren.`);
    } catch (err) { logLine("Import: " + err.message); }
  }
  drawImports(); renderImports();
}

function renderImports() {
  const ul = $("#imp-list");
  const list = S.project?.imports || [];
  const at = document.activeElement, act = ul.contains(at) ? at.dataset.act : "", guid = act && at.closest("[data-guid]")?.dataset.guid, eid = act && at.closest("li.card").dataset.id;
  ul.innerHTML = list.map((e) => {
    const s = e.summary || {};
    const d = S.importData[e.id] || { objects: [], types: [] };
    const nEx = Object.values(e.edits || {}).filter((x) => x.state).length;
    const up = Object.keys(s.textures_upgraded || {}).length;
    const types = d.types || [];
    const mapped = types.filter((t) => t.xp).reduce((n, t) => n + t.count, 0);
    const libTotal = types.reduce((n, t) => n + t.count, 0);
    return `<li class="card" data-id="${esc(e.id)}">
      <div class="card-title">${esc(e.title || e.id)}</div>
      <div class="muted small">${s.converted ?? "?"} Modell-Platzierungen aus ${s.models ?? "?"} Modellen${nEx ? `, ${nEx} bearbeitet` : ""}.
        ${up ? `${up} Texturen für XP12 aufbereitet.` : (s.enhanced === false ? "Texturen unverändert." : "")}
        ${(s.textures_failed || []).length ? `${s.textures_failed.length} Texturen nicht lesbar.` : ""}</div>
      ${(s.notes || []).map((n) => `<div class="muted small">${esc(n)}</div>`).join("")}
      <label class="check"><input type="checkbox" data-k="enabled" ${e.enabled ? "checked" : ""}> Beim Bauen verwenden</label>
      <label class="check"><input type="checkbox" data-k="replace_generated" ${e.replace_generated ? "checked" : ""}> Ersetzt erzeugte Gebäude an gleicher Stelle</label>
      <label class="check"><input type="checkbox" data-k="use_library" ${e.use_library !== false ? "checked" : ""}> Zugeordnete Bibliotheksobjekte setzen</label>
      <details ${d.objects.length <= 20 ? "open" : ""}><summary>Modelle (${d.objects.length})</summary>
        <ul class="list obj-list">${d.objects.map((o, k) => {
          const ed = impEdit(e, `o:${k}`);
          return `<li data-obj="${k}" class="${ed.state === "excluded" ? "excluded" : ""}">
            <span class="grow">${esc(o.name)}</span>
            ${ed.state ? `<span class="pill ${ed.state}">${IMP_STATE[ed.state]}</span>` : ""}
            <span class="muted small">${num1(o.height_m)} m</span></li>`;
        }).join("")}</ul></details>
      <details ${types.length ? "open" : ""}><summary>MSFS-Bibliotheksobjekte: ${types.length} Typen, ${mapped} von ${libTotal} zugeordnet</summary>
        ${d.old_format ? `<div class="muted small">Dieser Import stammt aus Version 0.3. Bitte neu importieren, um Bibliotheksobjekte zuzuordnen.</div>` : ""}
        <ul class="lib-types">${types.map((t) => `<li data-guid="${esc(t.guid)}" class="${S.libType === t.guid ? "selected" : ""}">
          <div class="lt-head"><span class="grow" title="${esc(t.guid)}">${esc(libLabel(t, t.guid))}</span>
            <span class="muted small">${t.count}×</span>
            ${t.source ? `<span class="src ${t.source}">${t.source === "eigene" ? "eigene" : "Vorschlag"}</span>` : ""}
            <button class="btn tiny" data-act="show">Zeigen</button></div>
          <input type="text" list="xpobj-list" data-act="xp" placeholder="X-Plane-Objekt wählen … (leer = nicht übertragen)" value="${esc(t.xp || "")}" spellcheck="false">
          <div class="row wrap small">
            <label class="check"><input type="checkbox" data-act="vary" ${t.vary ? "checked" : ""}> Varianten mischen</label>
            <label>Drehung <select data-act="hdg">${[0, 90, 180, 270].map((h) => `<option ${Number(t.heading_offset) === h ? "selected" : ""}>${h}</option>`).join("")}</select>°</label>
            ${t.upgraded_from ? `<span class="muted">alt: ${esc(shortPath(t.upgraded_from))} → XP12</span>` : ""}
            ${t.source === "eigene" ? `<button class="btn tiny" data-act="reset">Zurücksetzen</button>` : ""}
          </div></li>`).join("")}</ul>
      </details>
      <button class="btn tiny danger" data-del="1">Import entfernen</button>
    </li>`;
  }).join("") || `<li class="muted small">Noch nichts importiert.</li>`;
  if (guid) ul.querySelector(`[data-id="${CSS.escape(eid)}"] [data-guid="${CSS.escape(guid)}"] [data-act="${act}"]`)?.focus();     // sonst beginnt die Tabulatortaste wieder oben
}
async function saveLibMapping(eid, guid, patch) {
  const e = impEntry(eid);
  const t = typeOf(e, guid) || {};
  const body = { guid, xp: t.xp || null, vary: !!t.vary, heading_offset: Number(t.heading_offset) || 0,
    name: t.name || "", ...patch };
  try {
    const d = await api("/api/libmap", body);
    for (const dd of Object.values(S.importData)) {
      const tt = (dd.types || []).find((x) => x.guid === guid);
      if (tt) Object.assign(tt, d.mapping);
    }
    drawImports(); renderImports(); scheduleXpPreview();
    logLine(d.mapping.xp ? `Zuordnung gespeichert: ${libLabel(d.mapping, guid)} → ${shortPath(d.mapping.xp)}` : "Zuordnung gespeichert: wird nicht übertragen.");
  } catch (err) { alert(err.message); }
}
$("#imp-list").addEventListener("change", (ev) => {
  const li = ev.target.closest("li.card"); const k = ev.target.dataset.k;
  const e = impEntry(li?.dataset.id);
  if (!e) return;
  if (k) { e[k] = ev.target.checked; setDirty(); drawImports(); return; }
  const tl = ev.target.closest("li[data-guid]");
  if (!tl) return;
  const act = ev.target.dataset.act, guid = tl.dataset.guid;
  if (act === "xp") saveLibMapping(e.id, guid, { xp: ev.target.value.trim() || null, vary: ev.target.value.trim() ? (typeOf(e, guid)?.vary ?? true) : false });
  if (act === "vary") saveLibMapping(e.id, guid, { vary: ev.target.checked });
  if (act === "hdg") saveLibMapping(e.id, guid, { heading_offset: Number(ev.target.value) });
});
$("#imp-list").addEventListener("click", (ev) => {
  const li = ev.target.closest("li.card");
  if (!li) return;
  const eid = li.dataset.id;
  if (ev.target.dataset.del) {
    if (!confirm("Import aus dem Projekt entfernen?")) return;
    S.project.imports = S.project.imports.filter((x) => x.id !== eid);
    S.impSel = null; showImportEditor();
    setDirty(); drawImports(); renderImports(); return;
  }
  const ol = ev.target.closest("li[data-obj]");
  if (ol) { selectImport(eid, "o", Number(ol.dataset.obj), true); return; }
  const tl = ev.target.closest("li[data-guid]");
  if (!tl) return;
  const act = ev.target.dataset.act, guid = tl.dataset.guid;
  if (act === "show") {
    S.libType = S.libType === guid ? null : guid;
    drawImports(); renderImports();
    const d = S.importData[eid];
    const pts = d.library.filter((it) => it.guid === guid).map((it) => [it.lat, it.lon]);
    if (S.libType && pts.length) map.fitBounds(L.latLngBounds(pts), { maxZoom: 18, padding: [80, 80] });
  }
  if (act === "reset") saveLibMapping(eid, guid, { reset: true });
});
$("#btn-import").addEventListener("click", async () => {
  if (!S.project) return alert("Bitte zuerst einen Airport öffnen.");
  const source = $("#imp-path").value.trim();
  if (!source) return;
  if (await window.AB_xpImport(source)) return;            // X-Plane-Paket: Auswahlliste, sonst MSFS
  const d = await withBusy("Szenerie wird umgewandelt, Texturen werden aufbereitet …",
    () => api("/api/import", { icao: S.project.icao, source, enhance: $("#imp-enhance").checked,
                          imports: S.project.imports || [] }));
  if (!d) return;
  // Ein früherer Import desselben Pakets wird ersetzt (nicht doppelt anzeigen).
  const keep = new Set(d.imports.map((e) => e.id));
  for (const id of Object.keys(S.importData)) if (!keep.has(id)) delete S.importData[id];
  if (S.impSel && !keep.has(S.impSel.eid)) { S.impSel = null; showImportEditor(); }
  S.project.imports = d.imports;
  S.importData[d.entry.id] = d;
  setDirty(); drawImports(); renderImports();
  logLine(`Import „${d.entry.title}“: ${d.entry.summary.converted} Objekte übernommen.`);
});
$("#btn-msfs-scan").addEventListener("click", async () => {
  const d = await withBusy("MSFS-Bibliothek wird gelesen (kann einige Minuten dauern) …",
    () => api("/api/msfs_scan", { path: $("#msfs-root").value.trim() }));
  if (!d) return;
  logLine(`${d.names} MSFS-Modellnamen gelesen.`);
  await loadImports(true);
});

function selectImport(eid, kind, k, pan = false) {
  stopImportMove();
  S.impSel = eid ? { eid, kind, k } : null;
  if (eid) selectBuilding(null);
  drawImports(); showImportEditor();
  if (!eid) return;
  go("import");
  const lyr = S.impLayers.get(`${eid}:${kind}:${k}`);
  if (pan && lyr) {
    if (lyr.getBounds) map.fitBounds(lyr.getBounds(), { maxZoom: 19, padding: [80, 80] });
    else map.setView(lyr.getLatLng(), Math.max(map.getZoom(), 18));
  }
}
function currentImp() {
  if (!S.impSel) return null;
  const e = impEntry(S.impSel.eid), d = S.importData[S.impSel.eid];
  if (!e || !d) return null;
  const item = S.impSel.kind === "o" ? d.objects[S.impSel.k] : d.library[S.impSel.k];
  if (!item) return null;
  return { e, d, item, key: `${S.impSel.kind}:${S.impSel.k}`, kind: S.impSel.kind, k: S.impSel.k };
}
function showImportEditor() {
  const c = currentImp();
  $("#io-editor").classList.toggle("hidden", !c);
  if (!c) return;
  const ed = impEdit(c.e, c.key);
  const st = ed.state;
  $("#io-state").textContent = st ? IMP_STATE[st] : "aktiv";
  $("#io-state").className = "pill " + (st || "");
  $("#io-heading").value = Math.round(ed.heading ?? c.item.heading ?? 0);
  if (c.kind === "o") {
    const o = c.item;
    $("#io-title").textContent = o.name;
    $("#io-info").textContent = `Importiertes Modell aus „${c.e.title}“ · Höhe ${num1(o.height_m)} m`
      + (o.building ? " · gilt als Gebäude" : "");
    $("#io-map").textContent = st === "replaced" ? "Wird durch ein Airportbuilder-Gebäude ersetzt (unter „Gebäude“ anpassbar)."
      : st === "excluded" ? "Wird nicht gebaut." : "Wird als umgewandeltes Modell gebaut.";
    $("#io-replace").classList.remove("hidden");
  } else {
    const t = typeOf(c.e, c.item.guid);
    $("#io-title").textContent = libLabel(t, c.item.guid);
    $("#io-info").textContent = `MSFS-Bibliotheksobjekt (${c.item.guid.slice(0, 8)}…), ${t ? t.count : "?"}× in „${c.e.title}“`;
    $("#io-map").textContent = st === "excluded" ? "Wird nicht gebaut."
      : t && t.xp ? `In X-Plane: ${shortPath(t.xp)}${t.vary ? " (mit Varianten)" : ""}` : "Noch keinem X-Plane-Objekt zugeordnet: unten in der Liste wählen.";
    $("#io-replace").classList.add("hidden");
  }
  $("#io-exclude").textContent = st ? "Wieder verwenden" : "Entfernen";
  $("#io-exclude").classList.toggle("danger", !st);
}
function stopImportMove() {
  for (const lyr of S.impLayers.values()) {
    if (lyr.pm && lyr.pm.layerDragEnabled && lyr.pm.layerDragEnabled()) lyr.pm.disableLayerDrag();
    if (lyr.dragging && lyr.dragging.enabled && lyr.dragging.enabled()) lyr.dragging.disable();
  }
  if ($("#io-move").checked) hint("");
  $("#io-move").checked = false;
}
$("#io-move").addEventListener("change", (ev) => {
  const c = currentImp();
  if (!c) return;
  const lyr = S.impLayers.get(`${c.e.id}:${c.key}`);
  if (!lyr) return;
  if (!ev.target.checked) { stopImportMove(); hint(""); return; }
  if (c.kind === "o") lyr.pm.enableLayerDrag();
  else {
    // Kreismarker lassen sich nicht ziehen: nächster Klick auf die Karte setzt den Punkt
    S.placingImport = c;
  }
  hint(c.kind === "o" ? "Modell auf der Karte ziehen. Haken entfernen zum Beenden." : "Klick auf die Karte setzt das Objekt neu. Esc bricht ab.");
});
$("#io-heading").addEventListener("change", (ev) => {
  const c = currentImp();
  if (!c) return;
  impEdit(c.e, c.key, true).heading = ((Number(ev.target.value) % 360) + 360) % 360;
  setDirty(); drawImports();
});
$("#io-exclude").addEventListener("click", () => {
  const c = currentImp();
  if (!c) return;
  const ed = impEdit(c.e, c.key, true);
  if (ed.state) {
    if (ed.state === "replaced") removeReplacement(c);
    delete ed.state;
  } else ed.state = "excluded";
  setDirty(); drawImports(); renderImports(); showImportEditor();
});
function removeReplacement(c) {
  const id = `import:${c.e.id}:${c.k}`;
  const b = findB(id);
  if (b && confirm("Das dafür angelegte Airportbuilder-Gebäude wieder löschen?")) {
    buildingGroup.removeLayer(S.bLayers.get(id)); S.bLayers.delete(id);
    S.project.buildings = S.project.buildings.filter((x) => x.id !== id);
    renderBuildingList();
  }
}
$("#io-replace").addEventListener("click", async () => {
  const c = currentImp();
  if (!c || c.kind !== "o") return;
  try {
    const d = await api("/api/import_replace", { project: S.project, entry_id: c.e.id, index: c.k });
    impEdit(c.e, c.key, true).state = "replaced";
    let target = null;
    if (d.building) {
      S.project.buildings.push(d.building);
      addBuildingLayer(d.building);
      target = d.building.id;
      logLine(`„${c.item.name}“ wird durch ein Airportbuilder-Gebäude ersetzt (${S.categories[d.building.category]}). Typ, Höhe und Facade jetzt im Gebäude-Editor anpassen.`);
    } else {
      target = d.existing[0];
      logLine(`„${c.item.name}“ entfernt: das erzeugte Gebäude an dieser Stelle wird wieder gebaut.`);
    }
    setDirty(); drawImports(); renderImports(); renderBuildingList();
    S.impSel = null; showImportEditor();
    if (target) selectBuilding(target, true);
  } catch (err) { alert(err.message); }
});
$("#io-3d").addEventListener("click", () => {
  const c = currentImp();
  if (c) open3D(`imp:${c.e.id}:${c.key}`);
});

// ------------------------------------------------------------------ Gebäude
function bStyle(b, selected) {
  const col = COLORS[b.category] || COLORS.generic;
  return { color: selected ? "#ffffff" : col, weight: selected ? 3 : 1.5, fillColor: col,
    fillOpacity: b.excluded ? 0.05 : 0.35, dashArray: b.excluded ? "4 4" : null };
}
function ringToLatLngs(ring) { return ring.map(([lon, lat]) => [lat, lon]); }
function latLngsToRing(lls) {
  const arr = Array.isArray(lls[0]) ? lls[0] : lls;
  return arr.map((p) => [Number(p.lng.toFixed(8)), Number(p.lat.toFixed(8))]);
}
function addBuildingLayer(b) {
  const poly = L.polygon(ringToLatLngs(b.ring), bStyle(b, false));
  poly.buildingId = b.id;
  poly.on("click", (e) => { L.DomEvent.stopPropagation(e); selectBuilding(b.id); });
  poly.bindTooltip(() => `${esc(b.name || typeLabel(b))} · ${num1(b.height_m)} m`, { sticky: true });
  poly.on("pm:edit pm:dragend", () => {
    b.ring = latLngsToRing(poly.getLatLngs());
    setDirty();
    if (S.selected === b.id) refreshFacadeChoices(b);
  });
  poly.addTo(buildingGroup);
  S.bLayers.set(b.id, poly);
}
function drawBuildings() {
  buildingGroup.clearLayers(); S.bLayers.clear();
  for (const b of S.project.buildings) addBuildingLayer(b);
  renderBuildingList();
}
function findB(id) { return S.project.buildings.find((x) => x.id === id); }

function stopEditing() {
  if (S.editing) {
    const lyr = S.bLayers.get(S.editing);
    if (lyr) { lyr.pm.disable(); lyr.pm.disableLayerDrag?.(); }
    S.editing = null; hint("");
    $("#be-edit").classList.remove("active");
  }
}
function selectBuilding(id, pan = false) {
  stopEditing();
  if (id && S.impSel) { S.impSel = null; drawImports(); showImportEditor(); }
  if (S.selected && S.bLayers.get(S.selected)) {
    const old = findB(S.selected);
    if (old) S.bLayers.get(S.selected).setStyle(bStyle(old, false));
  }
  S.selected = id;
  const b = id && findB(id);
  $("#building-editor").classList.toggle("hidden", !b);
  $$("#b-list li").forEach((li) => li.classList.toggle("selected", li.dataset.id === id));
  if (!b) return;
  const lyr = S.bLayers.get(id);
  lyr.setStyle(bStyle(b, true)); lyr.bringToFront();
  if (pan) map.fitBounds(lyr.getBounds(), { maxZoom: 18, padding: [80, 80] });
  $("#be-title").textContent = b.name || "Gebäude";
  $("#be-source").textContent = { nrw: "NRW LoD2", osm: "OSM", manual: "eigenes", base: "nach Original" }[b.source] || b.source;
  $("#be-name").value = b.name || "";
  $("#be-category").value = b.category;
  fillSubtypes($("#be-subtype"), b.category, b.subtype);
  $("#be-edit").textContent = b.obj ? "Verschieben" : "Form bearbeiten";
  $("#be-height").value = b.height_m;
  $("#be-excluded").checked = !!b.excluded;
  showHeightSource(b);
  refreshFacadeChoices(b);
  showXpNote();
  showHeading();
  go("buildings");
}
function showHeightSource(b) {
  const hs = { "nrw-gemessen": "gemessen (NRW)", "nrw-traufe": "Traufhöhe (NRW)", "osm-height": "OSM-Höhe",
    "osm-levels": "aus Stockwerken (OSM)", library: "aus der Bibliothek", schaetzung: "geschätzt", manual: "eigene Angabe", base: "vom Original" }[b.height_source] || b.height_source;
  $("#be-info").textContent = `Höhe: ${hs}${b.roof ? " · Dach: " + b.roof : ""}`;
}

function fillSubtypes(sel, category, value) {
  sel.innerHTML = `<option value="">Automatisch</option>` + Object.entries(S.subtypes[category] || {})
    .map(([k, s]) => `<option value="${k}">${esc(s.label)}</option>`).join("");
  sel.value = value || "";
}
let choicesNo = 0;
async function refreshFacadeChoices(b) {
  const sel = $("#be-facade"), no = ++choicesNo;
  sel.innerHTML = "<option value=''>Automatisch …</option>";
  try {
    const d = await api("/api/facades", { category: b.category, subtype: b.subtype || "", id: b.id, ring: b.ring,
      height_m: b.height_m, height_source: b.height_source });
    if (no !== choicesNo) return;
    const cur = b.obj || b.facade;
    sel.options[0].textContent = `Automatisch (${shortPath(d.auto) || "keine"})`;
    sel.options[0].dataset.path = d.auto || "";
    const list = new Set(d.suggested);
    if (cur) list.add(cur);
    for (const p of list) {
      const o = document.createElement("option");
      o.value = p;
      o.textContent = p.startsWith("airportbuilder_library/") ? `Eigene Bibliothek: ${libName(p)}` : shortPath(p);
      sel.appendChild(o);
    }
    sel.value = cur || "";
    $("#be-facade-count").textContent = `(${list.size} zur Auswahl)`;
    showPreview(cur || d.auto);
  } catch (e) { logLine("Facades: " + e.message); }
}
function shortPath(p) { return p ? p.replace(/^lib\/(airport\/)?/, "") : ""; }
let previewNo = 0;
async function showPreview(path) {
  const img = $("#be-preview"), none = $("#be-preview-none"), no = ++previewNo, b = findB(S.selected);
  if (path && b && window.AB3D) {
    // eigenes 3D-Bild des Modells; sonst das Vorschaubild aus der X-Plane-Library
    const src = await window.AB3D.thumb({ path, ring: b.ring, height_m: b.height_m }).catch(() => null);
    if (no !== previewNo) return;
    if (src) { img.onload = img.onerror = null; img.src = src; img.classList.remove("hidden"); none.classList.add("hidden"); return; }
  }
  if (!path) { img.removeAttribute("src"); img.classList.add("hidden"); none.classList.remove("hidden"); return; }
  img.onload = () => { img.classList.remove("hidden"); none.classList.add("hidden"); };
  img.onerror = () => { img.classList.add("hidden"); none.classList.remove("hidden"); };
  img.src = `/api/preview?path=${encodeURIComponent(path)}&t=${TOKEN}`;
}

const inGroup = (b) => !S.group || b.category === S.group;
function renderBuildingList() {
  const ul = $("#b-list");
  if (S.group && !S.project.buildings.some(inGroup)) S.group = "";
  const q = $("#b-filter").value.trim().toLowerCase();
  const items = S.project.buildings.filter((b) => inGroup(b) && (!q || (b.name || "").toLowerCase().includes(q)
    || (S.categories[b.category] || b.category).toLowerCase().includes(q) || typeLabel(b).toLowerCase().includes(q)));
  items.sort((a, b) => (a.category + (a.name || "~")).localeCompare(b.category + (b.name || "~")));
  ul.innerHTML = items.map((b) => `<li data-id="${esc(b.id)}" class="${b.excluded ? "excluded" : ""} ${b.id === S.selected ? "selected" : ""}">
      <span class="sw" style="background:${COLORS[b.category] || COLORS.generic}"></span>
      <span class="grow">${esc(b.name || typeLabel(b))}</span>${window.AB_drafts?.item(b)?.draft ? '<span class="pill noted">gemerkt</span>' : ""}
      <span class="muted small">${num1(b.height_m)} m</span></li>`).join("");
  const n = S.project.buildings.length, own = S.project.buildings.filter((b) => b.source === "manual").length;
  $("#b-count").textContent = `${n} Gebäude`;
  stepInfo("buildings", `${n} Gebäude${own ? `, ${own} selbst gezeichnet` : ""}`, n > 0);
  const counts = {};
  S.project.buildings.forEach((b) => { counts[b.category] = (counts[b.category] || 0) + 1; });
  const chip = (key, text, col) => `<button type="button" class="chip${S.group === key ? " on" : ""}" data-group="${esc(key)}" aria-pressed="${S.group === key}"${col ? ` style="--c:${col}"` : ""}>${esc(text)}</button>`;
  $("#b-stats").innerHTML = n ? chip("", `Alle: ${n}`) + Object.entries(counts).map(([c, k]) => chip(c, `${S.categories[c] || c}: ${k}`, COLORS[c] || COLORS.generic)).join("") : "";
  filterMap(); drawApSet();
  window.dispatchEvent(new Event("ab-legend"));
}
// Der Gruppenfilter gilt auch auf der Karte
function filterMap() {
  for (const b of S.project.buildings) {
    const lyr = S.bLayers.get(b.id);
    if (!lyr) continue;
    const show = inGroup(b) || b.id === S.selected;
    if (show && !buildingGroup.hasLayer(lyr)) buildingGroup.addLayer(lyr);
    if (!show && buildingGroup.hasLayer(lyr)) buildingGroup.removeLayer(lyr);
  }
}
$("#b-stats").addEventListener("click", (e) => {
  const c = e.target.closest("[data-group]");
  if (!c) return;
  S.group = c.dataset.group === S.group ? "" : c.dataset.group;
  renderBuildingList(); drawXpOutlines();
});
$("#b-list").addEventListener("click", (e) => {
  const li = e.target.closest("li");
  if (li) selectBuilding(li.dataset.id, true);
});
$("#b-filter").addEventListener("input", renderBuildingList);

function updateSelected(fn) {
  const b = findB(S.selected);
  if (!b) return;
  fn(b);
  S.bLayers.get(b.id)?.setStyle(bStyle(b, true));
  setDirty();
  renderBuildingList();
}
$("#be-name").addEventListener("change", (e) => updateSelected((b) => { b.name = e.target.value; $("#be-title").textContent = b.name || "Gebäude"; }));
$("#be-height").addEventListener("change", (e) => updateSelected((b) => {
  b.height_m = Math.max(2, Number(e.target.value) || b.height_m); b.height_source = "manual"; showHeightSource(b); refreshFacadeChoices(b);
}));
function setModel(b, path) {
  const object = path && !/\.fac$/i.test(path);
  if (b.obj) b.heading = null;          // die Ausrichtung gehörte zum bisherigen Objekt
  b.obj = object ? path : null; b.facade = object ? null : path || null;
  b.parts = []; b.offset = null;
  $("#be-edit").textContent = b.obj ? "Verschieben" : "Form bearbeiten";
}
function subtypeHeight(b) {
  if (b.height_source !== "schaetzung") return;      // gemessene und eigene Höhen bleiben
  b.height_m = S.subtypes[b.category]?.[b.subtype]?.height || S.heights[b.category] || b.height_m;
  $("#be-height").value = b.height_m;
}
$("#be-category").addEventListener("change", (e) => updateSelected((b) => {
  b.category = e.target.value; b.subtype = ""; setModel(b, null); fillSubtypes($("#be-subtype"), b.category, "");
  subtypeHeight(b); refreshFacadeChoices(b);
}));
$("#be-subtype").addEventListener("change", (e) => updateSelected((b) => {
  b.subtype = e.target.value; setModel(b, null); subtypeHeight(b); refreshFacadeChoices(b);
}));
$("#draw-category").addEventListener("change", (e) => fillSubtypes($("#draw-subtype"), e.target.value, ""));
function stepModel(d) {
  const sel = $("#be-facade"), n = sel.options.length;
  sel.selectedIndex = (sel.selectedIndex + d + n) % n;
  sel.dispatchEvent(new Event("change"));
}
$("#be-prev").addEventListener("click", () => stepModel(-1));
$("#be-next").addEventListener("click", () => stepModel(1));
$("#be-facade").addEventListener("change", (e) => updateSelected((b) => {
  setModel(b, e.target.value);
  showPreview(e.target.value || e.target.options[0].dataset.path);
}));
$("#be-facade-search").addEventListener("change", (e) => {
  const v = e.target.value.trim();
  if (!v) return;
  updateSelected((b) => setModel(b, v));
  refreshFacadeChoices(findB(S.selected));
  e.target.value = "";
});
$("#be-excluded").addEventListener("change", (e) => updateSelected((b) => { b.excluded = e.target.checked; }));
$("#be-delete").addEventListener("click", () => {
  const b = findB(S.selected);
  if (!b || !confirm(`Gebäude „${b.name || b.id}“ entfernen?`)) return;
  stopEditing();
  buildingGroup.removeLayer(S.bLayers.get(b.id));
  S.bLayers.delete(b.id);
  S.project.buildings = S.project.buildings.filter((x) => x !== b);
  selectBuilding(null); setDirty(); renderBuildingList();
});
$("#be-edit").addEventListener("click", () => {
  const id = S.selected;
  if (!id) return;
  if (S.editing === id) { stopEditing(); hint(""); return; }
  stopEditing();
  const lyr = S.bLayers.get(id);
  S.editing = id;
  $("#be-edit").classList.add("active");
  if (findB(id).obj) {                  // fertige Modelle haben eine feste Größe
    lyr.pm.enableLayerDrag();
    hint("Gebäude auf der Karte ziehen. Nochmal „Verschieben“ zum Beenden.");
    return;
  }
  lyr.pm.enable({ allowSelfIntersection: false, draggable: true });
  hint("Ecken ziehen, Kanten-Mitte für neue Ecke, Fläche verschieben. Nochmal „Form bearbeiten“ zum Beenden.");
});

// Neues Gebäude einzeichnen
$("#btn-draw").addEventListener("click", () => {
  if (!S.project) return alert("Bitte zuerst einen Airport öffnen.");
  stopEditing(); S.drawFor = null;
  map.pm.enableDraw("Polygon", { snappable: true, finishOn: "dblclick",
    templineStyle: { color: "#4f9dff" }, hintlineStyle: { color: "#4f9dff", dashArray: "5 5" },
    pathOptions: { color: COLORS[$("#draw-category").value] } });
  hint("Grundriss anklicken, mit Doppelklick oder Klick auf den ersten Punkt abschließen. Esc bricht ab.");
});
map.on("pm:create", (e) => {
  hint("");
  if (S.drawFor) {                       // Linie oder Baumfläche statt eines Gebäudes
    const done = S.drawFor; S.drawFor = null;
    map.removeLayer(e.layer);
    return S.project && done(e.layer.getLatLngs());
  }
  const ring = latLngsToRing(e.layer.getLatLngs());
  map.removeLayer(e.layer);
  if (!S.project || ring.length < 3) return;
  const cat = $("#draw-category").value, subtype = $("#draw-subtype").value;
  const b = { id: `manual:${Date.now()}`, ring, category: cat, subtype, height_m: S.subtypes[cat]?.[subtype]?.height || S.heights[cat] || 5,
    source: "manual", name: "", facade: null, height_source: "schaetzung", roof: "", excluded: false };
  S.project.buildings.push(b);
  addBuildingLayer(b);
  renderBuildingList();
  selectBuilding(b.id);
  setDirty();
});
map.on("pm:drawend", () => hint(""));
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !airportAway()) { stopPlacing(); map.pm.disableDraw(); S.placing = null; S.placingImport = null; hint(""); stopEditing(); }
});
map.on("click", (e) => {
  if (airportAway()) return;
  if (S.ghost) return dropGhost(e.latlng, e.originalEvent.shiftKey);
  if (S.placing) return placePoint(e.latlng);
  if (S.placingImport) {
    const c = S.placingImport; S.placingImport = null; hint("");
    const ed = impEdit(c.e, c.key, true);
    ed.lat = e.latlng.lat; ed.lon = e.latlng.lng;
    $("#io-move").checked = false;
    setDirty(); drawImports(); showImportEditor(); return;
  }
  if (S.impSel) selectImport(null);
  if (!map.pm.globalDrawModeEnabled()) selectBuilding(null);
});

// ------------------------------------------------------------------ Beleuchtung
function edits() {
  const le = S.project.layout_edits;
  le.runways = le.runways || {}; le.points = le.points || []; le.added = le.added || []; le.lines = le.lines || {}; le.taken = le.taken || {};
  return le;
}
function rwyValue(rw, key, endIdx) {
  const ch = edits().runways[String(rw.index)] || {};
  const k = endIdx === undefined ? key : `end${endIdx}_${key}`;
  if (k in ch) return ch[k];
  return endIdx === undefined ? rw[key] : rw.ends[endIdx][key];
}
function setRwy(rw, key, endIdx, value) {
  const le = edits();
  const ch = le.runways[String(rw.index)] = le.runways[String(rw.index)] || {};
  ch[endIdx === undefined ? key : `end${endIdx}_${key}`] = Number(value);
  setDirty();
}
function optionsHtml(map_, cur) {
  return Object.entries(map_).map(([k, v]) => `<option value="${k}" ${Number(k) === Number(cur) ? "selected" : ""}>${esc(v)}</option>`).join("");
}
function renderLighting() {
  const o = S.layout.options;
  $("#runway-cards").innerHTML = S.layout.runways.map((rw) => `
    <div class="card" data-rwy="${rw.index}">
      <div class="card-title">Runway ${esc(rw.name)} <span class="pill">${rw.length} × ${Math.round(rw.width)} m · ${esc(rw.surface_name)}</span></div>
      <div class="grid2">
        <label>Randbefeuerung <select data-k="edge_lights">${optionsHtml(o.edge_lights, rwyValue(rw, "edge_lights"))}</select></label>
        <label class="check" style="margin-top:24px"><input type="checkbox" data-k="centre_lights" ${rwyValue(rw, "centre_lights") ? "checked" : ""}> Mittellinie</label>
      </div>
      ${rw.ends.map((end, i) => `
        <div class="muted small" style="margin-top:6px">Ende ${esc(end.number)}</div>
        <div class="grid2">
          <label>Anflugbefeuerung <select data-k="approach_lights" data-end="${i}">${optionsHtml(o.approach_lights, rwyValue(rw, "approach_lights", i))}</select></label>
          <label>REIL <select data-k="reil" data-end="${i}">${optionsHtml(o.reil, rwyValue(rw, "reil", i))}</select></label>
        </div>
        <label class="check"><input type="checkbox" data-k="tdz" data-end="${i}" ${rwyValue(rw, "tdz", i) ? "checked" : ""}> Aufsetzzonen-Befeuerung (TDZ)</label>`).join("")}
    </div>`).join("") || "<div class='muted'>Keine Runways im Layout.</div>";
  renderPoints();
}
$("#runway-cards").addEventListener("change", (e) => {
  const card = e.target.closest("[data-rwy]");
  if (!card) return;
  const rw = S.layout.runways[Number(card.dataset.rwy)];
  const endIdx = e.target.dataset.end === undefined ? undefined : Number(e.target.dataset.end);
  const val = e.target.type === "checkbox" ? (e.target.checked ? 1 : 0) : e.target.value;
  setRwy(rw, e.target.dataset.k, endIdx, val);
});

const PT_ICON = { light: "◉", windsock: "⚑", beacon: "✷", viewpoint: "👁" };
function pointMarker(kind, latlng, label, deleted, onMove) {
  const icon = L.divIcon({ className: "", iconSize: [22, 22],
    html: `<div class="pt-icon ${kind} ${deleted ? "deleted" : ""}">${PT_ICON[kind] || "•"}</div>` });
  const m = L.marker(latlng, { icon, draggable: !!onMove, title: label });
  m.bindTooltip(label);
  if (onMove) m.on("dragend", () => onMove(m.getLatLng()));
  return m;
}
function allPoints() {
  // vorhandene Punkte aus dem Layout plus Bearbeitungen, plus neue
  const le = edits();
  const out = [];
  for (const f of S.layout.features.features) {
    const p = f.properties;
    if (!["light", "windsock", "beacon"].includes(p.kind)) continue;
    const ed = le.points.find((x) => x.line === p.line) || {};
    const [lon, lat] = f.geometry.coordinates;
    out.push({ src: "layout", kind: p.kind, line: p.line, lat: ed.lat ?? lat, lon: ed.lon ?? lon,
      label: `${p.name}${p.runway ? " · RWY " + p.runway : ""}`, deleted: !!ed.deleted });
  }
  le.added.forEach((a, i) => {
    if (a.code === 20 || a.code === 120) return;          // Schilder und Linien stehen im Schritt „Rollwege und Runways“ (field.js)
    const kind = { 21: "light", 19: "windsock", 18: "beacon" }[a.code];
    const name = a.code === 21 ? `${S.layout.options.light_types[a.light_type] || "PAPI"}${a.runway ? " · RWY " + a.runway : ""}` : (a.name || kind);
    out.push({ src: "added", idx: i, kind, lat: a.lat, lon: a.lon, label: name + " (neu)", deleted: false });
  });
  return out;
}
function renderPoints() {
  pointGroup.clearLayers();
  const pts = allPoints();
  for (const p of pts) {
    pointMarker(p.kind, [p.lat, p.lon], p.label, p.deleted, (ll) => movePoint(p, ll)).addTo(pointGroup);
  }
  $("#point-list").innerHTML = pts.map((p, i) => `<li data-i="${i}" class="${p.deleted ? "excluded" : ""}">
      <span class="grow">${PT_ICON[p.kind]} ${esc(p.label)}</span>
      <button class="btn tiny" data-act="zoom">Zeigen</button>
      <button class="btn tiny ${p.deleted ? "" : "danger"}" data-act="del">${p.deleted ? "Wiederherstellen" : "Entfernen"}</button></li>`).join("");
  $("#point-list").pts = pts;
}
function movePoint(p, ll) {
  const le = edits();
  if (p.src === "added") { le.added[p.idx].lat = ll.lat; le.added[p.idx].lon = ll.lng; }
  else {
    let ed = le.points.find((x) => x.line === p.line);
    if (!ed) { ed = { line: p.line }; le.points.push(ed); }
    ed.lat = ll.lat; ed.lon = ll.lng;
  }
  setDirty(); renderPoints();
}
$("#point-list").addEventListener("click", (e) => {
  const li = e.target.closest("li");
  if (!li) return;
  const p = $("#point-list").pts[Number(li.dataset.i)];
  const act = e.target.dataset.act;
  if (act === "zoom" || !act) { map.setView([p.lat, p.lon], Math.max(map.getZoom(), 17)); return; }
  const le = edits();
  if (p.src === "added") le.added.splice(p.idx, 1);
  else {
    let ed = le.points.find((x) => x.line === p.line);
    if (!ed) { ed = { line: p.line }; le.points.push(ed); }
    ed.deleted = !ed.deleted;
  }
  setDirty(); renderPoints();
});
$$("[data-add]").forEach((btn) => btn.addEventListener("click", () => {
  if (!S.layout) return;
  S.placing = Number(btn.dataset.add);
  hint("Klick auf die Karte setzt das Objekt. Esc bricht ab.");
}));
function nearestRunwayEnd(ll) {
  let best = null;
  for (const rw of S.layout.runways) rw.ends.forEach((end, i) => {
    const d = ll.distanceTo([end.lat, end.lon]);
    if (!best || d < best.d) best = { d, rw, i };
  });
  return best;
}
function placePoint(ll) {
  const code = S.placing; S.placing = null; hint("");
  const a = { code, lat: ll.lat, lon: ll.lng };
  if (code === 21) {
    const n = nearestRunwayEnd(ll);
    if (n) {
      const end = n.rw.ends[n.i], other = n.rw.ends[1 - n.i];
      const hdg = (Math.atan2((other.lon - end.lon) * Math.cos(end.lat * Math.PI / 180), other.lat - end.lat) * 180 / Math.PI + 360) % 360;
      Object.assign(a, { light_type: 2, heading: Number(hdg.toFixed(2)), angle: 3.0, runway: end.number });
    } else Object.assign(a, { light_type: 2, heading: 0, angle: 3.0, runway: "" });
  } else if (code === 19) Object.assign(a, { lit: 1, name: "Windsack" });
  else if (code === 18) Object.assign(a, { beacon_type: 1, name: "Beacon" });
  else if (code === 20) Object.assign(a, { text: $("#fl-sign-type").value || "{@L}A", heading: 0, size: 2 });
  edits().added.push(a);
  setDirty(); renderPoints();
  if (code === 20) drawLayout();
}
$("#btn-suggest").addEventListener("click", async () => {
  if (!S.project) return;
  const d = await api("/api/suggest_lighting", { icao: S.project.icao });
  const le = edits();
  for (const [k, v] of Object.entries(d.edits.runways)) le.runways[k] = { ...(le.runways[k] || {}), ...v };
  le.added.push(...d.edits.added);
  $("#suggest-notes").textContent = d.edits.notes.length ? "Übernommen: " + d.edits.notes.join(", ")
    : "Nichts zu ergänzen: Beleuchtung ist vollständig.";
  setDirty(); renderLighting();
});

// ------------------------------------------------------------------ Rollwege-Tab
function renderLayoutTab() {
  const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;
  $("#rwy-list").innerHTML = S.layout.runways.map((rw) =>
    `<li data-lat="${(rw.ends[0].lat + rw.ends[1].lat) / 2}" data-lon="${(rw.ends[0].lon + rw.ends[1].lon) / 2}">
      <span class="grow">${esc(rw.name)}</span><span class="muted small">${rw.length} × ${Math.round(rw.width)} m, ${esc(rw.surface_name)}</span></li>`).join("");
  const names = new Set(S.layout.features.features.filter((f) => f.properties.kind === "taxi_edge" && f.properties.name)
    .map((f) => f.properties.name));
  stepInfo("layout", `${count(S.layout.runways.length, "Runway", "Runways")}, ${count(names.size, "Rollweg", "Rollwege")}`);
  $("#twy-list").innerHTML = [...names].sort((a, b) => a.localeCompare(b, "de", { numeric: true }))
    .map((n) => `<li data-name="${esc(n)}">${esc(n)}</li>`).join("") || "<li class='muted'>Kein Taxi-Routing im Datensatz</li>";
}
$("#rwy-list").addEventListener("click", (e) => {
  const li = e.target.closest("li");
  if (li) map.setView([Number(li.dataset.lat), Number(li.dataset.lon)], 15);
});
$("#twy-list").addEventListener("click", (e) => {
  const li = e.target.closest("li[data-name]");
  if (!li) return;
  highlightGroup.clearLayers();
  const fs = S.layout.features.features.filter((f) => f.properties.kind === "taxi_edge" && f.properties.name === li.dataset.name);
  const lyr = L.geoJSON({ type: "FeatureCollection", features: fs }, { style: { color: "#ff3df0", weight: 6, opacity: 0.85 } })
    .addTo(highlightGroup);
  if (fs.length) map.fitBounds(lyr.getBounds(), { maxZoom: 18, padding: [60, 60] });
  $$("#twy-list li").forEach((x) => x.classList.toggle("selected", x === li));
});
$("#opt-labels").addEventListener("change", updateLabelVisibility);
$("#opt-signs").addEventListener("change", updateLabelVisibility);

// ------------------------------------------------------------------ Öffnen / Speichern / Bauen
async function openAirport(reload) {
  const icao = $("#icao").value.trim().toUpperCase();
  if (!icao) return;
  if (S.dirty && !confirm("Ungespeicherte Änderungen verwerfen?")) return;
  if (reload && !confirm("Gebäude neu laden? Eigene Gebäude-Änderungen an diesem Airport gehen verloren.")) return;
  // Ein im Hintergrund geparkter Baukasten gehört zum bisherigen Flughafen
  if (builderDirty() && overlayArea($("#pb-root")) === "airport" && !confirm("Nicht gespeicherte Änderungen am Gebäude im Baukasten verwerfen?")) return;
  if (texDirty() && overlayArea($("#texedit")) === "airport" && !confirm("Nicht gespeicherte Änderungen an der Textur verwerfen?")) return;
  const d = await withBusy(`${icao} wird geladen …`, () => api("/api/open", { icao, reload_buildings: !!reload }));
  if (!d) return;
  stopPlacing(); map.closePopup(); S.builtNote = ""; S.imported = false;
  closeOverlays("airport");
  resetSteps("airport"); S.group = "";
  S.layout = d.layout; S.project = d.project; S.ortho = d.ortho; S.baseSources = d.base_sources; window.AB_forgetUndo();
  drawBaseSources();
  selectBuilding(null);
  S.importData = {}; S.impSel = null; S.libType = null; showImportEditor();
  drawOrtho(); drawLayout(); drawBuildings(); renderLighting(); refreshXpPreview(); loadImports(); drawTakeCard(); AB_trees.open();
  map.setView(d.layout.center, 15);
  const allB = L.featureGroup([...layoutGroup.getLayers()]);
  try { map.fitBounds(allB.getBounds(), { padding: [30, 30] }); } catch (_) { /* leer */ }
  drawAirports(); go("buildings");
  document.title = `Airportbuilder – ${icao} ${d.layout.name}`;
  setDirty(false);
  searchSceneries(icao, false);
  logLine(`${icao} ${d.layout.name}: ${S.project.buildings.length} Gebäude, ${S.ortho.length} Luftbild-Kacheln. Quellen: ${S.project.sources.join(", ")}`);
}
// Flughafen schließen und seine Kartenebenen leeren. discard: nicht fragen, Ungespeichertes verwerfen. false = abgebrochen
async function closeAirport({ discard = false } = {}) {
  if (!S.project) return true;
  if (S.dirty && !discard) {
    const v = await ask(`${S.project.icao} schließen`, "<p>Es gibt Änderungen, die noch nicht gespeichert sind.</p>",
      [["", "Abbrechen"], ["drop", "Verwerfen"], ["save", "Speichern und schließen", "primary"]]);
    if (!v) return false;
    if (v === "save") { try { await workSave("airport"); } catch (e) { alert(e.message); return false; } }
  }
  const icao = S.project.icao;
  closeOverlays("airport");
  stopEditing(); stopPlacing(); stopImportMove(); map.pm.disableDraw(); selectBuilding(null); map.closePopup(); clearTimeout(xpTimer);
  S.importData = {}; S.impSel = null; S.libType = null; showImportEditor();
  S.project = S.layout = null; S.ortho = []; S.xp = {}; S.group = ""; S.builtNote = ""; S.imported = false;
  $("#icao").value = "";
  S.bLayers.clear(); S.impLayers.clear(); window.AB_forgetUndo();
  for (const g of [orthoGroup, layoutGroup, labelGroup, signGroup, pointGroup, buildingGroup, highlightGroup, xpGroup, importGroup, treeGroup]) g.clearLayers();
  for (const id of ["#b-list", "#b-stats", "#rwy-list", "#twy-list", "#runway-cards", "#point-list", "#suggest-notes", "#ap-set", "#scn-list", "#scn-installed", "#imp-list", "#field-list", "#tr-list"]) if ($(id)) $(id).innerHTML = "";
  $("#b-count").textContent = ""; $("#base-card").classList.add("hidden");
  $("#scn-status").textContent = "Noch kein Airport geöffnet."; $("#scn-badge").classList.add("hidden");
  $("#sub-airport").textContent = "Noch kein Flughafen geöffnet";
  resetSteps("airport");
  for (const [n, t] of [["airport", "Noch keiner geöffnet"], ["buildings", "Zeichnen, einsetzen, eigene Modelle"], ["layout", "Ansehen und beschriften"], ["lighting", "Runways, PAPI, Windsack"], ["surroundings", "Optional"], ["ap-import", "Noch nichts gemerkt"]]) stepInfo(n, t);
  NAV.step.airport = "airport"; NAV.view = "buildings";
  document.title = "Airportbuilder";
  setDirty(false); drawAirports(); navDraw();
  logLine(`${icao} geschlossen.`);
  return true;
}
$("#open-form").addEventListener("submit", (e) => { e.preventDefault(); openAirport(false); });
$("#btn-reload").addEventListener("click", () => openAirport(true));
$("#btn-close-airport").addEventListener("click", async () => { if (await closeAirport()) go("airport"); });
async function buildAirport() {
  if (!S.project) return alert("Bitte zuerst einen Airport öffnen.");
  stopEditing();
  const r = await withBusy("Szenerie wird erzeugt …", () => api("/api/build", { project: S.project, overlays: $("#opt-overlays").checked }));
  if (!r) return;
  setDirty(false);
  logLine(`Erzeugt: ${r.change.title}, ${r.buildings} Gebäude`);
  const notes = [...(r.compiled ? [] : ["DSFTool fehlt, Gebäude liegen nur als Text vor."]), ...r.warnings];
  await refreshChanges();
  S.builtNote = `Erzeugt: ${r.buildings} Gebäude. In X-Plane ist noch nichts geändert.`;
  drawAirportBar();
  if (notes.length) await ask("Erzeugt, mit Hinweisen", notes.map((n) => `<p class="rt-warn">${esc(n)}</p>`).join(""), [["ok", "Schließen", "primary"]]);
  loadAirports();                        // Markierung „Custom Scenery“ auffrischen
  return true;
}
$("#btn-build").addEventListener("click", buildAirport);
window.addEventListener("ab-changes", () => { S.builtNote = ""; drawAirportBar(); });
// Leiste unter „Flughafen bearbeiten“: Import der zuletzt erzeugten Fassung dieses Flughafens
const airportChange = () => S.project && CH.list.find((c) => c.icao === S.project.icao && !c.running && !c.archived && c.groups.some((g) => g.state === "erzeugt"));
function drawAirportBar() {
  const c = airportChange();
  for (const id of ["#btn-3d", "#btn-build", "#btn-save", "#ap-commit"]) $(id).disabled = !S.project;
  $("#btn-close-airport").classList.toggle("hidden", !S.project);
  $("#btn-ap-import").disabled = !c;
  $("#ap-note").textContent = !S.project ? "Zuerst einen Flughafen öffnen." : S.builtNote || (c ? "Erzeugt, aber noch nicht importiert." : "Noch nicht erzeugt.");
}
function airportInfo() {
  const src = $("#base-source").selectedOptions[0]?.textContent, a = `${S.project.icao} ${S.layout.name}`;
  $("#sub-airport").textContent = a;
  stepInfo("airport", src ? `${a}, Ausgangsszenerie: ${src}` : a, true);
}
async function importAirport() {
  const c = airportChange();
  if (!c || !await importChange(c.id, c.groups.filter((g) => g.state === "erzeugt").map((g) => g.key), c.title)) return;
  S.builtNote = "Importiert. X-Plane zeigt es nach dem nächsten Start.";
  S.imported = true;
  drawAirportBar(); loadAirports();
}
$("#btn-ap-import").addEventListener("click", importAirport);
$("#opt-overlays").addEventListener("change", () => S.project && drawTreeForm());                 // Zeile am Schritt „Umgebung“, siehe trees.js
// ------------------------------------------------------------------ 3D-Vorschau (viewer.js)
async function open3D(focusId) {
  if (!S.project) return alert("Bitte zuerst einen Airport öffnen.");
  if (!window.AB3D) return alert("Die 3D-Vorschau wird noch geladen …");
  stopEditing();
  window.AB3D.open({ project: S.project, ortho: S.ortho, layout: S.layout, token: TOKEN, focus: focusId || null,
    selected: focusId || S.selected || null });
}
$("#btn-3d").addEventListener("click", () => open3D(S.selected));
$("#be-3d").addEventListener("click", () => open3D(S.selected));
// Aus der 3D-Ansicht im Editor auswählen
window.AB_select = (id) => {
  const m = /^imp:([A-Za-z0-9_]+):([ol]):(\d+)$/.exec(id);
  if (m) selectImport(m[1], m[2], Number(m[3]), true);
  else if (findB(id)) selectBuilding(id, true);
};
window.AB_api = api;
window.addEventListener("beforeunload", (e) => { if (S.dirty) { e.preventDefault(); e.returnValue = ""; } });

// ------------------------------------------------------------------ Szenerie-Suche
async function searchSceneries(icao, refresh) {
  S.scnFor = icao;
  $("#scn-status").textContent = `Suche Szenerien für ${icao} …`;
  $("#scn-list").innerHTML = ""; $("#scn-hidden").innerHTML = ""; $("#scn-installed").textContent = "";
  $("#scn-hidden-box").classList.add("hidden");
  $("#scn-badge").classList.add("hidden");
  let r;
  try { r = await api("/api/scenery_search", { icao, refresh }); }
  catch (e) { if (S.scnFor === icao) $("#scn-status").textContent = "Suche fehlgeschlagen: " + e.message; return; }
  if (S.scnFor !== icao) return;      // inzwischen anderer Airport geöffnet
  renderSceneries(r);
}
function renderSceneries(r) {
  const n = r.results.length;
  $("#scn-status").textContent = n ? `${n} Verbesserung${n === 1 ? "" : "en"} gefunden (Stand ${r.checked}).`
    : `Keine Szenerie gefunden, die besser wäre (Stand ${r.checked}).`;
  const errs = Object.entries(r.errors || {});
  if (errs.length) $("#scn-status").textContent += ` ${errs.map((e) => e[1]).join(" ")}`;     // als Text: nichts zu maskieren
  $("#scn-badge").textContent = n; $("#scn-badge").classList.toggle("hidden", !n);
  const inst = r.installed.length ? r.installed.map((i) => i.name).join(", ") : "keine eigenen Pakete";
  $("#scn-installed").textContent = `Installiert: ${r.baseline} · Custom Scenery: ${inst}`;
  $("#scn-list").innerHTML = r.results.map((x) => `
    <li class="card scn-item" data-url="${esc(x.url)}">
      <div class="scn-head"><span class="pill ${x.free ? "free" : "pay"}">${x.free ? "Kostenlos" : esc(x.price || "Payware")}</span>
        <span class="pill">XP${x.xp}</span><span class="muted small">${esc(x.source)}</span></div>
      <div class="scn-title">${esc(x.title)}</div>
      <div class="small muted">${esc(x.reason)}${x.author ? " · " + esc(x.author) : ""}${x.date ? " · " + esc(x.date) : ""}</div>
      <button class="btn small-btn" data-open="1">Seite öffnen ↗</button>
    </li>`).join("");
  $("#scn-hidden-box").classList.toggle("hidden", !r.hidden.length);
  $("#scn-hidden-sum").textContent = `${r.hidden.length} ausgeblendet (keine Verbesserung)`;
  $("#scn-hidden").innerHTML = r.hidden.map((x) => `<li>${esc(x.title)} <span class="small">(${esc(x.source)}: ${esc(x.reason)})</span></li>`).join("");
  $("#scn-links").innerHTML = r.links.map((l) => `<li><a href="#" data-url="${esc(l.url)}">${esc(l.title)}</a></li>`).join("");
}
async function openExternal(url) {
  try { await api("/api/open_url", { url }); } catch (e) { window.open(url, "_blank"); }
}
$("#scn-list").addEventListener("click", (ev) => {
  const li = ev.target.closest("li[data-url]");
  if (li && ev.target.dataset.open) openExternal(li.dataset.url);
});
$("#scn-links").addEventListener("click", (ev) => {
  const a = ev.target.closest("a[data-url]");
  if (a) { ev.preventDefault(); openExternal(a.dataset.url); }
});
$("#btn-scn-refresh").addEventListener("click", () => { if (S.project) searchSceneries(S.project.icao, true); });

// ------------------------------------------------------------------ Einstellungen, Start
$("#log-toggle").addEventListener("click", () => $("#log").classList.toggle("hidden"));
async function toClipboard(text) {
  try { await navigator.clipboard.writeText(text); return true; }
  catch {                                            // ältere Fenster ohne diese Schnittstelle
    const box = document.createElement("textarea");
    box.value = text; document.body.append(box); box.select();
    const ok = document.execCommand("copy");
    box.remove();
    return ok;
  }
}
function download(name, text) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: "application/octet-stream" })); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
// Antwort von „Speichern unter“ zeigen. Im Browser kommt der Text zurück und wird heruntergeladen
async function showSaved(d, title) {
  if (d.saved) {
    logLine(`${title}: ${d.saved}`);
    await ask(title, `<p class="path">${esc(d.saved)}</p>`, [["ok", "Schließen", "primary"]]);
  } else if (d.text != null) { download(d.file, d.text); logLine(`${title}: ${d.file}`); }
}
$("#log-copy").addEventListener("click", async () => {
  const b = $("#log-copy"), ok = await toClipboard($("#log").textContent);
  b.textContent = ok ? "Kopiert" : "Kopieren ging nicht";
  setTimeout(() => { b.textContent = "Kopieren"; }, 1500);
});
$("#log-save").addEventListener("click", async () => {
  try { await showSaved(await api("/api/log/save", { text: $("#log").textContent }), "Protokoll gespeichert"); } catch (e) { alert(e.message); }
});

function backupNote() {
  const on = $("#set-backup-on").checked, dir = $("#set-backup").value.trim();
  $("#set-backup-note").textContent = !on ? "Das Backup ist aus: Beim Rückgängigmachen werden die Daten gelöscht und müssen bei Bedarf neu erzeugt werden."
    : dir ? "Beim Rückgängigmachen lassen sich Pakete hierhin verschieben und später wieder importieren. Endgültig löschen bleibt immer möglich."
      : "Ohne Verzeichnis lassen sich Änderungen nur löschen. Am besten einen Ordner auf einer anderen Festplatte wählen.";
}
for (const ev of ["input", "change"]) { $("#set-backup").addEventListener(ev, backupNote); $("#set-backup-on").addEventListener(ev, backupNote); }
function fillSources() {
  const on = S.settings.ortho_sources || {}, list = S.orthoSources;
  const box = (q) => `<label class="check" title="${esc(q.credit)}"><input type="checkbox" data-source="${esc(q.key)}"${on[q.key] ?? !q.extern ? " checked" : ""}> ${esc(q.title)}</label>`;
  const ext = list.filter((q) => q.extern);
  $("#set-sources").innerHTML = list.filter((q) => !q.extern).map(box).join("");
  $("#set-extern").innerHTML = ext.map(box).join("");
  $("#set-source").innerHTML = `<option value="">Automatisch</option>${list.map((q) => `<option value="${esc(q.key)}">${esc(q.title)}</option>`).join("")}`;
  $("#set-source").value = S.settings.ortho_source || "";
  $("#set-extern-note").textContent = !ext.length ? "Noch keine geladen."
    : (S.settings.ortho_provider_origin === "github" ? "Von GitHub geladen (Projekt Ortho4XP), Änderungen dort werden beim Start übernommen." : "Aus deiner eigenen Datei oder deinem Ortho4XP-Ordner.")
      + (S.settings.ortho_provider_file ? ` Gespeichert in ${S.settings.ortho_provider_file}` : "");
  $("#set-extern-new").open = !ext.length;
  $("#set-extern-clear").classList.toggle("hidden", !ext.length);
  $("#set-credits").textContent = list.filter((q) => !q.extern || on[q.key]).map((q) => q.credit).join(", ");
}
function settingsInfo() {
  const n = (sel) => [$$(sel + " input").filter((x) => x.checked).length, $$(sel + " input").length], [a, all] = n("#set-sources"), [b, ext] = n("#set-extern");
  $("#set-free-n").textContent = `${a} von ${all} an`;
  $("#set-extern-n").textContent = ext ? `${b} von ${ext} an` : "keine geladen";
  $("#setg-sources-sub").textContent = `${a + b} an`;
  $("#setg-xp-sub").textContent = $("#set-root").value ? ["Ordner eingetragen", $("#set-ortho").value && "Ortho-Verzeichnis", $("#set-backup").value && "Backup"].filter(Boolean).join(", ") : "X-Plane-Ordner fehlt noch";
  $("#setg-photos-sub").textContent = [["commons", "Wikimedia Commons"], ["openverse", "Openverse"], ["panoramax", "Panoramax"], ["mapillary", "Mapillary"], ["geograph", "Geograph"]]
    .filter(([k]) => $("#set-photo-" + k)?.checked).map(([, t]) => t).join(", ") || "Aus";
}
$("#tab-settings").addEventListener("change", settingsInfo);
function fillSettings() {
  const s = S.settings;
  fillSources();
  $("#set-root").value = s.xplane_root || "";
  $("#set-dsftool").value = s.dsftool || "";
  $("#set-library").value = s.library_dir || "";
  $("#set-library").placeholder = S.libraryDefault || "";
  $("#set-openaip").value = s.openaip_key || "";
  $("#set-ortho").value = s.ortho_dir || "";
  $("#set-work").value = s.work_dir || "";
  $("#set-backup").value = s.backup_dir || "";
  $("#set-backup-on").checked = s.backup_on ?? true;
  backupNote();
  $("#set-margin").value = s.margin_m ?? 400;
  $("#set-port").value = s.port ?? "";
  portNote("");
  $("#set-nrw").checked = s.use_nrw ?? true;
  $("#set-inside").checked = s.only_inside_aerodrome ?? true;
  $("#set-excl").checked = s.exclude_autogen ?? true;
  $("#set-updates").checked = s.check_updates ?? true;
  $("#set-photo-commons").checked = s.photo_sources?.commons ?? true;
  $("#set-photo-openverse").checked = s.photo_sources?.openverse ?? true;
  if (!s.xplane_root) $("#setg-xp").open = true;
  window.AB_claude?.settings();
  settingsInfo();
}
// Anbieterdatei: Inhalt prüfen und in den Einstellungen merken, alles andere bleibt dabei unverändert
async function setProviders(body) {
  const on = Object.fromEntries($$("#set-sources input, #set-extern input").map((x) => [x.dataset.source, x.checked])), first = $("#set-source").value;
  let d;
  if (!body.auto) $("#set-extern-status").textContent = body.dir === "" ? "Anbieter werden von GitHub geladen …" : "";
  try { d = await api("/api/providers", body); } catch (e) {
    if (body.auto) logLine(e.message); else $("#set-extern-status").textContent = "✗ " + e.message;
    return;
  }
  if (body.auto && !d.changed) return;
  S.settings = d.settings; S.orthoSources = d.ortho_sources; fillSources();
  for (const b of $$("#set-sources input, #set-extern input")) if (b.dataset.source in on) b.checked = on[b.dataset.source];
  $("#set-source").value = d.ortho_sources.some((q) => q.key === first) ? first : "";
  const n = d.ortho_sources.filter((q) => q.extern).length;
  if (body.auto) return logLine(`${n} weitere Bildanbieter von GitHub geladen. Einschalten unter Einstellungen, Bildquellen.`);
  $("#set-extern-status").textContent = n ? `✓ ${n} Anbieter geladen. Gewünschte ankreuzen und auf „Übernehmen“ klicken.` : "Anbieter entfernt.";
}
$("#set-extern-load").addEventListener("click", () => $("#set-extern-file").click());
$("#set-extern-file").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  e.target.value = "";
  if (f) await setProviders({ file: await f.text() });
});
$("#set-extern-clear").addEventListener("click", () => setProviders({ remove: true }));
$("#set-ortho4xp-load").addEventListener("click", () => setProviders({ dir: $("#set-ortho4xp").value.trim() }));
// Eine bevorzugte Quelle muss auch eingeschaltet sein
$("#set-source").addEventListener("change", (e) => { const b = $$("#set-sources input, #set-extern input").find((x) => x.dataset.source === e.target.value); if (b) b.checked = true; });
// Port: leer = Standard (null), sonst eine ganze Zahl von 1024 bis 65535. undefined = ungültig
function portValue() {
  const box = $("#set-port"), v = Number(box.value);
  if (box.value === "" && !box.validity.badInput) return null;
  return Number.isInteger(v) && v >= 1024 && v <= 65535 ? v : undefined;
}
function portNote(text) {
  $("#set-port-note").textContent = text;
  $("#set-port-note").classList.toggle("hidden", !text);
}
$("#set-port").addEventListener("input", () => portNote(""));
$("#btn-settings").addEventListener("click", async () => {
  const port = portValue();
  if (port === undefined) {
    portNote("Bitte eine Zahl von 1024 bis 65535 eingeben oder das Feld leer lassen. Nichts gespeichert.");
    $("#setg-xp").open = true; $("#set-port").focus();
    $("#set-status").textContent = "✗ Nicht gespeichert: Der Port ist ungültig.";
    return;
  }
  let d;
  try { d = await api("/api/settings", {
    xplane_root: $("#set-root").value.trim(), dsftool: $("#set-dsftool").value.trim(), port,
    margin_m: Number($("#set-margin").value) || 400, use_nrw: $("#set-nrw").checked,
    only_inside_aerodrome: $("#set-inside").checked, exclude_autogen: $("#set-excl").checked,
    check_updates: $("#set-updates").checked, openaip_key: $("#set-openaip").value.trim(), ortho_dir: $("#set-ortho").value.trim(),
    work_dir: $("#set-work").value.trim(), backup_dir: $("#set-backup").value.trim(), backup_on: $("#set-backup-on").checked,
    ortho_sources: Object.fromEntries($$("#set-sources input, #set-extern input").map((x) => [x.dataset.source, x.checked])), ortho_source: $("#set-source").value,
    photo_sources: { commons: $("#set-photo-commons").checked, openverse: $("#set-photo-openverse").checked },
  }); } catch (e) { $("#set-status").textContent = "✗ " + e.message; alert(e.message); return; }
  const moved = S.settings.xplane_root !== d.settings.xplane_root;
  S.settings = d.settings; S.orthoSources = d.ortho_sources; fillSources(); settingsInfo();
  if (moved) { checkTools(); loadAirports(); }
  setupCharts();
  if (!await saveLibraryDir()) return;
  $("#set-status").textContent = d.xplane_ok ? "✓ X-Plane-Ordner gefunden, gespeichert." : "✗ Im angegebenen Ordner wurde kein X-Plane 12 gefunden.";
});

// ------------------------------------------------------------------ Bearbeitung beenden, Beenden, Update: eine Rückfrage
const LEAVE = {
  quit: { title: "Beenden?", job: "Beenden bricht den Auftrag ab.", word: "beenden" },
  update: { title: "Aktualisieren?", job: "Das Update bricht den Auftrag ab.", word: "aktualisieren" },
};
const builderDirty = () => !!window.AB_photo?.state.dirty;
const farewell = (text) => document.body.insertAdjacentHTML("beforeend", `<div class="farewell">${esc(text)}</div>`);
let leaving = false;
// Fragt, wenn ein Auftrag läuft oder etwas ungespeichert ist, und führt dann send(force) aus.
// send liefert { busy } (inzwischen läuft doch etwas: neu fragen) oder { done }. Ergebnis: true, wenn es losgeht.
async function leaveApp(verb, send, intro = "") {
  if (leaving || $("#ask").open) return false;
  leaving = true;
  try {
    for (;;) {
      const job = await api("/api/busy", {}).catch((e) => { if (verb === "quit") return {}; throw e; });
      const unsaved = [S.dirty && S.project ? `Der Flughafen ${S.project.icao} hat ungespeicherte Änderungen.` : "",
        builderDirty() ? "Das Gebäude im Baukasten ist nicht gespeichert." : ""].filter(Boolean);
      const L = LEAVE[verb];
      const lines = [intro, ...(job.busy ? [job.busy, L.job, job.keeps ? "Fertige Texturen bleiben erhalten." : ""] : []), ...unsaved].filter(Boolean);
      if (lines.length) {
        const buttons = [["", "Abbrechen"]];
        if (unsaved.length) {
          buttons.push(["go", `Verwerfen und ${L.word}`, "danger"]);
          // Ein Gebäude speichert man im Baukasten selbst, dort fehlt sonst zum Beispiel noch der Name
          if (!builderDirty()) buttons.push(["save", `Speichern und ${L.word}`, "primary"]);
        } else buttons.push(job.busy ? ["go", `Trotzdem ${L.word}`, "danger"] : ["go", "Installieren", "primary"]);
        const answer = await ask(L.title, lines.map((t) => `<p>${esc(t)}</p>`).join(""), buttons);
        if (!answer) return false;
        if (answer === "save") { await api("/api/save", { project: S.project }); setDirty(false); }
      }
      const r = await send(!!job.busy);
      if (r.busy) continue;
      if (r.done) { setDirty(false); if (window.AB_photo) window.AB_photo.state.dirty = false; }   // sonst fragt der Browser beim Neuladen noch einmal
      return r.done;
    }
  } catch (e) {
    logLine("FEHLER: " + e.message); $("#log").classList.remove("hidden");
    return false;
  } finally { leaving = false; }
}
const quitApp = () => leaveApp("quit", async (force) => {
  const r = await api("/api/quit", { force }).catch(() => ({}));       // schon beendet ist auch beendet
  if (r.busy) return r;
  farewell("Airportbuilder wurde beendet. Dieser Tab kann geschlossen werden.");
  return { done: true };
});
$("#btn-quit").addEventListener("click", quitApp);

// „Bearbeitung beenden“: alle Reiter auf Anfang. Gespeicherte Stände, X-Plane und „Änderungen“ bleiben unberührt.
// Ein laufender Auftrag wird erst nach Rückfrage abgebrochen. Ergebnis: true, wenn zurückgesetzt wurde.
async function finishWork() {
  if (leaving || $("#ask").open) return false;
  leaving = true;
  try {
    const job = await api("/api/busy", {});
    const unsaved = workUnsaved();
    const lines = [...(job.busy ? [job.busy, "Das Beenden der Bearbeitung bricht den Auftrag ab.", job.keeps ? "Fertige Texturen bleiben erhalten." : ""] : []),
      S.dirty && S.project ? `Der Flughafen ${S.project.icao} hat ungespeicherte Änderungen.` : "",
      builderDirty() ? "Das Gebäude im Baukasten ist nicht gespeichert." : "",
      texDirty() ? "Änderungen an einer Textur sind nicht gespeichert." : "",
      ...unsaved.filter((a) => !(a === "airport" && S.dirty)).map((a) => `${WORK_TITLE[a]}: nicht gespeichert.`)].filter(Boolean);
    let answer = "go";
    if (lines.length) {
      const buttons = [["", "Abbrechen"]];
      if (unsaved.length || S.dirty || builderDirty() || texDirty()) {
        buttons.push(["go", "Verwerfen und beenden", "danger"]);
        // Ein Gebäude speichert man im Baukasten selbst, dort fehlt sonst zum Beispiel noch der Name
        if (!builderDirty() && !texDirty()) buttons.push(["save", "Speichern und beenden", "primary"]);
      } else buttons.push(["go", "Trotzdem beenden", "danger"]);
      answer = await ask("Bearbeitung beenden?", lines.map((t) => `<p>${esc(t)}</p>`).join(""), buttons);
      if (!answer) return false;
    }
    if (answer === "save") {
      for (const area of unsaved) await workSave(area);
      if (S.dirty && S.project) await workSave("airport");
    }
    if (job.busy && !await stopJobs()) return false;
    await finishAll();
    setDirty(false);
    if (window.AB_photo) window.AB_photo.state.dirty = false;
    logLine("Bearbeitung beendet. Alle Reiter stehen wieder am Anfang.");
    return true;
  } catch (e) {
    logLine("FEHLER: " + e.message); $("#log").classList.remove("hidden");
    return false;
  } finally { leaving = false; }
}
// Laufende Aufträge anhalten und auf ihr Ende warten, höchstens 30 Sekunden
async function stopJobs() {
  busy(true, "Der Auftrag wird abgebrochen …");
  try {
    await api("/api/route/cancel", {});
    await api("/api/auto_cancel", {}).catch(() => {});
    const end = Date.now() + 30000;
    let reason;
    while ((reason = (await api("/api/busy", {})).busy)) {
      if (Date.now() > end) { alert(`${reason} Bitte warten, bis das fertig ist.`); return false; }
      await new Promise((ok) => { setTimeout(ok, 200); });
    }
    return true;
  } finally { busy(false); }
}
$("#btn-finish").addEventListener("click", finishWork);
// Das eigene Fenster fragt vor dem Schließen nur nach, wenn die Seite Ungespeichertes gemeldet hat
let reported = false;
function reportUnsaved() {
  const now = !!(S.dirty || builderDirty());
  if (now === reported) return;
  reported = now;
  api("/api/unsaved", { dirty: now }).catch(() => { reported = !now; });
}
setInterval(reportUnsaved, 700);

// ------------------------------------------------------------------ DSFTool und DDSTool
function showTools(t) {
  const names = t.missing.join(" und "), one = t.missing.length === 1;
  $("#tools-status").innerHTML = t.items.map((i) => i.path ? `✓ ${esc(i.name)}: ${esc(i.path)}` : `✗ ${esc(i.name)} fehlt`).join("<br>");
  for (const c of t.copied) logLine(`${c.name} aus X-Plane kopiert: ${c.source}`);
  $("#tools-bar").classList.toggle("hidden", !t.missing.length);
  if (!t.missing.length) return;
  $("#tools-text").textContent = `${names} ${one ? "fehlt" : "fehlen"} im Ordner „tools“ und ${one ? "liegt" : "liegen"} `
    + (S.settings.xplane_root ? `${t.complete ? "" : "in den durchsuchten Teilen "}auch nicht im X-Plane-Ordner.` : "ohne X-Plane-Ordner nicht zum Kopieren bereit.")
    + (t.missing.includes("DSFTool") ? " Ohne DSFTool entsteht keine fertige Szenerie." : "");
  $("#tools-download").textContent = t.can_download ? "Von Laminar laden" : "Zum Download ↗";
  S.tools = t;
}
async function checkTools() {
  $("#tools-status").textContent = "DSFTool und DDSTool werden geprüft …";
  try { showTools(await api("/api/tools_check", {})); }
  catch (e) { $("#tools-status").textContent = "Prüfung von DSFTool und DDSTool fehlgeschlagen: " + e.message; }
}
$("#tools-later").addEventListener("click", () => $("#tools-bar").classList.add("hidden"));
$("#tools-download").addEventListener("click", async () => {
  if (!S.tools.can_download) return openExternal(S.tools.page);
  const t = await withBusy("DSFTool und DDSTool werden geladen …", () => api("/api/tools_download", {}));
  if (t) showTools(t);
});

// ------------------------------------------------------------------ Programm-Update
async function checkUpdate(manual) {
  let u;
  try { u = await api("/api/update_check", {}); }
  catch (e) { if (manual) alert("Die Suche nach Updates ist fehlgeschlagen: " + e.message); return; }
  S.update = u;
  if (!u.newer) { if (manual) alert(`Version ${u.current} ist die neueste.`); return; }
  $("#update-text").textContent = `Airportbuilder ${u.latest} ist da (installiert: ${u.current}).`;
  $("#update-install").textContent = u.can_install ? "Jetzt aktualisieren" : "Zum Download ↗";
  $("#update-bar").classList.remove("hidden");
}
$("#btn-update-check").addEventListener("click", () => checkUpdate(true));
$("#update-later").addEventListener("click", () => $("#update-bar").classList.add("hidden"));
$("#update-notes").addEventListener("click", () => alert(`Neu in ${S.update.latest}\n\n${S.update.notes || "Keine Angaben."}`));
$("#update-install").addEventListener("click", () => {
  const u = S.update;
  if (!u.can_install) return openExternal(u.page);
  return leaveApp("update", async (force) => {
    const r = await withBusy(`Version ${u.latest} wird geladen …`, () => api("/api/update_install", { force }));
    if (!r) return { done: false };                 // die Meldung zeigt withBusy
    if (r.busy) return r;
    farewell(`Version ${r.version} wird eingespielt. Airportbuilder startet gleich neu, dieses Fenster kann geschlossen werden.`);
    return { done: true };
  }, `Version ${u.latest} laden und installieren? Airportbuilder startet danach neu.`);
});

// Manches, was der Start braucht, steht in später geladenen Skripten. Antwortet der Server schneller, wird gewartet
const scriptsReady = new Promise((ok) => document.addEventListener("DOMContentLoaded", ok, { once: true }));
(async function init() {
  const st = await api("/api/state");
  await scriptsReady;
  S.subtypes = st.subtypes; S.libraryDefault = st.library_default;
  $$(".browse").forEach((x) => x.classList.toggle("hidden", !st.can_pick_folder));
  S.categories = st.categories; S.heights = st.default_heights; S.settings = st.settings; S.orthoSources = st.ortho_sources;
  $("#version").textContent = "v" + st.version;
  S.browserMode = st.browser_mode;
  $("#btn-quit").classList.toggle("hidden", !st.browser_mode);
  const catOpts = Object.entries(st.categories).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
  $("#be-category").innerHTML = catOpts;
  $("#draw-category").innerHTML = catOpts;
  $("#draw-category").value = "hangar"; fillSubtypes($("#draw-subtype"), "hangar", "");
  $("#root-list").innerHTML = st.detected_roots.map((r) => `<option value="${esc(r)}">`).join("");
  fillSettings();
  if (!st.settings.xplane_root) {
    goArea("settings");
    logLine("Bitte X-Plane-12-Ordner in den Einstellungen angeben.");
  }
  setupCharts(); loadLibrary();
  if (st.settings.xplane_root) loadAirports();
  if (st.update_result) logLine("Update: " + st.update_result);
  // Meldungen vom Programmstart (beschädigte Einstellungen, belegter Port) zeigen
  await pollLog();
  if (/beschädigt|Port \d+ ist .* belegt/.test($("#log").textContent)) $("#log").classList.remove("hidden");
  checkTools();
  if (st.settings.check_updates ?? true) { checkUpdate(false); setProviders({ auto: true }); }
  if (st.settings.last_icao) $("#icao").value = st.settings.last_icao;
  // Liste aller X-Plane-Objekte für die Zuordnung (einmalig)
  api("/api/libobjects", {}).then((d) => {
    $("#xpobj-list").innerHTML = d.objects.map((p) => `<option value="${esc(p)}">`).join("");
  }).catch(() => {});
  // Liste aller Facades für die Suche (einmalig)
  api("/api/facades", { category: "generic", include_all: true }).then((d) => {
    $("#facade-list").innerHTML = d.all.map((p) => `<option value="${esc(p)}">`).join("");
  }).catch(() => {});
})();
