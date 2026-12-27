/* Flugroute: einlesen, vorhandene Orthos prüfen, Detailstufen und Luftbilder zeigen, Orthos erzeugen. */
"use strict";

const PROFILE = -1;          // Qualitätsstufe „Flugprofil optimiert“
// ends: Start („from“) und Ziel („to“), die neu gewählt oder eingetippt sind
const RT = { route: null, rules: "vfr", plan: null, renew: new Set(), ends: new Set(), src: { pick: null, rates: null, rated: "" }, group: L.featureGroup().addTo(map), grid: L.layerGroup(), img: null, timer: null };
// Gewählte Bildquelle einer Liste, sonst der Favorit. "" = Automatisch
const sourceOf = (state) => state.pick ?? (S.settings?.ortho_source || "");
// Kacheln, durch die die Route führt, in Flugrichtung
function routeTiles() {
  const pts = RT.route?.points || [], out = new Set();
  const two = (v, n) => (v < 0 ? "-" : "+") + String(Math.abs(v)).padStart(n, "0");
  const add = (lat, lon) => out.add(two(Math.floor(lat), 2) + two(Math.floor(lon), 3));
  pts.forEach((p, i) => {
    const q = pts[i + 1] || p, n = Math.max(1, Math.ceil(Math.max(Math.abs(q.lat - p.lat), Math.abs(q.lon - p.lon)) * 50));
    for (let k = 0; k < n; k++) add(p.lat + (q.lat - p.lat) * k / n, p.lon + (q.lon - p.lon) * k / n);
  });
  return [...out];
}
// Detailstufen von grob nach fein
const ZL_COLORS = { 14: "#6a6fc9", 15: "#4a93d4", 16: "#2fb3ad", 17: "#7fcb5b", 18: "#f5d442", 19: "#ff9a3c" };
window.RT = RT;

// Plan der Route; der für einzelne Kacheln gehört zum Schritt „Orthos“
const routePlan = () => (RT.plan && !RT.plan.single_tiles ? RT.plan : null);
const tilePlan = () => (RT.plan?.single_tiles ? RT.plan : null);
const gb = (mb) => (mb >= 1000 ? `${(mb / 1000).toLocaleString("de", { maximumFractionDigits: 1 })} GB` : `${Math.round(mb)} MB`);
// Einzige Stelle für Größentexte: Überall stehen dieselben zwei Zahlen, jede mit ihrer Bedeutung
const dataSize = (total) => `${gb(total.disk_mb)} auf der Festplatte, ${gb(total.download_mb)} Download`;
const minutes = (s) => (s < 90 ? "etwa 1 Minute" : s < 5400 ? `etwa ${Math.round(s / 60)} Minuten` : `etwa ${(s / 3600).toLocaleString("de", { maximumFractionDigits: 1 })} Stunden`);

// ------------------------------------------------------------------ Route
const isRound = () => { const p = RT.route?.points; return !!p && p.length > 2 && p[0].lat === p[p.length - 1].lat && p[0].lon === p[p.length - 1].lon; };
const isSingle = () => RT.route?.points.length === 1;
const nmOf = (pts) => pts.slice(1).reduce((s, p, i) => s + map.distance([pts[i].lat, pts[i].lon], [p.lat, p.lon]), 0) / 1852;
const nmText = (v) => v.toLocaleString("de", { maximumFractionDigits: v < 100 ? 1 : 0 });

function setRoute(r, keepView) {
  RT.route = r; RT.renew.clear(); RT.undo = [];
  clearPlan();
  if (r.cruise_ft) $("#rt-alt").value = Math.round(r.cruise_ft);
  setRules(r.vfr === false ? "ifr" : r.vfr || isSingle() || !(r.cruise_ft > 9500) ? "vfr" : "ifr");
  showRoute();
  if (!keepView) map.fitBounds(isSingle() ? L.latLng(r.points[0]).toBounds(16000) : RT.group.getBounds(), { padding: [50, 50] });
  if (!isSingle()) rename();
}
function showRoute() {
  const r = RT.route, single = isSingle();
  RT.ends.clear();                                // nach jeder neuen Strecke beginnt die Wahl von Start und Ziel von vorn
  $("#rt-edit").classList.toggle("hidden", !r || single);
  $("#rt-width-row").classList.toggle("hidden", single);
  $("#rt-length").classList.toggle("hidden", !r || single);
  $("#rt-undo").disabled = !RT.undo.length;
  drawBar(); routeInfo();
  if (!r) { $("#rt-title").textContent = "Flugroute"; $("#rt-info").textContent = ""; drawRoute(); return; }
  $("#rt-title").textContent = r.name || "Flugroute";
  $("#rt-length").textContent = `${nmText(nmOf(r.points))} NM`;
  const ends = [r.points[0], r.points[r.points.length - 1]].map((p) => p.name || "freiem Punkt");
  $("#rt-info").textContent = single ? "Orthos im Umkreis von 5 km, nach außen gröber."
    : [isRound() ? `Rundkurs ab ${ends[0]}, ${r.points.length - 1} Punkte.` : `Von ${ends[0]} nach ${ends[1]}, ${r.points.length} Punkte.`, ...(r.notes || [])].join(" ");
  if (!single) { $("#rt-from").value = r.points[0].airport ? r.points[0].name : ""; $("#rt-to").value = r.points[r.points.length - 1].airport ? r.points[r.points.length - 1].name : ""; }
  drawRoute();
}
// Änderung an den Punkten: merken, neu zeichnen, Plan verwerfen
function editRoute(points, notes = []) {
  RT.undo.push(RT.route);
  RT.route = { ...RT.route, points, notes };
  clearPlan(); map.closePopup(); showRoute(); rename();
}
async function rename() {
  const r = RT.route;
  try {
    const { name } = await api("/api/route/name", { route: r });
    if (RT.route === r) { r.name = name; $("#rt-title").textContent = name; routeInfo(); }
  } catch (_) { /* ohne Namen geht es auch */ }
}
function routeInfo() {
  const r = RT.route, name = r?.name || "Eigene Route";
  $("#sub-route").textContent = !r ? "Noch keine Route" : isRound() ? `${name}, Rundkurs` : name;
  stepInfo("route-plan", !r ? "Start und Ziel, Karte, Datei oder SimBrief"
    : [isSingle() ? name : `${name}, ${nmText(nmOf(r.points))} NM`, RT.rules.toUpperCase(), `${cruise().toLocaleString("de")} ft`].join(", "), !!r);
}
$("#rt-undo").addEventListener("click", () => { RT.route = RT.undo.pop(); clearPlan(); map.closePopup(); showRoute(); });
$("#rt-clear").addEventListener("click", () => { RT.route = null; RT.undo = []; clearPlan(); map.closePopup(); showRoute(); });

const dot = (cls, text = "") => L.divIcon({ className: `rt-dot ${cls}`, iconSize: [16, 16], html: text });
function drawRoute() {
  RT.group.clearLayers();
  if (!RT.route) return;
  const pts = RT.route.points, ll = pts.map((p) => [p.lat, p.lon]), round = isRound(), n = pts.length;
  if (n > 1) {
    RT.line = [L.polyline(ll, { color: "#10131a", weight: 7, opacity: .7, interactive: false }), L.polyline(ll, { color: "#ff4fd8", weight: 3, interactive: false })];
    RT.line.forEach((l) => l.addTo(RT.group));
  }
  const live = (i, pos) => {                     // Linie beim Ziehen mitführen
    const q = ll.slice(); q[i] = [pos.lat, pos.lng];
    if (round && i === 0) q[n - 1] = q[0];
    RT.line?.forEach((l) => l.setLatLngs(q));
  };
  pts.forEach((p, i) => {
    if (round && i === n - 1) return;
    const m = L.marker([p.lat, p.lon], { draggable: n > 1, icon: dot(p.airport ? "ap" : ""), zIndexOffset: 500, autoPan: true })
      .bindTooltip(esc(p.name || `Punkt ${i + 1}`), { permanent: p.airport, direction: "right", offset: [8, 0], className: "rt-wp" });
    m.on("drag", (e) => live(i, e.latlng));
    m.on("dragend", () => {
      const at = m.getLatLng(), q = pts.slice();
      q[i] = { lat: at.lat, lon: at.lng, name: p.airport || p.kind ? "" : p.name, alt_ft: null, airport: false, kind: "", via: "" };
      if (round && i === 0) q[n - 1] = { ...q[0] };
      if (q[i + 1]) q[i + 1] = { ...q[i + 1], via: "" };
      editRoute(q);
    });
    if (n > 1) {
      m.on("click", () => pointPopup(i));
      m.on("contextmenu", (e) => { L.DomEvent.stop(e); airportPopup(i); });
    }
    m.addTo(RT.group);
  });
  for (let i = 0; i + 1 < n; i++) {               // Griffe zum Einfügen
    const a = map.project(ll[i]), b = map.project(ll[i + 1]);
    if (a.distanceTo(b) < 46) continue;
    const mid = map.unproject(a.add(b).divideBy(2));
    const m = L.marker(mid, { draggable: true, icon: dot("mid", "+"), title: "Punkt einfügen: anklicken oder ziehen" });
    const insert = (at) => { const q = pts.slice(); q.splice(i + 1, 0, { lat: at.lat, lon: at.lng, name: "", airport: false }); if (q[i + 2]) q[i + 2] = { ...q[i + 2], via: "" }; editRoute(q); };
    m.on("drag", (e) => { const q = ll.slice(); q.splice(i + 1, 0, [e.latlng.lat, e.latlng.lng]); RT.line.forEach((l) => l.setLatLngs(q)); });
    m.on("dragend", () => insert(m.getLatLng()));
    m.on("click", () => insert(mid));
    m.addTo(RT.group);
  }
}
map.on("zoomend", () => { if (RT.route && !RT.drawing) drawRoute(); });

function pointPopup(i) {
  const pts = RT.route.points, p = pts[i], few = pts.length - (isRound() ? 1 : 0) <= 2;
  const el = L.DomUtil.create("div", "rt-pop");
  el.innerHTML = `<b>${esc(p.name || `Punkt ${i + 1}`)}</b><div class="muted small">${p.lat.toFixed(4)}, ${p.lon.toFixed(4)}${p.via && p.via !== "DCT" ? `, über ${esc(p.via)}` : ""}</div>
    <div class="row"><button class="btn tiny" data-a="ap">Zielflugplatz …</button><button class="btn tiny danger" data-a="del"${few ? " disabled" : ""}>Punkt löschen</button></div>`;
  el.addEventListener("click", (e) => {
    if (e.target.dataset.a === "ap") airportPopup(i);
    if (e.target.dataset.a === "del") {
      const round = isRound(), q = pts.filter((_, k) => k !== i);
      if (round && i === 0) q[q.length - 1] = { ...q[0] };
      editRoute(q);
    }
  });
  L.popup({ offset: [0, -4] }).setLatLng([p.lat, p.lon]).setContent(el).openOn(map);
}
// Die drei nächsten Flugplätze als Ziel. Beim Zeichnen beendet die Wahl die Route.
async function airportPopup(i, draw) {
  const pts = draw ? RT.draft : RT.route.points, p = pts[i];
  const el = L.DomUtil.create("div", "rt-pop");
  el.innerHTML = '<b>Route hier beenden</b><div class="muted small">Flugplätze werden gesucht …</div>';
  const pop = L.popup({ offset: [0, -4], minWidth: 230 }).setLatLng([p.lat, p.lon]).setContent(el).openOn(map);
  let d;
  try { d = await api("/api/route/nearest", { lat: p.lat, lon: p.lon }); } catch (e) { el.lastChild.textContent = e.message; return; }
  el.innerHTML = '<b>Route hier beenden</b><div class="muted small">Nächste Flugplätze als Ziel:</div>'
    + d.airports.map((a, k) => `<button class="btn rt-ap" data-k="${k}"><b>${esc(a.icao)}</b> ${esc(a.name)}<span class="muted small">${nmText(a.nm)} NM, Piste ${a.runway_m} m</span></button>`).join("");
  pop.update();
  el.addEventListener("click", (e) => {
    const b = e.target.closest("[data-k]");
    if (!b) return;
    const a = d.airports[b.dataset.k], end = { lat: a.lat, lon: a.lon, name: a.icao, alt_ft: a.elev, airport: true };
    const keep = pts.slice(0, i + 1), last = keep[keep.length - 1];
    if (keep.length > 1 && map.distance([last.lat, last.lon], [a.lat, a.lon]) < 1500) keep.pop();
    map.closePopup();
    if (draw) { RT.draft = [...keep, end]; finishDraw(); } else editRoute([...keep, end]);
  });
}

function setRules(v) {
  if (v !== RT.rules) RT.zl = v === "ifr" ? PROFILE : 18;
  RT.rules = v;
  $$("[data-rules]").forEach((b) => { b.classList.toggle("active", b.dataset.rules === v); b.setAttribute("aria-pressed", b.dataset.rules === v); });
  $("#rt-opt").title = v === "vfr" ? "Bringt die Punkte in die kürzeste Reihenfolge" : "Sucht zwischen Start und Ziel den Weg über Luftstraßen";
  drawQuality(); routeInfo();
}
$$("[data-rules]").forEach((b) => b.addEventListener("click", () => { setRules(b.dataset.rules); clearPlan(); }));
for (const id of ["#rt-alt", "#rt-width"]) $(id).addEventListener("change", () => { clearPlan(); routeInfo(); });
const cruise = () => Number($("#rt-alt").value) || 5000;

// ------------------------------------------------------------------ Planen, SimBrief, Optimieren, Export
async function findRoute() {
  const d = await withBusy("Route wird gesucht …", () => api("/api/route/find", { from: $("#rt-from").value, to: $("#rt-to").value, vfr: RT.rules === "vfr", cruise_ft: cruise() }));
  if (d) setRoute(d);
}
$("#rt-find").addEventListener("submit", (e) => { e.preventDefault(); findRoute(); });
const END_BOX = { from: "#rt-from", to: "#rt-to" };
for (const [end, box] of Object.entries(END_BOX)) $(box).addEventListener("input", () => { if ($(box).value.trim()) RT.ends.add(end); else RT.ends.delete(end); });
// „Start“ oder „Ziel“ aus dem Steckbrief eines Flughafens. Erst wenn beides feststeht, geht es in den Reiter „Route“
async function routeEnd(end, code) {
  $(END_BOX[end]).value = code;
  RT.ends.add(end);
  if (RT.ends.size < 2) { hintBriefly(end === "from" ? `Start: ${code}. Jetzt noch das Ziel wählen.` : `Ziel: ${code}. Jetzt noch den Start wählen.`); return; }
  if (typeof navLeave === "function" && !await navLeave("route")) return;
  go("route-plan");
  await findRoute();
}
$("#rt-sb").addEventListener("click", () => {
  const open = $("#rt-sb-box").classList.toggle("hidden") === false;
  $("#rt-sb").setAttribute("aria-expanded", open);
  if (open && !$("#rt-sb-user").value) $("#rt-sb-user").value = S.settings.simbrief_user || "";
});
$("#rt-sb-load").addEventListener("click", async () => {
  const d = await withBusy("SimBrief wird gefragt …", () => api("/api/route/simbrief", { user: $("#rt-sb-user").value }));
  if (d) setRoute(d);
});
$("#rt-sb-plan").addEventListener("click", () => {
  const q = new URLSearchParams({ orig: $("#rt-from").value.trim().toUpperCase(), dest: $("#rt-to").value.trim().toUpperCase(), fl: String(cruise()) });
  const mid = RT.route && RT.rules === "ifr" ? RT.route.points.slice(1, -1).filter((p) => p.kind).map((p, i) => (i && p.via && p.via !== "DCT" ? `${p.via} ${p.name}` : `DCT ${p.name}`)).join(" ") : "";
  if (mid) q.set("route", mid);
  openExternal(`https://dispatch.simbrief.com/options/custom?${q}`);
});
$("#rt-opt").addEventListener("click", async () => {
  const d = await withBusy("Route wird optimiert …", () => api("/api/route/optimize", { route: RT.route, vfr: RT.rules === "vfr", cruise_ft: cruise() }));
  if (!d) return;
  const same = JSON.stringify(d.route.points.map((p) => [p.lat, p.lon])) === JSON.stringify(RT.route.points.map((p) => [p.lat, p.lon]));
  if (same) { RT.route.notes = [d.note]; showRoute(); } else editRoute(d.route.points, [`${d.note} Vorher ${nmText(d.before_nm)} NM, jetzt ${nmText(d.after_nm)} NM.`]);
});
const withPlan = () => ({ ...RT.route, vfr: RT.rules === "vfr", cruise_ft: cruise() });
$("#rt-export").addEventListener("click", async () => {
  let d;
  try { d = await api("/api/route/export", { route: withPlan(), format: $("#rt-format").value }); } catch (e) { alert(e.message); return; }
  await showSaved(d, "Flugplan gespeichert");
});
$("#rt-fms").addEventListener("click", async () => {
  try {
    const d = await api("/api/route/save_fms", { route: withPlan() });
    refreshChanges(); rename();
    await ask(`${d.name} liegt im FMS`, `<p>Im Simulator im FMS oder GPS den Flugplan <b>${esc(d.name)}</b> laden.</p><p class="muted small">${esc(d.file)}</p>`, [["ok", "Schließen", "primary"]]);
  } catch (e) { alert(e.message); }
});

$("#rt-open").addEventListener("click", () => $("#rt-file").click());
$("#rt-file").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  e.target.value = "";
  if (!f) return;
  try { setRoute(await api("/api/route/import", { name: f.name, text: await f.text() })); }
  catch (err) { alert(err.message); }
});

// ------------------------------------------------------------------ Einzeichnen
RT.draft = []; RT.undo = []; RT.pen = L.layerGroup().addTo(map);
function startDraw() {
  RT.route = null; RT.undo = []; clearPlan(); showRoute();
  RT.draft = []; RT.drawing = true;
  map.doubleClickZoom.disable();
  $("#rt-draw").textContent = "Fertig";
  hint("Wegpunkte anklicken. Doppelklick oder Enter beendet die Route, Klick auf den ersten Punkt schließt sie als Rundkurs, Rechtsklick auf einen Punkt zeigt Zielflugplätze.");
  penDraw();
}
function stopDraw() {
  RT.drawing = false; RT.pen.clearLayers(); RT.rubber = null; hint(""); $("#rt-draw").textContent = "Einzeichnen";
  setTimeout(() => map.doubleClickZoom.enable(), 300);
}
function penDraw() {
  RT.pen.clearLayers();
  const ll = RT.draft.map((p) => [p.lat, p.lon]);
  L.polyline(ll, { color: "#ff4fd8", weight: 3, interactive: false }).addTo(RT.pen);
  RT.rubber = L.polyline([], { color: "#ff4fd8", weight: 2, dashArray: "5 6", interactive: false }).addTo(RT.pen);
  RT.draft.forEach((p, i) => {
    const first = i === 0 && ll.length > 2;
    const m = L.marker(ll[i], { icon: dot(first ? "first" : ""), zIndexOffset: 500 }).addTo(RT.pen);
    if (first) m.bindTooltip("Route beenden und als Rundkurs schließen", { direction: "top", offset: [0, -8] });
    m.on("click", (e) => { L.DomEvent.stop(e); if (first) { RT.draft.push({ ...RT.draft[0] }); finishDraw(); } });
    m.on("contextmenu", (e) => { L.DomEvent.stop(e); airportPopup(i, true); });
  });
}
async function finishDraw() {
  const pts = RT.draft;
  stopDraw();
  if (pts.length < 2) return;
  const round = pts.length > 2 && pts[0].lat === pts[pts.length - 1].lat && pts[0].lon === pts[pts.length - 1].lon;
  for (const i of round ? [0] : [0, pts.length - 1]) {       // Enden nahe an einem Flugplatz einrasten
    if (pts[i].airport) continue;
    try {
      const [a] = (await api("/api/route/nearest", pts[i])).airports;
      if (a && a.nm < 1.6) pts[i] = { lat: a.lat, lon: a.lon, name: a.icao, alt_ft: a.elev, airport: true };
    } catch (_) { /* ohne X-Plane-Ordner bleibt der gesetzte Punkt */ }
  }
  if (round) pts[pts.length - 1] = { ...pts[0] };
  setRoute({ name: "", points: pts, notes: [], vfr: RT.rules === "vfr", cruise_ft: cruise() }, true);
}
map.on("click", (e) => {
  if (!RT.drawing) return;
  const last = RT.draft[RT.draft.length - 1];
  if (last && map.latLngToContainerPoint([last.lat, last.lon]).distanceTo(e.containerPoint) < 5) return;   // zweiter Klick des Doppelklicks
  RT.draft.push({ lat: e.latlng.lat, lon: e.latlng.lng, name: "", airport: false });
  penDraw();
});
function penAirport(icao, lat, lon) {
  if (RT.draft[RT.draft.length - 1]?.name === icao) return;               // zweiter Klick des Doppelklicks
  const [first] = RT.draft;
  if (RT.draft.length > 2 && first.name === icao) RT.draft.push({ ...first }); else RT.draft.push({ lat, lon, name: icao, alt_ft: null, airport: true });
  if (RT.draft.length > 3 && first.name === icao) finishDraw(); else penDraw();
}
map.on("mousemove", (e) => { const p = RT.draft[RT.draft.length - 1]; if (RT.drawing && p) RT.rubber.setLatLngs([[p.lat, p.lon], e.latlng]); });
map.on("dblclick", () => { if (RT.drawing) finishDraw(); });
document.addEventListener("keydown", (e) => { if (!RT.drawing) return; if (e.key === "Enter") finishDraw(); if (e.key === "Escape") stopDraw(); });
$("#rt-draw").addEventListener("click", () => { if (RT.drawing) finishDraw(); else startDraw(); });
$("#btn-airport-ortho").addEventListener("click", async () => {
  if (!S.project) return;
  const icao = S.project.icao;
  go("route-plan");
  try { setRoute(await api("/api/route/airport", { icao })); } catch (err) { alert(err.message); }
});

// ------------------------------------------------------------------ Qualitätsstufen
const QUALITY = [[PROFILE, "Flugprofil optimiert"], [19, "Sehr hoch"], [18, "Hoch"], [16, "Mittel"], [14, "Niedrig"], [0, "Nur Landmarken"]];
function drawQuality() {
  if (!QUALITY.some(([q]) => q === RT.zl)) RT.zl = RT.rules === "ifr" ? PROFILE : 18;
  const sizes = Object.fromEntries((routePlan()?.qualities || []).map((q) => [q.zl, q]));
  $("#rt-quality").innerHTML = QUALITY.map(([zl, name]) => {
    const q = sizes[zl], sub = !zl ? "keine Orthos" : q && !q.textures ? "nichts zu erzeugen" : q ? `${dataSize(q)}, ${q.textures.toLocaleString("de")} Texturen` : "Größe nach der Prüfung";
    return `<button type="button" role="radio" aria-checked="${RT.zl === zl}" class="btn${RT.zl === zl ? " active" : ""}" data-zl="${zl}"><b>${name}</b>${zl === PROFILE ? "<span>ZL18 am Boden bis ZL14 ab FL100</span>" : zl ? `<span>ganze Route ZL${zl}</span>` : `<span>${RT.rules === "ifr" ? "um Start und Ziel" : "entlang der Route"}</span>`}<span class="muted small">${sub}</span></button>`;
  }).join("");
  $("#rt-rules-note").textContent = !RT.zl ? (RT.rules === "ifr" ? "Es werden nur Landmarken um Start und Ziel gesucht." : "Es werden nur Landmarken entlang der Route gesucht.")
    : RT.zl === PROFILE ? "Detailstufe 18 an Start und Ziel. Mit steigender Flughöhe über Grund sinkt sie, ab etwa FL100 gilt Stufe 14."
      : `Die ganze Route bekommt Detailstufe ${RT.zl}, unabhängig von der Flughöhe.`;
  $("#rt-source-box").classList.toggle("hidden", !RT.zl);
  if (typeof routeSources !== "undefined") { routeSources.draw(); routeSources.rate(); }      // orthotiles.js lädt später
  drawBar();
  stepInfo("route-quality", `${QUALITY.find(([q]) => q === RT.zl)?.[1] || `ZL${RT.zl}`}${RT.zl ? $("#rt-overlays").checked ? ", mit Overlays" : ", ohne Overlays" : ""}`);
  $("#rt-landmarks-text").textContent = RT.rules === "ifr" ? "Danach Landmarken um Start und Ziel suchen" : "Danach Landmarken entlang der Route suchen";
}
$("#rt-quality").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-zl]");
  if (!b) return;
  RT.zl = Number(b.dataset.zl);
  if (!routePlan()) { drawQuality(); return; }
  if (!RT.zl) { clearPlan(); return; }
  const d = await withBusy("Qualitätsstufe wird gewechselt …", () => api("/api/route/quality", { version: RT.plan.version, zl: RT.zl }));
  if (d) showPlan(d);
});
$("#rt-overlays").addEventListener("change", drawQuality);
// VFR: entlang der ganzen Route. IFR: nur um Start und Ziel, unterwegs ist man dafür zu hoch.
function routeLandmarks(change = "") {
  const pts = RT.route.points.map((p) => [p.lat, p.lon]), ends = [RT.route.points[0], RT.route.points[pts.length - 1]].map((p) => p.name || "freiem Punkt");
  if (RT.rules === "ifr" && pts.length > 1) return lmScan({ route: pts, ends_only: true, width_m: 15000 }, `15 km um ${[...new Set(ends)].join(" und ")}`, change);
  return lmScan({ route: pts, width_m: Math.max(2, Number($("#rt-width").value) || 3) * 1000 }, `Entlang ${RT.route.name || "der Route"}`, change);
}

// ------------------------------------------------------------------ Plan
function clearPlan(replaced = false) {
  // Andere Auswahl, Stufe oder Quelle: Für den alten Plan wird nicht länger vorgearbeitet. Einen neuen Plan beginnt der Server selbst.
  if (RT.plan && !replaced && !RT.running) api("/api/tiles/ahead", { version: RT.plan.version }).catch(() => {});
  RT.plan = null; RT.msg = "";
  $("#rt-none").classList.remove("hidden");
  stepInfo("route-result", "Erst nach der Prüfung", false);
  $("#rt-result").classList.add("hidden");
  $("#rt-import").classList.add("hidden");
  $("#rt-width-row").classList.toggle("hidden", isSingle());
  $("#rt-rules-note").classList.remove("hidden");
  $("#rt-landmarks").closest("label").classList.remove("hidden");
  RT.grid.clearLayers();
  if (RT.img) { map.removeLayer(RT.img); RT.img = null; }
  drawQuality();
  if (typeof OT !== "undefined") drawTiles();
}
function showPlan(d) {
  clearPlan(true);
  RT.plan = d;
  if (!d.single_tiles) RT.zl = d.quality;
  $("#rt-tiles-title").textContent = d.single_tiles ? "Ausgewählte Kacheln" : "Kacheln entlang der Route";
  for (const id of ["#rt-width-row", "#rt-rules-note"]) $(id).classList.toggle("hidden", d.single_tiles || (id === "#rt-width-row" && isSingle()));
  $("#rt-landmarks").closest("label").classList.toggle("hidden", d.single_tiles);
  $(d.single_tiles ? "#ot-result" : "#body-route-result").append($("#rt-result"));
  $("#rt-result").classList.remove("hidden");
  $("#rt-none").classList.toggle("hidden", !d.single_tiles);
  if (!d.single_tiles) stepInfo("route-result", `${d.tiles.filter((t) => t.state === "neu").length} von ${d.tiles.length} Kacheln fehlen, ${dataSize(d.total)}`, true);
  drawQuality(); renderProfile(); renderTiles(); renderSize(); drawPlan(); drawTiles(); drawBar();
}
async function makePlan(stay) {
  if (!RT.route) return;
  if (!RT.zl) return routeLandmarks();
  const d = await withBusy("Route wird geprüft, Gelände und Luftbildquellen werden abgefragt …", () => api("/api/route/plan", {
    route: RT.route, renew: [...RT.renew], source: sourceOf(RT.src),
    options: { vfr: RT.zl !== PROFILE, cruise_ft: cruise(), max_zl: RT.zl === PROFILE ? 18 : RT.zl, corridor_m: (Number($("#rt-width").value) || 3) * 1000 } }));
  if (d) { showPlan(d); if (stay !== true) go("route-result"); }
}
$("#rt-plan").addEventListener("click", makePlan);
// Die drei Knöpfe unten sind immer da. Ist einer gesperrt, steht darüber, was noch fehlt.
function drawBar(text) {
  if (text !== undefined) RT.msg = text;
  if (typeof OT !== "undefined") drawOrthoBar();
  const r = RT.route, p = routePlan(), t = p?.total, tight = !!p && t.disk_mb * 1.05 > p.free_mb;
  const none = !!p && !t.textures, only = !p && !RT.zl;
  $("#rt-plan").disabled = !r;
  $("#rt-plan").textContent = only ? "Landmarken suchen" : "Prüfen";
  for (const id of ["#rt-build", "#rt-both"]) $(id).disabled = !r || none || tight || only;
  $("#rt-note").textContent = (!RT.jobTiles && RT.msg) || (!r ? "Zuerst Start und Ziel eingeben, eine Route einzeichnen oder eine Datei öffnen."
    : only ? "Gefundene Landmarken wählst und erzeugst du danach im Reiter „Landmarken“."
      : !p ? "Noch nicht geprüft. „Prüfen“ zeigt Bildquellen, Datenmenge und eine Vorschau."
        : none ? "Geprüft: Hier gibt es nichts zu erzeugen." : tight ? "Geprüft: Der Speicherplatz reicht nicht."
          : `Geprüft: ${t.textures.toLocaleString("de")} Texturen, rund ${dataSize(t)}.`);
}

const STATE = { neu: ["rt-new", "wird erzeugt"], vorhanden: ["rt-old", "schon vorhanden"], meer: ["rt-old", "nur Meer"],
  ohne_quelle: ["rt-bad", "keine Bildquelle"], ohne_gelaende: ["rt-bad", "Standardszenerie fehlt"] };
const monthText = (d) => (/^\d{4}-\d{2}/.test(d) ? `${d.slice(5, 7)}/${d.slice(0, 4)}` : d);
function tileText(t) {
  if (t.state === "neu") {
    const zl = Object.entries(t.zl).sort((a, b) => b[0] - a[0]).map(([z, n]) => `${n}× ZL${z}`).join(", ");
    return `${esc(t.source)}${t.date ? `, Aufnahme ${esc(monthText(t.date))}` : ""}<br>${t.textures} Texturen: ${zl}`
      + (t.hint ? `<br><span class="rt-warn">Nicht erreichbar: ${esc(t.hint)}</span>` : "")
      + (t.matched.length ? "<br>Farben an die vorhandenen Nachbar-Orthos angeglichen" : "")
      + (t.existing ? `<br>Ersetzt in X-Plane „${esc(t.existing.pack)}“, das Paket selbst bleibt erhalten` : "");
  }
  if (t.state === "vorhanden") {
    const zl = Object.keys(t.existing.zl).map((z) => "ZL" + z).join(", ");
    return `${esc(t.existing.pack)}${zl ? ` (${zl})` : ""}` + (t.missing_zl > 0 ? "<br>Gröber, als die Route es verlangt." : "");
  }
  if (t.state === "ohne_quelle") return t.hint ? `Der Luftbilddienst antwortet gerade nicht. Bitte später noch einmal prüfen.<br>${esc(t.hint)}`
    : "Für diese Gegend ist keine Bildquelle hinterlegt oder sie ist in den Einstellungen ausgeschaltet. X-Plane zeigt sein Standardgelände.";
  if (t.state === "ohne_gelaende") return "Bitte diese Region im X-Plane-Installationsprogramm hinzufügen.";
  return "Keine Orthos nötig.";
}
function renderTiles() {
  $("#rt-tiles").innerHTML = RT.plan.tiles.map((t) => {
    const [cls, label] = STATE[t.state];
    const again = t.state === "vorhanden" && t.cells.length ? `<button class="btn tiny" data-renew="${t.id}">Trotzdem neu erzeugen</button>`
      : RT.renew.has(t.id) ? `<button class="btn tiny" data-renew="${t.id}">Vorhandene behalten</button>` : "";
    return `<li><div class="row"><b class="grow">${esc(t.id)}</b><span class="pill ${cls}">${label}</span></div><div class="muted small">${tileText(t)}</div>${again}</li>`;
  }).join("");
}
$("#rt-tiles").addEventListener("click", (e) => {
  const id = e.target.dataset.renew;
  if (!id) return;
  if (RT.renew.has(id)) RT.renew.delete(id); else RT.renew.add(id);
  makePlan();
});
function renderSize() {
  const t = RT.plan.total, tight = t.disk_mb * 1.05 > RT.plan.free_mb;
  $("#rt-size").innerHTML = t.textures
    ? `${t.textures} Texturen, rund ${dataSize(t)}. Frei: ${gb(RT.plan.free_mb)}.<br>Arbeitsordner: ${esc(RT.plan.folder)}`
      + (tight ? `<div class="rt-warn">Der Platz reicht nicht. Eine niedrigere Qualitätsstufe hilft, oder ein anderer Arbeitsordner in den Einstellungen.</div>` : "")
    : "Entlang der Route gibt es nichts zu erzeugen.";
  $("#rt-3d").disabled = !t.textures;
}
// Namen und Höhen als Text über dem Bild, das Bild selbst wird gestreckt. Zu enge Namen entfallen, ihr Punkt bleibt mit Quickinfo
function drawMarks(end, top) {
  const box = $("#rt-marks"), feet = (v) => `${Math.round(v).toLocaleString("de")} ft`;
  let free = -1;
  box.innerHTML = RT.plan.marks.map(([nm, ft, name], i, all) => {
    const x = nm / end * 100, last = i === all.length - 1, room = 100 / Math.max(1, box.clientWidth) * (7 * name.length + 8);
    const from = i ? (last ? x - room : x - room / 2) : 0;
    const show = name && (last || (from >= free && (from + room < 100 - room || !i)));
    if (show) free = from + room;
    return `<span class="rt-mark" style="left:${x.toFixed(2)}%;top:${(100 - ft / top * 93.75).toFixed(1)}%" title="${esc(name || "Wegpunkt")}: ${feet(ft)}, ${nm.toLocaleString("de", { maximumFractionDigits: 1 })} NM"></span>`
      + (show ? `<span class="rt-mark-name${i ? (last ? " last" : "") : " first"}" style="left:${x.toFixed(2)}%">${esc(name)}</span>` : "");
  }).join("");
  $("#rt-scale").textContent = `Höchste Stelle ${feet(Math.max(...RT.plan.profile.map((q) => q[1])))}, Strecke ${end.toLocaleString("de", { maximumFractionDigits: 0 })} NM`;
}
function renderProfile() {
  const p = RT.plan.profile, svg = $("#rt-profile");
  if (p.length < 2) { svg.closest(".card").firstElementChild.textContent = "Detailstufen"; $("#rt-profile-box").classList.add("hidden"); }
  else {
    svg.closest(".card").firstElementChild.textContent = "Höhe und Detailstufe"; $("#rt-profile-box").classList.remove("hidden");
    const end = p[p.length - 1][0] || 1, top = Math.max(...p.map((q) => Math.max(q[1], q[3]))) * 1.15 || 1;
    const X = (v) => (v / end * 1000).toFixed(1), Y = (v) => (96 - v / top * 90).toFixed(1);
    let bars = "";
    for (let i = 0; i + 1 < p.length;) {
      let j = i + 1;
      while (j + 1 < p.length && p[j][2] === p[i][2]) j++;
      const pts = p.slice(i, j + 1).map((q) => `${X(q[0])},${Y(q[1])}`).join(" ");
      bars += `<polygon points="${X(p[i][0])},96 ${pts} ${X(p[j][0])},96" fill="${ZL_COLORS[p[i][2]]}" fill-opacity=".55"/>`;
      i = j;
    }
    svg.setAttribute("viewBox", "0 0 1000 96");
    svg.innerHTML = bars
      + `<polygon points="0,96 ${p.map((q) => `${X(q[0])},${Y(q[3])}`).join(" ")} 1000,96" fill="#3a3f49"/>`
      + `<polyline points="${p.map((q) => `${X(q[0])},${Y(q[1])}`).join(" ")}" fill="none" stroke="#ff4fd8" stroke-width="2" vector-effect="non-scaling-stroke"/>`
      + RT.plan.marks.map((m) => `<line x1="${X(m[0])}" x2="${X(m[0])}" y1="${Y(m[1])}" y2="96" stroke="#e6e8ee" stroke-opacity=".6" stroke-dasharray="3 3" vector-effect="non-scaling-stroke"/>`).join("");
    drawMarks(end, top);
  }
  const n = RT.plan.total.zl;
  $("#rt-legend").innerHTML = Object.keys(ZL_COLORS).reverse().filter((z) => n[z])
    .map((z) => `<span><i style="background:${ZL_COLORS[z]}"></i>ZL${z}: ${n[z]} Texturen</span>`).join("");
}

// Der Browser hält sechs Verbindungen zum Programm. Vorschaubilder warten auf das Internet und bekommen zusammen höchstens
// vier davon, sonst käme zum Beispiel „Beenden“ nicht mehr durch. start liefert ein Promise, danach ist der Platz wieder frei.
const PICTURES = { most: 4, now: 0, queue: [] };
function pictureSlot(start) {
  return new Promise((ok, bad) => { PICTURES.queue.push(() => start().then(ok, bad)); nextPicture(); });
}
function nextPicture() {
  while (PICTURES.now < PICTURES.most && PICTURES.queue.length) {
    PICTURES.now += 1;
    PICTURES.queue.shift()().finally(() => { PICTURES.now -= 1; nextPicture(); });
  }
}
window.AB_pictureSlot = pictureSlot;
const PreviewTiles = L.TileLayer.extend({
  createTile(coords, done) {
    const img = document.createElement("img"), url = this.getTileUrl(coords);
    img.alt = "";
    pictureSlot(() => new Promise((ok) => {
      if (img.gone) { ok(); return; }                          // inzwischen weggeschoben
      const end = (e) => { ok(); done(e.type === "error" ? e : null, img); };
      img.addEventListener("load", end, { once: true });
      img.addEventListener("error", end, { once: true });
      img.src = url;
    }));
    return img;
  },
});

function drawPlan() {
  RT.img = new PreviewTiles(`/api/route/tile?z={z}&x={x}&y={y}&v=${RT.plan.version}&t=${encodeURIComponent(TOKEN)}`, { minZoom: 10, maxZoom: 21, maxNativeZoom: 21,
    attribution: [...new Set(RT.plan.tiles.map((t) => t.credit).filter(Boolean))].map(esc).join(", ") });
  RT.img.on("tileunload", (e) => { e.tile.gone = true; });
  const canvas = L.canvas({ padding: .3 });
  for (const t of RT.plan.tiles) {
    const done = t.state === "vorhanden";
    L.rectangle(t.bounds, { color: done ? "#9fb3cf" : "#ffffff", weight: 1, dashArray: "6 5", fill: done, fillOpacity: .12, interactive: false }).addTo(RT.grid);
    if (t.state !== "neu") continue;
    for (const [zl, s, w, n, e] of t.cells) {
      L.rectangle([[s, w], [n, e]], { renderer: canvas, color: ZL_COLORS[zl], weight: 1, opacity: .9, fillOpacity: .1, interactive: false }).addTo(RT.grid);
    }
  }
  showLayers();
}
function showLayers() {
  if (!RT.plan) return;
  const on = (l, want) => { if (want && !map.hasLayer(l)) map.addLayer(l); if (!want && map.hasLayer(l)) map.removeLayer(l); };
  const here = NAV.area === (tilePlan() ? "orthos" : "route");
  on(RT.img, here && $("#rt-show-img").checked); on(RT.grid, here && $("#rt-show-grid").checked);
  RT.group.bringToFront();
}
for (const id of ["#rt-show-img", "#rt-show-grid"]) $(id).addEventListener("change", showLayers);
$("#rt-3d").addEventListener("click", () => window.AB_route3d?.open(RT.plan));

// ------------------------------------------------------------------ Erzeugen
function showJob(j) {
  const run = !j.finished;
  RT.running = run;
  $("#rt-progress").classList.toggle("hidden", !run);
  $("#rt-actions").classList.toggle("hidden", run);
  if (run) { RT.msg = ""; $("#rt-note").textContent = ""; }
  drawOrthoBar();
  if (run) {
    $("#rt-progress .ab-bar div").style.width = `${j.total ? j.done / j.total * 100 : 0}%`;
    $("#rt-step").textContent = `${j.step}: ${j.done} von ${j.total} Texturen` + (j.left_s != null ? `, noch ${minutes(j.left_s)}` : "");
  }
}
async function followJob() {
  clearTimeout(RT.timer);
  const gen = RT.gen;                          // „Bearbeitung beenden“ während der Abfrage: Die Antwort gilt nicht mehr
  let j;
  try { j = await api("/api/route/status", {}); } catch (_) { if (gen === RT.gen) RT.timer = setTimeout(followJob, 3000); return; }
  if (gen !== RT.gen) return;
  showJob(j);
  await pollLog();
  if (gen !== RT.gen) return;
  if (!j.finished) { RT.timer = setTimeout(followJob, 1200); return; }
  const r = j.result;
  // Für das Statusbanner: welche Änderung zu welcher Auswahl gehört
  if (r) (RT.jobTiles ? OT : RT).made = { id: r.change, key: RT.madeKey };
  RT.built = r?.change || "";
  $("#rt-import").classList.toggle("hidden", !r || RT.jobTiles);
  drawBar(j.error === "abgebrochen" ? "Abgebrochen. Fertige Texturen bleiben erhalten, beim nächsten Start geht es dort weiter."
    : j.error ? `Fehler: ${j.error}`
    : r ? [`Erzeugt als „${r.title}“. In X-Plane ist noch nichts geändert.`, ...r.warnings].join(" ") : undefined);
  await refreshChanges(); loadTiles();
  if (gen !== RT.gen) return;
  if (r && RT.jobTiles && RT.jobMarks?.length) await rgBuildMarks(RT.jobMarks, r.change);
  if (r && RT.autoImport) await importBuilt();
  RT.autoImport = false;
  if (r && RT.wantLandmarks && RT.jobTiles) tileLandmarks(r.change, RT.jobTiles);
  else if (r && RT.wantLandmarks && RT.route) routeLandmarks(r.change);
}
async function importBuilt() {
  const c = CH.list.find((x) => x.id === RT.built);
  if (!c) return;
  const fms = c.groups.find((g) => g.key === "flightplan" && g.state === "erzeugt");
  if (await importChange(c.id, c.groups.filter((g) => g.state === "erzeugt").map((g) => g.key), c.title)) {
    $("#rt-import").classList.add("hidden");
    RT.built = ""; rgImported();
    drawBar(`„${c.title}“ ist importiert und erscheint beim nächsten Start von X-Plane.${fms ? ` Im FMS heißt der Flugplan ${fms.count.replace(/\.fms$/, "")}.` : ""}`);
  }
}
$("#rt-import").addEventListener("click", importBuilt);
// Ungeprüft: erst prüfen und die Datenmenge bestätigen lassen
async function build(autoImport, tiles = false) {
  if (!tiles && !routePlan()) {
    await makePlan();
    const t = routePlan()?.total;
    if (!t?.textures || $("#rt-build").disabled) return;
    if (await ask(autoImport ? "Erzeugen und importieren?" : "Orthos erzeugen?", `<p>${t.textures.toLocaleString("de")} Texturen, rund ${dataSize(t)}.</p>`,
      [["", "Erst ansehen"], ["go", autoImport ? "Erzeugen + importieren" : "Erzeugen", "accent"]]) !== "go") return;
  }
  try {
    const ids = tiles ? RT.plan.tiles.map((t) => t.id) : null, marks = tiles ? [...RG.marks] : [];      // die Auswahl darf sich während der Arbeit ändern
    const job = await api("/api/route/build", { version: RT.plan.version, overlays: $("#rt-overlays").checked, route: tiles ? null : withPlan(), title: RT.plan.single_tiles ? `Kachel ${RT.plan.tiles.map((t) => t.id).join(", ")}` : `Route ${RT.route?.name || ""}` });
    RT.madeKey = tiles ? otKey() : rtKey(); RT.jobTiles = ids; RT.jobMarks = marks; RT.built = ""; RT.wantLandmarks = !marks.length && $(tiles ? "#ot-with-lm" : "#rt-landmarks").checked; RT.autoImport = autoImport;
    $("#rt-import").classList.add("hidden");
    showJob(job); followJob();
  }
  catch (err) { alert(err.message); }
}
$("#rt-build").addEventListener("click", () => build(false));
$("#rt-both").addEventListener("click", () => build(true));
$("#rt-cancel").addEventListener("click", () => { $("#rt-step").textContent = "Wird abgebrochen …"; api("/api/route/cancel", {}); });

// Die Route ist beim Bearbeiten eines Flughafens ausgeblendet; verlässt man den Schritt, endet das Zeichnen
window.addEventListener("ab-nav", () => {
  if (RT.drawing && !at("route-plan")) stopDraw();
  if (inArea("route") || (inArea("orthos") && tilePlan())) RT.group.addTo(map); else RT.group.remove();
  $(NAV.area === "orthos" ? "#or-note" : "#rt-note").after($("#rt-progress"));
  showLayers(); drawBar();
});
setRules("vfr");

// ------------------------------------------------------------------ Zwischenstand des Reiters „Route“
RT.gen = 0;
const rtKey = () => (RT.route ? JSON.stringify([RT.route.points.map((p) => [p.lat, p.lon, p.name]), RT.rules, RT.zl,
  $("#rt-width").value, $("#rt-alt").value, $("#rt-overlays").checked, sourceOf(RT.src)]) : "");
registerArea("route", {
  ready: () => !!RT.route,
  key: rtKey,
  phase: () => (!RT.route ? "leer" : RT.made?.key === rtKey() ? changePhase(RT.made.id) : "offen"),
  dump: () => ({ route: RT.route, rules: RT.rules, zl: RT.zl, width: $("#rt-width").value, alt: $("#rt-alt").value,
    overlays: $("#rt-overlays").checked, source: sourceOf(RT.src), from: $("#rt-from").value, to: $("#rt-to").value,
    change: RT.made?.key === rtKey() ? RT.made.id : "", step: NAV.step.route }),
  load(d) {
    RT.gen++; clearTimeout(RT.timer);
    if (RT.drawing) stopDraw();
    Object.assign(RT, { route: null, undo: [], made: null, running: false, msg: "" });
    RT.renew.clear();
    if (!RT.jobTiles?.length) RT.built = "";
    $("#rt-progress").classList.add("hidden"); $("#rt-actions").classList.remove("hidden"); $("#rt-sb-box").classList.add("hidden");
    if (!d || !tilePlan()) clearPlan();                  // ein Plan unter „Orthos“ bleibt beim Öffnen stehen
    for (const id of ["#rt-width", "#rt-alt"]) $(id).value = d?.[id.slice(4)] ?? $(id).defaultValue;
    $("#rt-overlays").checked = d ? d.overlays : $("#rt-overlays").defaultChecked;
    $("#rt-from").value = d?.from || ""; $("#rt-to").value = d?.to || "";
    setRules(d?.rules || "vfr");
    RT.route = d?.route || null;
    RT.src.pick = d?.source ?? null;
    RT.zl = d?.zl ?? 18;
    resetSteps("route"); NAV.step.route = d?.step || "route-plan";
    drawQuality(); showRoute(); navDraw();
    if (d?.change) RT.made = { id: d.change, key: rtKey() };
    if (RT.route) map.fitBounds(isSingle() ? L.latLng(RT.route.points[0]).toBounds(16000) : RT.group.getBounds(), { padding: [50, 50] });
  },
});
