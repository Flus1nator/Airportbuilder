/* Flugroute: einlesen, vorhandene Orthos prüfen, Detailstufen und Luftbilder zeigen, Orthos erzeugen. */
"use strict";

const RT = { route: null, rules: "vfr", plan: null, renew: new Set(), group: L.featureGroup().addTo(map), grid: L.layerGroup(), img: null, timer: null };
// Detailstufen von grob nach fein
const ZL_COLORS = { 14: "#6a6fc9", 15: "#4a93d4", 16: "#2fb3ad", 17: "#7fcb5b", 18: "#f5d442" };
window.RT = RT;

const rtTab = () => $$(".tabs button").find((b) => b.dataset.tab === "route").click();
const gb = (mb) => (mb >= 1000 ? `${(mb / 1000).toLocaleString("de", { maximumFractionDigits: 1 })} GB` : `${Math.round(mb)} MB`);
const minutes = (s) => (s < 90 ? "etwa 1 Minute" : s < 5400 ? `etwa ${Math.round(s / 60)} Minuten` : `etwa ${(s / 3600).toLocaleString("de", { maximumFractionDigits: 1 })} Stunden`);

// ------------------------------------------------------------------ Route
function setRoute(r) {
  RT.route = r; RT.renew.clear();
  clearPlan();
  const single = r.points.length === 1;
  $("#rt-title").textContent = r.name || "Flugroute";
  $("#rt-options").classList.remove("hidden");
  const nm = r.points.slice(1).reduce((s, p, i) => s + map.distance([r.points[i].lat, r.points[i].lon], [p.lat, p.lon]), 0) / 1852;
  $("#rt-length").textContent = `${Math.round(nm)} NM`;
  $("#rt-length").classList.toggle("hidden", single);
  const ends = [r.points[0], r.points[r.points.length - 1]].map((p) => p.name || "?");
  $("#rt-info").textContent = single ? "Orthos im Umkreis von 5 km in höchster Stufe, nach außen gröber."
    : [`${ends[0]} nach ${ends[1]}, ${r.points.length} Wegpunkte.`, ...(r.notes || [])].join(" ");
  if (r.cruise_ft) $("#rt-alt").value = Math.round(r.cruise_ft);
  setRules(r.vfr === false ? "ifr" : r.vfr || single || !(r.cruise_ft > 9500) ? "vfr" : "ifr");
  for (const el of [$(".rt-rules"), $("#rt-rules-note"), $("#rt-alt").closest(".grid2")]) el.classList.toggle("hidden", single);
  drawRoute();
  map.fitBounds(single ? L.latLng(r.points[0]).toBounds(16000) : RT.group.getBounds(), { padding: [40, 40] });
}
function drawRoute() {
  RT.group.clearLayers();
  if (!RT.route) return;
  const pts = RT.route.points;
  const ll = pts.map((p) => [p.lat, p.lon]);
  if (ll.length > 1) {
    L.polyline(ll, { color: "#10131a", weight: 7, opacity: .7, interactive: false }).addTo(RT.group);
    L.polyline(ll, { color: "#ff4fd8", weight: 3, interactive: false }).addTo(RT.group);
  }
  pts.forEach((p, i) => {
    if (i && i === pts.length - 1 && p.lat === pts[0].lat && p.lon === pts[0].lon) return;
    L.circleMarker([p.lat, p.lon], { radius: p.airport ? 6 : 4, color: "#10131a", weight: 2, fillColor: p.airport ? "#fff" : "#ff4fd8", fillOpacity: 1 })
      .bindTooltip(esc(p.name || `Punkt ${i + 1}`), { permanent: p.airport, direction: "right", offset: [6, 0], className: "rt-wp" }).addTo(RT.group);
  });
}
function setRules(v) {
  RT.rules = v;
  $$("[data-rules]").forEach((b) => { b.classList.toggle("active", b.dataset.rules === v); b.setAttribute("aria-pressed", b.dataset.rules === v); });
  $("#rt-rules-note").textContent = v === "vfr" ? "Die ganze Route bekommt Detailstufe 18."
    : "Detailstufe 18 an Start und Ziel, unterwegs je nach Höhe über Grund weniger, ab FL100 Stufe 14.";
}
$$("[data-rules]").forEach((b) => b.addEventListener("click", () => { setRules(b.dataset.rules); clearPlan(); }));
for (const id of ["#rt-alt", "#rt-width"]) $(id).addEventListener("change", clearPlan);

$("#rt-open").addEventListener("click", () => $("#rt-file").click());
$("#rt-file").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  e.target.value = "";
  if (!f) return;
  try { setRoute(await api("/api/route/import", { name: f.name, text: await f.text() })); }
  catch (err) { alert(err.message); }
});
$("#rt-draw").addEventListener("click", () => {
  hint("Wegpunkte anklicken, auf den letzten Punkt klicken beendet die Route.");
  map.pm.enableDraw("Line", { snappable: false, finishOn: "dblclick" });
  RT.drawing = true;
});
map.on("pm:create", (e) => {
  if (!RT.drawing) return;
  const ll = e.layer.getLatLngs();
  map.removeLayer(e.layer);
  if (ll.length > 1) setRoute({ name: "Eigene Route", points: ll.map((p, i) => ({ lat: p.lat, lon: p.lng, name: `Punkt ${i + 1}`, alt_ft: null, airport: false })), cruise_ft: null, vfr: null, notes: [] });
});
map.on("pm:drawend", () => { if (RT.drawing) { hint(""); setTimeout(() => { RT.drawing = false; }, 0); } });
$("#btn-airport-ortho").addEventListener("click", async () => {
  if (!S.project) return;
  rtTab();
  try { setRoute(await api("/api/route/airport", { icao: S.project.icao })); } catch (err) { alert(err.message); }
});

// ------------------------------------------------------------------ Plan
function clearPlan() {
  RT.plan = null;
  $("#rt-result").classList.add("hidden");
  RT.grid.clearLayers();
  if (RT.img) { map.removeLayer(RT.img); RT.img = null; }
}
async function makePlan() {
  if (!RT.route) return;
  const d = await withBusy("Route wird geprüft, Gelände und Luftbildquellen werden abgefragt …", () => api("/api/route/plan", {
    route: RT.route, renew: [...RT.renew],
    options: { vfr: RT.rules === "vfr", cruise_ft: Number($("#rt-alt").value) || 5000, corridor_m: (Number($("#rt-width").value) || 3) * 1000 } }));
  if (!d) return;
  clearPlan();
  RT.plan = d;
  $("#rt-result").classList.remove("hidden");
  renderProfile(); renderTiles(); renderSize(); drawPlan();
}
$("#rt-plan").addEventListener("click", makePlan);

const STATE = { neu: ["rt-new", "wird erzeugt"], vorhanden: ["rt-old", "schon vorhanden"], meer: ["rt-old", "nur Meer"],
  ohne_quelle: ["rt-bad", "keine freie Bildquelle"], ohne_gelaende: ["rt-bad", "Standardszenerie fehlt"] };
const monthText = (d) => (/^\d{4}-\d{2}/.test(d) ? `${d.slice(5, 7)}/${d.slice(0, 4)}` : d);
function tileText(t) {
  if (t.state === "neu") {
    const zl = Object.entries(t.zl).sort((a, b) => b[0] - a[0]).map(([z, n]) => `${n}× DL${z}`).join(", ");
    return `${esc(t.source)}${t.date ? `, Aufnahme ${esc(monthText(t.date))}` : ""}<br>${t.textures} Texturen: ${zl}`
      + (t.matched.length ? "<br>Farben an die vorhandenen Nachbar-Orthos angeglichen" : "")
      + (t.existing ? `<br>Ersetzt in X-Plane „${esc(t.existing.pack)}“, das Paket selbst bleibt erhalten` : "");
  }
  if (t.state === "vorhanden") {
    const zl = Object.keys(t.existing.zl).map((z) => "DL" + z).join(", ");
    return `${esc(t.existing.pack)}${zl ? ` (${zl})` : ""}` + (t.missing_zl > 0 ? "<br>Gröber, als die Route es verlangt." : "");
  }
  if (t.state === "ohne_quelle") return "Hier ist kein frei nutzbarer Luftbilddienst hinterlegt. X-Plane zeigt sein Standardgelände.";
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
    ? `${t.textures} Texturen, rund ${gb(t.disk_mb)} auf der Festplatte (frei: ${gb(RT.plan.free_mb)}) und ${gb(t.download_mb)} Download.<br>Ordner: ${esc(RT.plan.folder)}`
      + (tight ? `<div class="rt-warn">Der Platz reicht nicht. In den Einstellungen lässt sich ein anderer Ordner wählen.</div>` : "")
    : "Entlang der Route gibt es nichts zu erzeugen.";
  $("#rt-build").disabled = !t.textures || tight;
  $("#rt-3d").disabled = !t.textures;
  $("#rt-note").textContent = "";
}
function renderProfile() {
  const p = RT.plan.profile, svg = $("#rt-profile");
  if (p.length < 2) { svg.closest(".card").firstElementChild.textContent = "Detailstufen"; svg.classList.add("hidden"); }
  else {
    svg.closest(".card").firstElementChild.textContent = "Höhe und Detailstufe"; svg.classList.remove("hidden");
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
      + `<polyline points="${p.map((q) => `${X(q[0])},${Y(q[1])}`).join(" ")}" fill="none" stroke="#ff4fd8" stroke-width="2" vector-effect="non-scaling-stroke"/>`;
  }
  const n = RT.plan.total.zl;
  $("#rt-legend").innerHTML = Object.keys(ZL_COLORS).reverse().filter((z) => n[z])
    .map((z) => `<span><i style="background:${ZL_COLORS[z]}"></i>DL${z}: ${n[z]} Texturen</span>`).join("");
}

function drawPlan() {
  RT.img = L.tileLayer(`/api/route/tile?z={z}&x={x}&y={y}&v=${RT.plan.version}&t=${encodeURIComponent(TOKEN)}`, { minZoom: 10, maxZoom: 21, maxNativeZoom: 21,
    attribution: [...new Set(RT.plan.tiles.map((t) => t.credit).filter(Boolean))].map(esc).join(", ") });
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
  on(RT.img, $("#rt-show-img").checked); on(RT.grid, $("#rt-show-grid").checked);
  RT.group.bringToFront();
}
for (const id of ["#rt-show-img", "#rt-show-grid"]) $(id).addEventListener("change", showLayers);
$("#rt-3d").addEventListener("click", () => window.AB_route3d?.open(RT.plan));

// ------------------------------------------------------------------ Erzeugen
function showJob(j) {
  const run = !j.finished;
  $("#rt-progress").classList.toggle("hidden", !run);
  $("#rt-build").classList.toggle("hidden", run);
  if (run) {
    $("#rt-progress .ab-bar div").style.width = `${j.total ? j.done / j.total * 100 : 0}%`;
    $("#rt-step").textContent = `${j.step}: ${j.done} von ${j.total} Texturen` + (j.left_s != null ? `, noch ${minutes(j.left_s)}` : "");
  }
}
async function followJob() {
  clearTimeout(RT.timer);
  let j;
  try { j = await api("/api/route/status", {}); } catch (_) { RT.timer = setTimeout(followJob, 3000); return; }
  showJob(j);
  await pollLog();
  if (!j.finished) { RT.timer = setTimeout(followJob, 1200); return; }
  const r = j.result;
  $("#rt-note").textContent = j.error === "abgebrochen" ? "Abgebrochen. Fertige Texturen bleiben erhalten, beim nächsten Start geht es dort weiter."
    : j.error ? `Fehler: ${j.error}`
    : r ? ["Fertig. Die Orthos sind in X-Plane eingetragen und erscheinen beim nächsten Start.", ...r.warnings].join(" ") : "";
}
$("#rt-build").addEventListener("click", async () => {
  if (!RT.plan) return;
  $("#rt-note").textContent = "";
  S.logNext = 0;
  try { showJob(await api("/api/route/build", { version: RT.plan.version, overlays: $("#rt-overlays").checked })); followJob(); }
  catch (err) { alert(err.message); }
});
$("#rt-cancel").addEventListener("click", () => { $("#rt-step").textContent = "Wird abgebrochen …"; api("/api/route/cancel", {}); });
