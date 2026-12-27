/* Vorhandene Ortho-Kacheln auf der Karte: aktiv, inaktiv, im Backup, eigene und fremde. Auswählen, schalten, aktualisieren. */
"use strict";

const OT = { tiles: [], sel: new Set(), layer: L.layerGroup(), loaded: false, info: new Map(), look: new Map(), hint: "",
  pick: null, star: undefined, rates: null, rated: "", planning: false };      // pick: gewählte Bildquelle, null = der Stern
const OT_STATE = { aktiv: ["rt-new", "aktiv"], verdeckt: ["rt-old", "verdeckt"], inaktiv: ["ch-back", "inaktiv"], backup: ["ch-back", "im Backup"], erzeugt: ["ch-ready", "noch nicht importiert"] };
const otOn = (t) => t.state === "aktiv" || t.state === "verdeckt";
const otTab = () => inArea("orthos") || inArea("route");       // entlang der Route nur zur Ansicht
const zlText = (zl) => Object.entries(zl).sort((a, b) => b[0] - a[0]).map(([z, n]) => `ZL${z} (${n.toLocaleString("de")} Texturen)`).join(", ");
// maßgebliches Paket je Kachel: das sichtbare, sonst das erste inaktive
const otMain = (id) => { const t = OT.tiles.filter((x) => x.tile === id); return t.find((x) => x.state === "aktiv") || t[0]; };

const otBox = (id) => { const s = parseInt(id.slice(0, 3), 10), w = parseInt(id.slice(3), 10); return [s, w, s + 1, w + 1]; };

async function loadTiles() {
  try { OT.tiles = (await api("/api/tiles", {})).tiles; OT.loaded = true; } catch (_) { OT.tiles = []; }
  tileSummary();
  drawTiles();
}
function tileSummary() {
  const ids = [...new Set(OT.tiles.map((t) => t.tile))].map(otMain), n = (f) => ids.filter(f).length;
  const parts = [[n(otOn), "aktiv"], [n((t) => t.state === "backup"), "im Backup"], [n((t) => ["inaktiv", "erzeugt"].includes(t.state)), "nicht aktiv"]].filter(([k]) => k).map(([k, t]) => `${k} ${t}`);
  stepInfo("tiles", parts.length ? `Kacheln: ${parts.join(", ")}` : "Noch keine Orthos gefunden", false);
}
function drawTiles() {
  OT.layer.clearLayers();
  const show = otTab() && $("#ot-show").checked;
  if (show && !map.hasLayer(OT.layer)) OT.layer.addTo(map);
  if (!show) OT.layer.remove();
  for (const id of new Set(OT.tiles.map((t) => t.tile))) {
    const t = otMain(id), on = otOn(t), col = on ? "#4fd08a" : "#ff9f43", sel = OT.sel.has(id);
    // mit Plan nur ein Hauch Farbe, damit die neuen Luftbilder sichtbar bleiben
    const box = L.rectangle(t.bounds, { color: sel ? "#ffffff" : col, weight: sel ? 4 : 2, dashArray: t.own ? null : "7 6", fillColor: col, fillOpacity: RT.plan ? (sel ? .12 : .04) : sel ? .38 : .2, bubblingMouseEvents: true });
    const zl = Object.keys(t.zl).map(Number).sort((a, b) => b - a);
    box.bindTooltip(`${esc(id)}, ${t.own ? "mit Airportbuilder erzeugt" : "bereits vorhanden"}: ${OT_STATE[t.state][1]}${t.linked ? ", verknüpft" : ""}<br>${esc(zlText(t.zl))}`, { sticky: true });
    box.addTo(OT.layer);
    const b = L.latLngBounds(t.bounds), wide = map.latLngToContainerPoint(b.getNorthEast()).x - map.latLngToContainerPoint(b.getNorthWest()).x;
    if (wide > 44) {
      L.marker(b.getCenter(), { interactive: false, icon: L.divIcon({ className: "ot-label", iconSize: [84, 34],
        html: `<b>ZL${zl[0]}</b>${wide > 90 ? `<span>${t.own ? "Airportbuilder" : esc(t.pack.split(/[_\s]/)[0].replace(/^[zy]/, ""))}</span>` : ""}` }) }).addTo(OT.layer);
    }
  }
  OT.layer.eachLayer((l) => l.bringToBack?.());
  drawGrid(); drawSelection(); drawOrthoBar();
}
map.on("zoomend", () => { if (OT.loaded && otTab()) drawTiles(); });

// Auskunft zu neu gewählten Kacheln. Jede Antwort gehört zu ihrer Kachel, eine späte kann so nichts Neueres überschreiben.
async function lookTiles(ids) {
  for (const id of ids) OT.look.set(id, { pending: true });
  let got;
  try { got = (await api("/api/tiles/look", { tiles: ids })).tiles; }
  catch (_) { got = ids.map((tile) => ({ tile, terrain: true, source: null, checked: false })); }
  for (const r of got) OT.look.set(r.tile, r);
  drawSelection(); drawOrthoBar();
}
// Was dem Erzeugen im Weg steht. "" heißt: nichts Bekanntes.
function otReason(id) {
  const l = OT.look.get(id);
  if (!l || l.pending) return "";
  if (!l.terrain) return "Hier ist kein Gelände von X-Plane installiert.";
  return l.checked && !l.source ? "Hier gibt es keine freien Luftbilder." : "";
}
function otLookText(id) {
  const l = OT.look.get(id), why = otReason(id);
  if (why) return `<div class="rt-warn">${why}</div>`;
  if (!l || l.pending) return "Gelände und Luftbilder werden geprüft …";
  if (!l.checked) return "Die Luftbilder lassen sich gerade nicht prüfen.";
  return `Hier gibt es freie Luftbilder und Gelände.<br>Quelle: ${esc(l.source)}`;
}
function otEntry(id) {
  const packs = OT.tiles.filter((t) => t.tile === id), why = otReason(id);
  if (!packs.length) {
    return `<li><div class="row"><b class="grow">${esc(id)}</b><span class="pill">noch keine Orthos</span></div><div class="muted small">${otLookText(id)}</div></li>`;
  }
  return packs.map((t) => {
    const [cls, label] = OT_STATE[t.state], on = otOn(t);
    return `<li><div class="row"><b class="grow">${esc(id)}</b>${t.linked ? '<span class="pill rt-old">verknüpft</span>' : ""}<span class="pill ${cls}">${label}</span></div>
      <div class="muted small">${esc(t.pack)}<br>${t.own ? "Mit Airportbuilder erzeugt" : "Bereits vorhanden, nicht vom Airportbuilder"}<br>${esc(zlText(t.zl))}${t.linked ? `<br>Liegt in: ${esc(t.linked)}` : ""}</div>
      ${why ? `<div class="rt-warn small">${why}</div>` : ""}<button type="button" class="btn tiny" data-folder="${esc(t.folder)}" data-on="${on ? "" : "1"}">${on ? "Deaktivieren" : "Aktivieren"}</button></li>`;
  }).join("");
}
function drawSelection() {
  const ids = [...OT.sel].sort();
  const fresh = ids.filter((id) => !OT.look.has(id)).slice(0, 6);
  if (fresh.length) lookTiles(fresh);
  $("#ot-hint").textContent = OT.hint || (!OT.tiles.length && !ids.length ? "Noch keine Orthos gefunden." : ids.length ? `${ids.length} Kachel${ids.length === 1 ? "" : "n"} ausgewählt. Ein weiterer Klick hebt die Auswahl auf.`
    : "Zum Auswählen eine Kachel auf der Karte anklicken.");
  $("#ot-hint").classList.toggle("rt-warn", !!OT.hint);
  $("#ot-hint").classList.toggle("muted", !OT.hint);
  if (ids.length) stepInfo("tiles", ids.length === 1 ? `${ids[0]} ausgewählt` : `${ids.length} Kacheln ausgewählt`, true);
  $("#ot-lm").disabled = !ids.length;
  $("#ot-clear").disabled = !ids.length;
  $("#ot-list").innerHTML = ids.map(otEntry).join("");
  $("#ot-lm-info").innerHTML = ids.map((id) => OT.info.get(id)).filter(Boolean).join("");
  otRate();
}
$("#ot-show").addEventListener("change", drawTiles);
$("#ot-list").addEventListener("click", async (e) => {
  const folder = e.target.dataset.folder;
  if (!folder) return;
  const on = !!e.target.dataset.on, t = OT.tiles.find((x) => x.folder === folder);
  if (on) await activate(t); else await deactivate(t);
});
async function switchTile(t, on, mode, done) {
  try {
    const d = await api("/api/tiles/switch", { folders: [t.folder], on, mode });
    OT.tiles = d.tiles; drawTiles();
    logLine(`${t.pack} ${done}. X-Plane übernimmt das beim nächsten Start.`);
    if (d.notes.length) await ask("Hinweis", d.notes.map((n) => `<p>${esc(n)}</p>`).join(""), [["ok", "Schließen", "primary"]]);
  } catch (x) { await ask("Das hat nicht geklappt", `<p>${esc(x.message)}</p>`, [["ok", "Schließen", "primary"]]); }
}
const ownChange = async (t) => (await api("/api/changes", {})).changes.find((x) => x.id === t.change);
const together = (t, title) => (t.siblings > 1 ? `<p>Beim Verschieben gehen alle ${t.siblings} Kacheln der Änderung „${esc(title)}“ mit.</p>` : "");
async function activate(t) {
  if (t.state === "inaktiv") return switchTile(t, true, "", "eingeschaltet");
  const c = t.change ? await ownChange(t) : null;
  if (t.state === "backup") {
    const v = await ask("Orthos aus dem Backup aktivieren", `<p><b>Verknüpfen:</b> Die Orthos bleiben im Backup. In X-Plane entsteht nur eine Verknüpfung. Das Backup-Laufwerk muss dann beim Fliegen angeschlossen sein.</p>
      <p><b>Verschieben:</b> Die Orthos ziehen in den X-Plane-Ordner um.</p>${c ? together(t, c.title) : ""}<p>In beiden Fällen wird die scenery_packs.ini angepasst.</p>`,
    [["", "Abbrechen"], ["move", "Verschieben"], ["link", "Verknüpfen", "accent"]]);
    if (!v) return;
    if (v === "link") return switchTile(t, true, "link", "verknüpft");
    if (!c) { if (await followTask(() => api("/api/tiles/move", { folder: t.folder, on: true }), `„${t.pack}“ wird nach X-Plane verschoben …`)) loadTiles(); return; }
  } else if (t.siblings > 1 && await ask("Kacheln aktivieren?", `<p>Diese Kachel gehört zu „${esc(c.title)}“. Dabei werden alle ${t.siblings} Kacheln dieser Änderung importiert.</p>`,
    [["", "Abbrechen"], ["go", "Importieren", "accent"]]) !== "go") return;
  const groups = c.groups.filter((g) => ["orthos", "overlays"].includes(g.key) && ["erzeugt", "backup"].includes(g.state)).map((g) => g.key);
  if (await importChange(c.id, groups, c.title)) loadTiles();
}
async function deactivate(t) {
  if (t.linked) return switchTile(t, false, "", "deaktiviert, die Verknüpfung ist gelöscht und die Orthos liegen weiter im Backup");
  await refreshChanges();                             // das Backup kann inzwischen eingerichtet oder gelöscht sein
  if (!t.inside || !CH.backup) return switchTile(t, false, "", "ausgeschaltet");
  const c = t.change ? await ownChange(t) : null;
  const v = await ask("Orthos deaktivieren", `<p><b>Nur ausschalten:</b> Der Ordner bleibt in X-Plane, wird aber nicht mehr geladen.</p>
    <p><b>Ins Backup verschieben:</b> Der Ordner zieht nach ${esc(CH.backup)} um und wird aus der scenery_packs.ini ausgetragen.</p>${c ? together(t, c.title) : ""}`,
  [["", "Abbrechen"], ["off", "Nur ausschalten"], ["move", "Ins Backup verschieben", "accent"]]);
  if (!v) return;
  if (v === "off") return switchTile(t, false, "", "ausgeschaltet");
  const start = c ? () => api("/api/changes/undo", { id: c.id, mode: "backup", groups: c.groups.filter((g) => ["orthos", "overlays"].includes(g.key) && g.state === "importiert").map((g) => g.key) })
    : () => api("/api/tiles/move", { folder: t.folder, on: false });
  if (await followTask(start, `„${t.pack}“ wird ins Backup verschoben …`)) loadTiles();
}

// ------------------------------------------------------------------ Bildquelle, in „Orthos“ und in „Route“
const OT_LEVEL = { gut: "free", mittel: "pay", schlecht: "excluded" };          // vorhandene Farben, das Wort steht immer dabei
const otStar = () => S.settings?.ortho_source || "";                            // "" = Automatisch
const otSource = () => sourceOf(OT);
const SOURCE_LISTS = [];

// Eine Liste der Bildquellen. state merkt sich Wahl und Einstufung, want() liefert Kacheln und Stufe (null: jetzt nicht fragen),
// busy(): Wahl gerade gesperrt, changed(): nach einer anderen Wahl
function sourceList({ box, note, state, want, busy, changed }) {
  const list = { state, draw, rate };
  const say = (text) => { $(note).textContent = text; draw(); };
  // Einstufung holen, sobald der Schritt offen ist. Gleiche Kacheln, Stufe und Quellen fragen nicht noch einmal
  async function rate() {
    const w = S.settings && !RT.running ? want() : null;
    if (!w) return;
    const sig = JSON.stringify([w.ids, w.zl, S.settings.ortho_sources || {}, (S.orthoSources || []).map((q) => q.key)]);
    if (sig === state.rated) return;
    state.rated = sig; state.rates = null;
    if (!w.ids.length) return say(w.none);
    say("Bildquellen werden geprüft …");
    let items;
    try { items = (await api("/api/ortho_rate", { tiles: w.ids, zl: w.zl })).items; }
    catch (x) {
      if (state.rated === sig) { state.rated = ""; state.rates = []; say(`Die Bildquellen lassen sich gerade nicht prüfen: ${x.message}`); }
      return;
    }
    if (state.rated !== sig) return;                               // inzwischen anders gewählt
    state.rates = items;
    say(items.length ? "" : "Für diese Gegend ist keine Bildquelle eingeschaltet.");
  }
  function draw() {
    const el = $(box), items = state.rates || [];
    const best = ["gut", "mittel", "schlecht"].find((l) => items.some((q) => q.level === l));
    const rows = [{ key: "", title: "Automatisch", why: "nimmt die Quelle mit den meisten Bildern", level: best }, ...items];
    // Deckt die gewählte Quelle diese Kacheln nicht ab, nimmt die Prüfung eine andere: dann gilt „Automatisch“
    const chosen = state.rates && !rows.some((q) => q.key === sourceOf(state)) ? "" : sourceOf(state);
    const tabbed = rows.some((q) => q.key === chosen) ? chosen : "";
    const had = el.contains(document.activeElement) ? { ...document.activeElement.dataset } : null;
    el.innerHTML = rows.map((q) => {
      const star = q.key === otStar(), on = q.key === chosen;
      return `<div class="or-src${on ? " on" : ""}"><button type="button" class="or-star" data-star="${esc(q.key)}" aria-pressed="${star}" aria-label="Favorit: ${esc(q.title)}" title="Als Favorit merken">${star ? "★" : "☆"}</button>
        <button type="button" class="or-pick" role="radio" aria-checked="${on}" tabindex="${q.key === tabbed ? 0 : -1}" data-pick="${esc(q.key)}"><span><b>${esc(q.title)}</b><span class="muted small">${esc(q.why)}</span></span>${q.level ? `<span class="pill ${OT_LEVEL[q.level]}">${q.level}</span>` : ""}</button></div>`;
    }).join("");
    if (had) [...el.querySelectorAll("button")].find((b) => b.dataset.pick === had.pick && b.dataset.star === had.star)?.focus();
  }
  // Andere Quelle: Vorarbeiten des alten Plans anhalten und neu prüfen. Größe und Vorschau kommen aus dem neuen Plan
  async function pick(key) {
    if (state.planning || RT.running || busy?.() || key === sourceOf(state)) return;
    state.pick = key;
    draw();
    state.planning = true;
    try { await changed(); } finally { state.planning = false; }
    [...$(box).querySelectorAll("[data-pick]")].find((b) => b.dataset.pick === key)?.focus();
  }
  $(box).addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.star !== undefined) otSetStar(b.dataset.star); else pick(b.dataset.pick);
  });
  // Pfeiltasten wandern durch die Liste, Leertaste oder Eingabe wählt
  $(box).addEventListener("keydown", (e) => {
    const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
    if (!step || e.target.dataset.pick === undefined) return;
    e.preventDefault();
    const all = [...$(box).querySelectorAll("[data-pick]")];
    all[(all.indexOf(e.target) + step + all.length) % all.length].focus();
  });
  SOURCE_LISTS.push(list);
  return list;
}
// Stern: die Lieblingsquelle, auch nach dem Neustart. Ein zweiter Klick gibt ihn an „Automatisch“ zurück
async function otSetStar(key) {
  const next = key === otStar() ? "" : key;
  for (const l of SOURCE_LISTS) l.state.pick = sourceOf(l.state);  // der Stern wählt nicht um
  try { await api("/api/ortho_star", { key: next }); } catch (x) { alert(x.message); return; }
  S.settings.ortho_source = OT.star = next;
  $("#set-source").value = next;                                   // sonst schriebe „Übernehmen“ den alten Wert zurück
  drawSources();
}
const drawSources = () => SOURCE_LISTS.forEach((l) => l.draw());
const tileSources = sourceList({
  box: "#or-sources", note: "#or-source-note", state: OT,
  want() {
    const all = [...OT.sel].sort();
    if (!at("scope") || all.some((id) => OT.look.get(id)?.pending)) return null;      // die Auskunft zur Kachel zeichnet danach neu
    return { ids: all.filter((id) => !otReason(id)).slice(0, 6), zl: Number($("#ot-zl").value),
      none: all.length ? "Für die gewählten Kacheln fehlen Gelände oder Luftbilder." : "Erst eine Kachel wählen, dann werden die Quellen geprüft." };
  },
  async changed() { if (tilePlan()) { clearPlan(); await planTiles(true); } },
});
const otRate = tileSources.rate;
// Entlang der Route: höchstens sechs Kacheln, gleichmäßig verteilt. „Flugprofil“ wechselt die Stufe, gemessen wird in der Mitte
const routeSources = sourceList({
  box: "#rt-sources", note: "#rt-source-note", state: RT.src,
  want() {
    if (!at("route-quality") || !RT.zl) return null;
    const all = routeTiles(), n = Math.min(6, all.length);
    return { ids: Array.from({ length: n }, (_, i) => all[Math.floor(i * all.length / n)]), zl: RT.zl === PROFILE ? 16 : RT.zl,
      none: "Erst eine Route anlegen, dann werden die Quellen geprüft." };
  },
  async changed() { if (routePlan()) { clearPlan(); await makePlan(true); } },
});

// ------------------------------------------------------------------ Aktualisieren
// stay: nur neu prüfen, der Nutzer bleibt in Schritt 2
async function planTiles(stay) {
  if (!OT.sel.size || [...OT.sel].some(otReason)) return;
  const zl = Number($("#ot-zl").value), all = $("#ot-area").value === "all";
  const tiles = [...OT.sel].map((id) => ({ tile: id, zl, all, folder: otMain(id)?.folder }));
  const d = await withBusy("Kacheln und Bildquellen werden geprüft …", () => api("/api/tiles/plan", { tiles, source: otSource() }));
  if (!d) return;
  showPlan(d);
  if (stay === true) return;
  go("make");
  if (withLandmarks()) checkTileLandmarks();
}
// Neue Detailstufe, anderer Bereich oder andere Auswahl: Der alte Plan gilt nicht mehr
for (const id of ["#ot-zl", "#ot-area"]) $(id).addEventListener("change", () => { if (tilePlan()) clearPlan(); drawScope(); otRate(); });
$("#ot-with-lm").addEventListener("change", () => drawScope());
// Texturen entstehen schon, während die Vorschau zu sehen ist. Aus: Vorgearbeitetes wird gelöscht
$("#or-ahead")?.addEventListener("change", async (e) => {
  try { await api("/api/tiles/ahead", { on: e.target.checked }); S.settings.ortho_ahead = e.target.checked; }
  catch (x) { e.target.checked = !e.target.checked; alert(x.message); }
});
const regionMarks = () => (typeof RG === "undefined" ? 0 : RG.marks.size);         // region.js lädt später
const withLandmarks = () => !regionMarks() && $("#ot-with-lm").checked;            // einzeln angekreuzte gehen vor
function drawScope() { stepInfo("scope", `${$("#ot-zl").selectedOptions[0].textContent}, ${regionMarks() || withLandmarks() ? "mit Landmarken" : "nur Orthos"}`); }

// ------------------------------------------------------------------ feste Leiste unter „Orthos“
function drawOrthoBar() {
  const p = tilePlan(), t = p?.total, tight = !!p && t.disk_mb * 1.05 > p.free_mb, busy = RT.running && inArea("orthos");
  const blocked = [...OT.sel].some(otReason), marks = regionMarks(), n = OT.sel.size;
  const head = [n && `${n} ${n === 1 ? "Kachel" : "Kacheln"}`, marks && `${marks} ${marks === 1 ? "Landmarke" : "Landmarken"}`].filter(Boolean).join(", ");
  const sub = blocked ? "Kacheln ohne Gelände oder Luftbilder zuerst abwählen." : (RT.jobTiles && RT.msg) || (!n && !p ? (marks ? "Nur Landmarken: direkt „Erzeugen“." : "Eine Kachel auf der Karte anklicken.")
    : !p ? "„Prüfen“ zeigt Bildquelle und Datenmenge." : !t.textures ? "Geprüft: Hier gibt es nichts zu erzeugen." : tight ? "Geprüft: Der Speicherplatz reicht nicht."
      : `Geprüft: ${t.textures.toLocaleString("de")} Texturen, rund ${dataSize(t)}.`);
  $("#or-note").innerHTML = busy ? "" : `<b>${head ? `${head} ausgewählt` : "Noch nichts ausgewählt."}</b><div class="muted">${esc(sub)}</div>`;
  $("#or-actions").classList.toggle("hidden", !!busy);
  $("#or-plan").disabled = !n || blocked || !!busy;
  $("#or-build").disabled = !!busy || (n || p ? !t?.textures || tight : !marks || RG.built);
  $("#or-import").disabled = !(RT.jobTiles && RT.built) || !!busy;
  $("#ot-with-lm").closest("label").classList.toggle("hidden", !!marks);
  if (typeof RG !== "undefined") rgSync();
  $("#ot-none").classList.toggle("hidden", !!p);
  stepInfo("make", busy ? "Wird erzeugt …" : RT.jobTiles && RT.built ? "Erzeugt, noch nicht importiert" : p ? `${t.textures.toLocaleString("de")} Texturen, rund ${dataSize(t)}` : "Noch nicht geprüft", !!(RT.jobTiles && RT.built));
}
$("#or-plan").addEventListener("click", planTiles);
$("#or-build").addEventListener("click", () => (tilePlan() ? build(false, true) : rgBuildOnly()));
$("#or-import").addEventListener("click", importBuilt);
async function checkTileLandmarks() {
  for (const id of [...OT.sel]) {
    OT.info.set(id, `<p><b>${esc(id)}:</b> Landmarken werden geprüft …</p>`); drawSelection();
    const [s, w, n, e] = otBox(id);
    try {
      const d = await api("/api/landmarks_scan", { bbox: [s, w, n, e], quiet: true });
      const c = { importiert: 0, vorhanden: 0, einfach: 0, fehlt: 0 };
      d.items.forEach((i) => { c[i.status] += 1; });
      const parts = [c.importiert && `${c.importiert} vom Airportbuilder importiert`, c.vorhanden && `${c.vorhanden} aus anderen Paketen vorhanden`,
        c.einfach && `${c.einfach} nur als einfache Form`, c.fehlt && `${c.fehlt} fehlen`].filter(Boolean);
      OT.info.set(id, `<p><b>${esc(id)}:</b> ${parts.length ? `Landmarken: ${parts.join(", ")}.` : "Keine Landmarken bekannt."}${c.einfach + c.fehlt ? ` <button type="button" class="btn tiny" data-lm="${esc(id)}">Vorschläge ansehen</button>` : ""}</p>`);
    } catch (x) { OT.info.set(id, `<p><b>${esc(id)}:</b> ${esc(x.message)}</p>`); }
    drawSelection();
  }
}
$("#ot-lm").addEventListener("click", checkTileLandmarks);
$("#ot-lm-info").addEventListener("click", (e) => {
  const id = e.target.dataset.lm;
  if (!id) return;
  const [s, w, n, x] = otBox(id);
  lmScan({ bbox: [s, w, n, x] }, `Kachel ${id}`);
});
let otWas = false;
window.addEventListener("ab-nav", () => {
  const on = otTab();
  OT.hint = "";
  if ($("#or-ahead")) $("#or-ahead").checked = S.settings?.ortho_ahead !== false;
  if (S.settings) {
    if (OT.star !== undefined && OT.star !== otStar()) { OT.pick = RT.src.pick = null; if (RT.plan) clearPlan(); }      // in den Einstellungen geändert
    OT.star = otStar();
  }
  if (on && !otWas) { OT.look.clear(); OT.rated = RT.src.rated = ""; loadTiles(); } else drawTiles();      // Einstellungen können sich geändert haben: neu fragen
  otWas = on;
  drawSources();
  SOURCE_LISTS.forEach((l) => l.rate());
});
window.addEventListener("ab-changes", () => { if (OT.loaded) loadTiles(); });
// Nach dem Erzeugen: Landmarken der gewählten Kacheln zur Auswahl stellen, sie kommen in dieselbe Änderung
function tileLandmarks(change, ids) {
  const boxes = ids.map(otBox);
  const pick = (i, f) => f(...boxes.map((b) => b[i]));
  return lmScan({ bbox: [pick(0, Math.min), pick(1, Math.min), pick(2, Math.max), pick(3, Math.max)] }, "In den neuen Ortho-Kacheln", change);
}

// ------------------------------------------------------------------ Zwischenstand des Reiters „Orthos“
const otKey = () => (OT.sel.size ? JSON.stringify([[...OT.sel].sort(), $("#ot-zl").value, $("#ot-area").value, otSource()]) : "");
registerArea("orthos", {
  ready: () => OT.sel.size > 0,
  key: otKey,
  phase: () => (!OT.sel.size ? "leer" : OT.made?.key === otKey() ? changePhase(OT.made.id) : "offen"),
  dump: () => ({ tiles: [...OT.sel], zl: $("#ot-zl").value, area: $("#ot-area").value, source: otSource(),
    lm: $("#ot-with-lm").checked, change: OT.made?.key === otKey() ? OT.made.id : "", step: NAV.step.orthos }),
  load(d) {
    OT.sel = new Set(d?.tiles); OT.info.clear(); OT.look.clear(); OT.made = null; OT.hint = "";
    if (tilePlan()) clearPlan();
    Object.assign(RT, { jobTiles: null, built: "", msg: "", wantLandmarks: false, autoImport: false });
    Object.assign(RG, { data: null, built: false }); RG.marks.clear(); RG.pins.clear(); RG.layer.clearLayers();
    rgDraw(); $("#rg-notes").innerHTML = ""; $("#rg-sum").innerHTML = "";
    for (const id of ["#ot-zl", "#ot-area"]) $(id).value = ($(id).querySelector("option[selected]") || $(id).options[0]).value;
    if (d) { $("#ot-zl").value = d.zl; $("#ot-area").value = d.area; }
    OT.pick = d ? d.source : null;
    $("#ot-with-lm").checked = d ? d.lm : $("#ot-with-lm").defaultChecked;
    resetSteps("orthos"); NAV.step.orthos = d?.step || "tiles";
    drawScope(); if (OT.loaded) tileSummary(); drawTiles(); navDraw();
    if (d?.change) OT.made = { id: d.change, key: otKey() };
  },
});
