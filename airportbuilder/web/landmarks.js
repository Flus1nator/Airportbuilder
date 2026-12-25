/* Schritt „Landmarken“: Bereich im Rahmen überprüfen, Vorschläge auswählen, erzeugen, ansehen, importieren. */
"use strict";

const LM = { items: [], on: new Set(), built: [], keep: new Map(), layer: L.layerGroup(), pins: new Map(), picking: false, title: "", change: "", notes: [], more: 0 };
const lmTab = () => at("landmarks");
const lmItem = (id) => LM.items.find((x) => x.id === id) || LM.built.flatMap((b) => b.items).find((x) => x.id === id);
const lmNum = (v) => Number(v).toLocaleString("de-DE", { maximumFractionDigits: 1 });
const LM_STATE = { importiert: ["rt-new", "in X-Plane"], vorhanden: ["rt-old", "schon vorhanden"], einfach: ["rt-old", "einfache Form"], fehlt: ["ch-back", "fehlt"] };
const LM_MAX_KM = 650;

// ------------------------------------------------------------------ Rahmen: feste Größe, die Karte darunter bestimmt den Bereich
const lmFrame = L.DomUtil.create("div", "lm-frame hidden", map.getContainer());
lmFrame.innerHTML = "<span></span>";
function frameBox() {
  const c = map.getSize(), side = Math.round(Math.min(c.x, c.y) * 0.74), x = Math.round((c.x - side) / 2), y = Math.round((c.y - side) / 2);
  Object.assign(lmFrame.style, { left: `${x}px`, top: `${y}px`, width: `${side}px`, height: `${side}px` });
  const nw = map.containerPointToLatLng([x, y]), se = map.containerPointToLatLng([x + side, y + side]);
  const mid = (nw.lat + se.lat) / 2;
  return { bbox: [se.lat, nw.lng, nw.lat, se.lng], km: Math.max(map.distance([mid, nw.lng], [mid, se.lng]), map.distance(nw, [se.lat, nw.lng])) / 1000 };
}
function showFrame() {
  const on = (lmTab() || at("region")) && !LM.picking;
  lmFrame.classList.toggle("hidden", !on);
  if (!on) return;
  const f = frameBox(), big = f.km > LM_MAX_KM, km = `${f.km < 10 ? lmNum(f.km) : Math.round(f.km)} × ${f.km < 10 ? lmNum(f.km) : Math.round(f.km)} km`;
  lmFrame.classList.toggle("big", big);
  lmFrame.firstChild.textContent = big ? "Bitte näher heranzoomen" : km;
  $("#lm-size").textContent = $("#rg-size").textContent = km;
  drawOrthoBar();
  $("#rg-where").textContent = big ? `Der Bereich ist zu groß, höchstens ${LM_MAX_KM} km. Bitte näher heranzoomen.`
    : "Geprüft wird alles im Rahmen auf der Karte: Orthos, Landmarken und Airports. Mit Zoom und Verschieben der Karte legst du ihn fest.";
  $("#lm-where").textContent = big ? `Der Bereich ist zu groß, höchstens ${LM_MAX_KM} km. Bitte näher heranzoomen.`
    : f.km > 150 ? "Bei dieser Größe werden nur sehr hohe oder bekannte Bauwerke gesucht. Näher heranzoomen bringt mehr Vorschläge."
      : "Der Rahmen auf der Karte zeigt den Bereich. Mit Zoom und Verschieben der Karte legst du ihn fest.";
}
map.on("move zoom resize", showFrame);

// ------------------------------------------------------------------ Suche
function lmTake(d, title, change = "") {
  LM.items = d.items; LM.title = title; LM.change = change || "";
  LM.on = new Set(d.items.filter((x) => x.status === "fehlt" || x.status === "einfach").map((x) => x.id));
  LM.notes = [d.note, d.more ? `${d.more} weniger auffällige Bauwerke sind nicht aufgeführt. Näher heranzoomen zeigt sie.` : ""].filter(Boolean);
  LM.scanned = true;
}
async function lmScan(body, title, change = "") {
  const d = await withBusy("Landmarken und vorhandene Szenerie werden geprüft. Das kann eine Minute dauern …", () => api("/api/landmarks_scan", body));
  if (!d) return;
  lmTake(d, title, change);
  if (!lmTab()) go("landmarks");
  lmDraw();
  if (!body.bbox && d.items.length) map.fitBounds(L.latLngBounds(d.items.map((x) => [x.lat, x.lon])).pad(0.1));
  $("#lm-step2").scrollIntoView({ block: "start", behavior: "smooth" });
}

function lmRow(it, checked, group) {
  const made = group === "lm-on" && LM.built.some((b) => b.state !== "importiert" && b.items.some((x) => x.id === it.id));
  const st = made ? ["ch-ready", "erzeugt"] : LM_STATE[it.status];
  return `<li data-id="${esc(it.id)}"><input type="checkbox" class="${group}" aria-label="${esc(it.name)}"${checked ? " checked" : ""}${it.status === "importiert" ? ' title="Ankreuzen, um sie neu zu erzeugen und beim Import zu aktualisieren"' : ""}>
    <div class="lm-text"><button type="button" class="lm-go" title="Auf der Karte zeigen">${esc(it.name)}</button>
      <div class="muted small">${it.estimated && group === "lm-on" ? `<label class="lm-h" title="Höhe nicht belegt. Hier lässt sie sich anpassen.">ca. <input type="number" min="5" max="400" step="0.5" value="${it.height}"> m, geschätzt</label>`
        : `${it.estimated ? "ca. " : ""}${lmNum(it.height)} m`}</div>
      ${group === "lm-on" && it.info && !["fehlt", "importiert"].includes(it.status) ? `<div class="small muted">${esc(it.info)}</div>` : ""}</div>
    ${st && group === "lm-on" ? `<span class="pill ${st[0]}">${st[1]}</span>` : ""}
    <button type="button" class="btn tiny lm-3d">3D</button>${it.custom && group === "lm-on" ? '<button type="button" class="btn tiny lm-del" title="Aus der Liste entfernen">✕</button>' : ""}</li>`;
}
function lmDraw() {
  $("#lm-step2").classList.toggle("hidden", !LM.scanned);
  $("#lm-count").textContent = `${LM.on.size} von ${LM.items.length}`;
  $("#lm-notes").innerHTML = [LM.title && `${esc(LM.title)}.`, ...LM.notes.map(esc), !LM.items.length && "Hier wurden keine Landmarken gefunden."].filter(Boolean).map((t) => `<p class="muted">${t}</p>`).join("");
  const groups = [...new Set(LM.items.map((x) => x.group))];
  $("#lm-groups").innerHTML = groups.map((g) => {
    const its = LM.items.filter((x) => x.group === g), can = its.filter((x) => x.status !== "importiert"), on = its.filter((x) => LM.on.has(x.id)).length;
    return `<label class="check lm-group"><input type="checkbox" data-group="${esc(g)}"${can.length && on === can.length ? " checked" : ""}${can.length ? "" : " disabled"}>
      <b>${esc(g)}</b> <span class="muted small">${on} von ${its.length}</span></label><ul class="list lm-list">${its.map((it) => lmRow(it, LM.on.has(it.id), "lm-on")).join("")}</ul>`;
  }).join("");
  for (const box of $$("#lm-groups [data-group]")) {
    const its = LM.items.filter((x) => x.group === box.dataset.group && x.status !== "importiert"), on = its.filter((x) => LM.on.has(x.id)).length;
    box.indeterminate = on > 0 && on < its.length;
  }
  if (LM.scanned) stepInfo("landmarks", `${LM.on.size} von ${LM.items.length} Vorschlägen ausgewählt`, true);
  drawBuilt(); drawPins(); drawOrthoBar();
}
function drawBuilt() {
  const wait = LM.built.filter((b) => b.state !== "importiert");
  $("#lm-step3").innerHTML = wait.map((b) => {
    const off = LM.keep.get(b.change) || new Set(), n = b.items.filter((x) => !off.has(x.id)).length;
    return `<div class="card" data-change="${esc(b.change)}"><div class="card-title">Ansehen und importieren <span class="pill ${b.state === "backup" ? "ch-back" : "ch-ready"}">${b.state === "backup" ? "im Backup" : "erzeugt"}</span></div>
      <div class="muted small">${esc(b.title)}. In X-Plane ist davon noch nichts. Mit „3D“ ansehen, was nicht gefällt abwählen.</div>
      <ul class="list lm-list">${b.items.map((it) => lmRow(it, !off.has(it.id), "lm-keep")).join("")}</ul>
      ${b.state === "backup" ? `<button class="btn wide lm-import"${n ? "" : " disabled"}>Wieder importieren</button>` : ""}</div>`;
  }).join("");
}
function drawPins() {
  LM.layer.clearLayers(); LM.pins.clear();
  const made = LM.built.flatMap((b) => b.items), all = new Map([...made, ...LM.items].map((x) => [x.id, x]));
  for (const it of all.values()) {
    const col = made.some((x) => x.id === it.id) ? "#4fd08a" : LM.on.has(it.id) ? "#ffb454" : "#8b93a3";
    const pin = L.circleMarker([it.lat, it.lon], { radius: 7, weight: 2, color: col, fillColor: col, fillOpacity: .5 });
    pin.bindTooltip(`${esc(it.name)}, ${lmNum(it.height)} m`);
    pin.on("click", (e) => { L.DomEvent.stop(e); window.AB_landmark3d(it.id); });
    pin.addTo(LM.layer); LM.pins.set(it.id, pin);
  }
}
async function lmLoad() {
  try { LM.built = (await api("/api/landmarks", {})).built; } catch (_) { LM.built = []; }
  lmDraw();
}
let lmWas = false;
window.addEventListener("ab-nav", () => {
  const on = lmTab();
  if (on && !lmWas) { LM.layer.addTo(map); lmLoad(); }
  if (!on) { LM.layer.remove(); lmPick(false); }
  lmWas = on;
  showFrame();
});
window.addEventListener("ab-changes", () => { if (lmTab()) lmLoad(); });

$("#tab-landmarks").addEventListener("change", async (e) => {
  const t = e.target, id = t.closest("li")?.dataset.id;
  if (t.dataset.group) LM.items.forEach((x) => { if (x.group === t.dataset.group && x.status !== "importiert") { if (t.checked) LM.on.add(x.id); else LM.on.delete(x.id); } });
  else if (t.classList.contains("lm-on")) { if (t.checked) LM.on.add(id); else LM.on.delete(id); }
  else if (t.classList.contains("lm-keep")) {
    const c = t.closest("[data-change]").dataset.change, off = LM.keep.get(c) || new Set();
    if (t.checked) off.delete(id); else off.add(id);
    LM.keep.set(c, off);
  } else if (t.type === "number") {
    try { Object.assign(lmItem(id), (await api("/api/landmarks_height", { id, height: Number(t.value) })).item); } catch (x) { alert(x.message); }
  } else return;
  lmDraw();
});
$("#tab-landmarks").addEventListener("click", async (e) => {
  if (e.target.classList.contains("lm-import")) return lmImport(e.target.closest("[data-change]").dataset.change);
  const li = e.target.closest("li[data-id]");
  if (!li) return;
  const it = lmItem(li.dataset.id);
  if (e.target.closest(".lm-3d")) window.AB_landmark3d(it.id);
  else if (e.target.closest(".lm-go")) { map.setView([it.lat, it.lon], 17); LM.pins.get(it.id)?.openTooltip(); }
  else if (e.target.closest(".lm-del")) {
    await api("/api/landmarks_remove", { id: it.id }).catch((x) => alert(x.message));
    LM.items = LM.items.filter((x) => x.id !== it.id); LM.on.delete(it.id); lmDraw();
  }
});
async function lmBuild() {
  const d = await withBusy("Landmarken werden erzeugt …", () => api("/api/landmarks_build", { ids: LM.items.filter((x) => LM.on.has(x.id)).map((x) => x.id), change: LM.change }));
  if (!d) return;
  LM.built = d.built; LM.on.clear(); LM.change = "";
  logLine(`${d.count} Landmarken erzeugt`);
  lmDraw(); refreshChanges();
  $("#lm-step3").scrollIntoView({ block: "start", behavior: "smooth" });
  if (d.skipped.length) await ask("Nicht erzeugt", d.skipped.map((x) => `<p>${esc(x)}</p>`).join(""), [["ok", "Schließen", "primary"]]);
}
// Erzeugt, noch nicht importiert und nicht abgewählt
const lmWaiting = () => LM.built.filter((b) => b.state === "erzeugt").map((b) => [b.change, b.items.filter((x) => !LM.keep.get(b.change)?.has(x.id)).length]).filter(([, n]) => n);
const lmKept = () => lmWaiting().reduce((s, [, n]) => s + n, 0);
async function lmImportAll() {
  for (const [change] of lmWaiting()) if (!await lmImport(change)) return;
}
async function lmImport(change) {
  const b = LM.built.find((x) => x.change === change), off = LM.keep.get(change) || new Set();
  const ids = b.items.filter((x) => !off.has(x.id)).map((x) => x.id);
  if (await followTask(() => api("/api/landmarks_import", { change, ids }), "Landmarken werden importiert …")) {
    LM.items.forEach((x) => { if (ids.includes(x.id)) Object.assign(x, { status: "importiert", info: "Schon in X-Plane importiert." }); });
    lmDraw();
    logLine(`${ids.length} Landmarken importiert. X-Plane zeigt sie nach dem nächsten Start.`);
    return true;
  }
  return false;
}

// ------------------------------------------------------------------ eigenes Gebäude aus OSM
function lmPick(on) {
  if (LM.picking === on) return;
  LM.picking = on;
  $("#lm-add").textContent = on ? "Abbrechen" : "＋ Gebäude von der Karte wählen";
  hint(on ? "Auf der Karte das Gebäude anklicken" : "");
  showFrame();
}
$("#lm-add").addEventListener("click", () => lmPick(!LM.picking));
map.on("click", async (e) => {
  if (!LM.picking) return;
  lmPick(false);
  const d = await withBusy("OpenStreetMap wird gefragt …", () => api("/api/landmarks_osm", { lat: e.latlng.lat, lon: e.latlng.lng }));
  if (!d) return;
  $("#lm-found-list").innerHTML = d.buildings.length ? d.buildings.map((b) => `<li data-osm="${esc(b.osm)}"><div class="lm-text">${esc(b.name || "Ohne Namen")}
      <div class="muted small">${b.known ? `${lmNum(b.height)} m` : "Höhe unbekannt, 8 m angenommen"} · ${b.detailed ? `${b.parts} 3D-Teile` : "nur Grundriss"}</div></div>
      <button type="button" class="btn tiny">Hinzufügen</button></li>`).join("") : '<li class="muted">Hier kennt OpenStreetMap kein Gebäude.</li>';
  $("#lm-found").classList.remove("hidden");
  $("#lm-found").scrollIntoView({ block: "nearest" });
});
$("#lm-found-close").addEventListener("click", () => $("#lm-found").classList.add("hidden"));
$("#lm-found-list").addEventListener("click", async (e) => {
  const li = e.target.closest("li[data-osm]");
  if (!li || !e.target.closest("button")) return;
  const name = prompt("Name der Landmarke:", li.querySelector(".lm-text").firstChild.textContent.trim());
  if (name === null) return;
  try {
    const d = await api("/api/landmarks_add", { osm: li.dataset.osm, name });
    LM.items = d.items; LM.on.add(d.added); LM.scanned = true;
    lmDraw();
    $("#lm-found").classList.add("hidden");
    window.AB_landmark3d(d.added);
  } catch (x) { alert(x.message); }
});
refreshChanges();
