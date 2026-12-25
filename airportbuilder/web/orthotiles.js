/* Vorhandene Ortho-Kacheln auf der Karte: aktiv, inaktiv, im Backup, eigene und fremde. Auswählen, schalten, aktualisieren. */
"use strict";

const OT = { tiles: [], sel: new Set(), layer: L.layerGroup(), loaded: false, info: new Map() };
const OT_STATE = { aktiv: ["rt-new", "aktiv"], verdeckt: ["rt-old", "verdeckt"], inaktiv: ["ch-back", "inaktiv"], backup: ["ch-back", "im Backup"], erzeugt: ["ch-ready", "noch nicht importiert"] };
const otOn = (t) => t.state === "aktiv" || t.state === "verdeckt";
const otTab = () => $("#tab-route").classList.contains("active");
const zlText = (zl) => Object.entries(zl).sort((a, b) => b[0] - a[0]).map(([z, n]) => `ZL${z} (${n.toLocaleString("de")} Texturen)`).join(", ");
// maßgebliches Paket je Kachel: das sichtbare, sonst das erste inaktive
const otMain = (id) => { const t = OT.tiles.filter((x) => x.tile === id); return t.find((x) => x.state === "aktiv") || t[0]; };

async function loadTiles() {
  try { OT.tiles = (await api("/api/tiles", {})).tiles; OT.loaded = true; } catch (_) { OT.tiles = []; }
  for (const id of [...OT.sel]) if (!otMain(id)) OT.sel.delete(id);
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
      if (RT.drawing || LM_picking()) return;
      L.DomEvent.stop(e);
      if (OT.sel.has(id)) OT.sel.delete(id); else { OT.sel.add(id); $("#ot-area").value = t.own ? "fine" : "all"; }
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
  drawSelection();
}
const LM_picking = () => typeof LM !== "undefined" && LM.picking;
map.on("zoomend", () => { if (OT.loaded && otTab()) drawTiles(); });

function drawSelection() {
  const ids = [...OT.sel].sort();
  $("#ot-hint").textContent = !OT.tiles.length ? "Noch keine Orthos gefunden." : ids.length ? `${ids.length} Kachel${ids.length === 1 ? "" : "n"} ausgewählt. Ein weiterer Klick hebt die Auswahl auf.`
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
  const tiles = [...OT.sel].map((id) => ({ tile: id, zl, all, folder: otMain(id).folder }));
  const d = await withBusy("Kacheln und Bildquellen werden geprüft …", () => api("/api/tiles/plan", { tiles }));
  if (!d) return;
  showPlan(d);
  $("#rt-result").scrollIntoView({ block: "start", behavior: "smooth" });
  checkTileLandmarks();
}
$("#ot-plan").addEventListener("click", planTiles);
async function checkTileLandmarks() {
  for (const id of [...OT.sel]) {
    OT.info.set(id, `<p><b>${esc(id)}:</b> Landmarken werden geprüft …</p>`); drawSelection();
    const [[s, w], [n, e]] = otMain(id).bounds;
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
  const [[s, w], [n, x]] = otMain(id).bounds;
  lmScan({ bbox: [s, w, n, x] }, `Kachel ${id}`);
});
$("#rt-tiles").addEventListener("click", (e) => { if (e.target.dataset.renew) RT.tilesMode = false; });
$$(".tabs button").forEach((b) => b.addEventListener("click", () => { if (b.dataset.tab === "route") loadTiles(); else drawTiles(); }));
window.addEventListener("ab-changes", () => { if (OT.loaded) loadTiles(); });
