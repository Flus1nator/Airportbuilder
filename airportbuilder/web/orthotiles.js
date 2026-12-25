/* Vorhandene Ortho-Kacheln auf der Karte: aktiv, inaktiv, im Backup, eigene und fremde. Auswählen, schalten, aktualisieren. */
"use strict";

const OT = { tiles: [], sel: new Set(), layer: L.layerGroup(), loaded: false, info: new Map() };
const OT_STATE = { aktiv: ["rt-new", "aktiv"], verdeckt: ["rt-old", "verdeckt"], inaktiv: ["ch-back", "inaktiv"], backup: ["ch-back", "im Backup"], erzeugt: ["ch-ready", "noch nicht importiert"] };
const otOn = (t) => t.state === "aktiv" || t.state === "verdeckt";
const otTab = () => at("orthos") || NAV.area === "route";       // entlang der Route nur zur Ansicht
const zlText = (zl) => Object.entries(zl).sort((a, b) => b[0] - a[0]).map(([z, n]) => `ZL${z} (${n.toLocaleString("de")} Texturen)`).join(", ");
// maßgebliches Paket je Kachel: das sichtbare, sonst das erste inaktive
const otMain = (id) => { const t = OT.tiles.filter((x) => x.tile === id); return t.find((x) => x.state === "aktiv") || t[0]; };

const otBox = (id) => { const s = parseInt(id.slice(0, 3), 10), w = parseInt(id.slice(3), 10); return [s, w, s + 1, w + 1]; };

async function loadTiles() {
  try { OT.tiles = (await api("/api/tiles", {})).tiles; OT.loaded = true; } catch (_) { OT.tiles = []; }
  const planned = new Set((tilePlan()?.tiles || []).map((t) => t.id));          // auch Kacheln, für die es noch kein Paket gibt
  for (const id of [...OT.sel]) if (!otMain(id) && !planned.has(id) && !OT.fresh?.has(id)) OT.sel.delete(id);
  const ids = [...new Set(OT.tiles.map((t) => t.tile))].map(otMain), n = (f) => ids.filter(f).length;
  const parts = [[n(otOn), "aktiv"], [n((t) => t.state === "backup"), "im Backup"], [n((t) => ["inaktiv", "erzeugt"].includes(t.state)), "nicht aktiv"]].filter(([k]) => k).map(([k, t]) => `${k} ${t}`);
  stepInfo("orthos", parts.length ? `Kacheln: ${parts.join(", ")}` : "Noch keine Orthos gefunden");
  drawTiles();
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
    box.on("click", (e) => {
      if (!at("orthos") || LM_picking()) return;
      L.DomEvent.stop(e);
      if (OT.sel.has(id)) OT.sel.delete(id); else { OT.sel.add(id); $("#ot-area").value = t.own ? "fine" : "all"; }
      if (tilePlan()) clearPlan();
      drawTiles();
    });
    box.addTo(OT.layer);
    const b = L.latLngBounds(t.bounds), wide = map.latLngToContainerPoint(b.getNorthEast()).x - map.latLngToContainerPoint(b.getNorthWest()).x;
    if (wide > 44) {
      L.marker(b.getCenter(), { interactive: false, icon: L.divIcon({ className: "ot-label", iconSize: [84, 34],
        html: `<b>ZL${zl[0]}</b>${wide > 90 ? `<span>${t.own ? "Airportbuilder" : esc(t.pack.split(/[_\s]/)[0].replace(/^[zy]/, ""))}</span>` : ""}` }) }).addTo(OT.layer);
    }
  }
  OT.layer.eachLayer((l) => l.bringToBack?.());
  drawSelection(); drawOrthoBar();
}
const LM_picking = () => typeof LM !== "undefined" && LM.picking;
map.on("zoomend", () => { if (OT.loaded && otTab()) drawTiles(); });

function drawSelection() {
  const ids = [...OT.sel].sort();
  $("#ot-hint").textContent = !OT.tiles.length && !ids.length ? "Noch keine Orthos gefunden." : ids.length ? `${ids.length} Kachel${ids.length === 1 ? "" : "n"} ausgewählt. Ein weiterer Klick hebt die Auswahl auf.`
    : "Zum Auswählen eine Kachel auf der Karte anklicken.";
  $("#ot-update").classList.toggle("hidden", !ids.length);
  $("#ot-list").innerHTML = ids.map((id) => OT.tiles.filter((t) => t.tile === id).map((t) => {
    const [cls, label] = OT_STATE[t.state], on = otOn(t);
    return `<li><div class="row"><b class="grow">${esc(id)}</b>${t.linked ? '<span class="pill rt-old">verknüpft</span>' : ""}<span class="pill ${cls}">${label}</span></div>
      <div class="muted small">${esc(t.pack)}<br>${t.own ? "Mit Airportbuilder erzeugt" : "Bereits vorhanden, nicht vom Airportbuilder"}<br>${esc(zlText(t.zl))}${t.linked ? `<br>Liegt in: ${esc(t.linked)}` : ""}</div>
      <button type="button" class="btn tiny" data-folder="${esc(t.folder)}" data-on="${on ? "" : "1"}">${on ? "Deaktivieren" : "Aktivieren"}</button></li>`;
  }).join("")).join("");
  $("#ot-lm-info").innerHTML = ids.map((id) => OT.info.get(id)).filter(Boolean).join("");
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
  if (!CH.list.length) await refreshChanges();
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

// ------------------------------------------------------------------ Aktualisieren
async function planTiles() {
  if (!OT.sel.size) return;
  const zl = Number($("#ot-zl").value), all = $("#ot-area").value === "all";
  const tiles = [...OT.sel].map((id) => ({ tile: id, zl, all, folder: otMain(id)?.folder }));
  const d = await withBusy("Kacheln und Bildquellen werden geprüft …", () => api("/api/tiles/plan", { tiles }));
  if (!d) return;
  showPlan(d);
  $("#rt-result").scrollIntoView({ block: "start", behavior: "smooth" });
  checkTileLandmarks();
}
// Neue Detailstufe, anderer Bereich oder andere Auswahl: Der alte Plan gilt nicht mehr
for (const id of ["#ot-zl", "#ot-area"]) $(id).addEventListener("change", () => { if (tilePlan()) clearPlan(); });

// ------------------------------------------------------------------ Leiste unter „Orthos und Landmarken“: wirkt auf den offenen Schritt
function orthoStep() {
  if (at("orthos")) {
    const p = tilePlan(), t = p?.total, tight = !!p && t.disk_mb * 1.05 > p.free_mb, made = RT.jobTiles && RT.built;
    return { plan: OT.sel.size > 0, build: !!t?.textures && !tight, import: !!made,
      note: (RT.jobTiles && RT.msg) || (!OT.sel.size && !p ? "Zuerst eine Kachel auf der Karte anklicken."
        : !p ? "„Prüfen“ zeigt Bildquelle und Datenmenge für die neue Detailstufe." : !t.textures ? "Geprüft: Hier gibt es nichts zu erzeugen." : tight ? "Geprüft: Der Speicherplatz reicht nicht."
          : `Geprüft: ${t.textures.toLocaleString("de")} Texturen, rund ${gb(t.disk_mb)}.`) };
  }
  const big = frameBox().km > LM_MAX_KM;
  if (at("landmarks")) {
    const n = LM.on.size, k = lmKept();
    return { plan: !big, build: n > 0, import: k > 0,
      note: big ? "Bitte näher heranzoomen." : k ? `${k === 1 ? "1 Landmarke ist" : `${k} Landmarken sind`} erzeugt und noch nicht importiert.`
        : LM.scanned ? `Ausgewählt: ${n === 1 ? "1 Landmarke" : `${n} Landmarken`}.` : "„Prüfen“ sucht Landmarken im Rahmen." };
  }
  return { plan: !big, build: false, import: false, note: big ? "Bitte näher heranzoomen." : RG.data ? "Vorschläge lassen sich oben direkt umsetzen." : "„Prüfen“ untersucht alles im Rahmen." };
}
function drawOrthoBar() {
  if (typeof RG === "undefined") return;                   // beim Laden der Seite
  const s = orthoStep(), busy = RT.running && at("orthos");
  $("#or-note").textContent = busy ? "" : s.note;
  $("#or-actions").classList.toggle("hidden", !!busy);
  $("#or-plan").disabled = !s.plan; $("#or-build").disabled = !s.build; $("#or-import").disabled = !s.import;
}
$("#or-plan").addEventListener("click", () => (at("orthos") ? planTiles() : at("landmarks") ? lmScan({ bbox: frameBox().bbox }, "") : rgScan()));
$("#or-build").addEventListener("click", () => (at("orthos") ? build(false, true) : lmBuild()));
$("#or-import").addEventListener("click", () => (at("orthos") ? importBuilt() : lmImportAll()));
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
window.addEventListener("ab-nav", () => { const on = otTab(); if (on && !otWas) loadTiles(); else drawTiles(); otWas = on; });
window.addEventListener("ab-changes", () => { if (OT.loaded) loadTiles(); });
