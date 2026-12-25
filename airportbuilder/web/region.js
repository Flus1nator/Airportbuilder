/* „Region untersuchen“: Orthos, Landmarken und Airports im Kartenrahmen zusammen prüfen, anzeigen und Verbesserungen vorschlagen. */
"use strict";

const RG = { data: null, layer: L.layerGroup() };
const rgTab = () => at("region");
const RG_TILE = { ...OT_STATE, fehlt: ["", "keine Orthos"] };
const RG_COLOR = { aktiv: "#4fd08a", verdeckt: "#4fd08a", fehlt: "#8b93a3" };
const RG_PORT = { custom: ["rt-new", "eigene Szenerie", "#4fd08a"], aus: ["ch-back", "abgeschaltet", "#ff9f43"], "3d": ["rt-old", "Standard mit 3D", "#5b9dff"], leer: ["", "Standard ohne 3D", "#8b93a3"] };
const RG_KIND = { orthos: "Orthos", landmarken: "Landmarken", airport: "Airport", reihenfolge: "Reihenfolge", info: "Hinweis" };

async function rgScan() {
  const f = frameBox();
  if (f.km > LM_MAX_KM) return;             // der Hinweis steht im Rahmen und unten in der Leiste
  const d = await withBusy("Orthos, Landmarken und Airports werden geprüft. Das kann eine Minute dauern …", () => api("/api/region", { bbox: f.bbox }));
  if (!d) return;
  RG.data = d;
  stepInfo("region", [[d.tiles.length, "Kachel", "Kacheln"], [d.landmarks.items.length, "Landmarke", "Landmarken"], [d.tips.length, "Vorschlag", "Vorschläge"]].map(([n, a, b]) => `${n} ${n === 1 ? a : b}`).join(", "), true);
  stepInfo("landmarks", "Vorschläge aus der Untersuchung", false);
  lmTake(d.landmarks, "Region auf der Karte");
  rgDraw(); drawOrthoBar();
}

function rgDraw() {
  const d = RG.data;
  $("#rg-result").classList.toggle("hidden", !d);
  if (!d) return;
  $("#rg-notes").innerHTML = d.notes.map((n) => `<p class="rt-warn">${esc(n)}</p>`).join("");
  $("#rg-tip-count").textContent = d.tips.length || "";
  $("#rg-tips").innerHTML = d.tips.map((t, i) => `<li><div class="row"><b class="grow">${esc(t.title)}</b><span class="pill">${RG_KIND[t.kind]}</span></div>
    <div class="muted small">${esc(t.text)}</div>${t.action ? `<button type="button" class="btn tiny primary" data-tip="${i}">${esc(t.action.label)}</button>` : ""}</li>`).join("")
    || '<li class="muted">Hier ist nichts zu verbessern.</li>';
  const pill = ([cls, label]) => `<span class="pill ${cls}">${label}</span>`;
  $("#rg-tile-count").textContent = `${d.tiles.filter((t) => RG_COLOR[t.state] === RG_COLOR.aktiv).length} von ${d.tiles.length} Kacheln aktiv`;
  $("#rg-tiles").innerHTML = d.tiles.map((t) => `<li><div class="lm-text"><b>${esc(t.tile)}</b>${t.zl ? ` bis ZL${t.zl}` : ""}
    ${t.pack ? `<div class="muted small">${esc(t.pack)}, ${t.own ? "mit Airportbuilder erzeugt" : "bereits vorhanden"}</div>` : ""}</div>${pill(RG_TILE[t.state])}</li>`).join("")
    || '<li class="muted">Hier ist kein Gelände von X-Plane installiert.</li>';
  $("#rg-port-count").textContent = d.airports.length + d.more_airports;
  $("#rg-ports").innerHTML = d.airports.map((a) => `<li><div class="lm-text"><button type="button" class="lm-go" data-port="${esc(a.id)}">${esc(a.icao)} ${esc(a.name)}</button>
    ${a.packs.length ? `<div class="muted small">${esc(a.packs.join(", "))}</div>` : ""}</div>${pill(RG_PORT[a.state])}</li>`).join("")
    + (d.more_airports ? `<li class="muted">${d.more_airports} weitere, kleinere Plätze. Näher heranzoomen zeigt sie.</li>` : "") || '<li class="muted">Keine Airports in diesem Ausschnitt.</li>';
  const m = d.landmarks;
  $("#rg-mark-count").textContent = m.items.length + (m.more || 0);
  $("#rg-marks").innerHTML = m.items.map((x) => `<li><div class="lm-text"><button type="button" class="lm-go" data-mark="${esc(x.id)}">${esc(x.name)}</button>
    <div class="muted small">${x.estimated ? "ca. " : ""}${lmNum(x.height)} m</div></div>${pill(LM_STATE[x.status])}</li>`).join("")
    + (m.more ? `<li class="muted">${m.more} weniger auffällige sind nicht aufgeführt.</li>` : "") || '<li class="muted">Keine Landmarken gefunden.</li>';
  rgMap();
}
function rgMap() {
  RG.layer.clearLayers();
  for (const t of RG.data.tiles) {
    const s = parseInt(t.tile.slice(0, 3), 10), w = parseInt(t.tile.slice(3), 10), col = RG_COLOR[t.state] || "#ff9f43";
    L.rectangle([[s, w], [s + 1, w + 1]], { color: col, weight: 2, dashArray: t.state === "fehlt" ? "4 8" : null, fillColor: col, fillOpacity: t.state === "fehlt" ? .04 : .16 })
      .bindTooltip(`${esc(t.tile)}: ${RG_TILE[t.state][1]}${t.zl ? `, bis ZL${t.zl}` : ""}`, { sticky: true }).addTo(RG.layer).bringToBack();
  }
  for (const x of RG.data.landmarks.items) {
    const col = ["fehlt", "einfach"].includes(x.status) ? "#ffb454" : "#4fd08a";
    L.circleMarker([x.lat, x.lon], { radius: 5, weight: 2, color: col, fillColor: col, fillOpacity: .5 }).bindTooltip(`${esc(x.name)}: ${LM_STATE[x.status][1]}`).addTo(RG.layer);
  }
  for (const a of RG.data.airports) {
    const [, label, col] = RG_PORT[a.state];
    L.marker([a.lat, a.lon], { icon: L.divIcon({ className: "rg-port", iconSize: null, html: `<b style="border-color:${col}">${esc(a.icao)}</b>` }), zIndexOffset: 500 })
      .bindTooltip(`${esc(a.name)}: ${label}`).addTo(RG.layer);
  }
}

$("#tab-region").addEventListener("click", async (e) => {
  const t = e.target;
  if (t.dataset.tip) return rgDo(RG.data.tips[Number(t.dataset.tip)].action);
  const at = t.dataset.port ? RG.data.airports.find((a) => a.id === t.dataset.port) : t.dataset.mark ? RG.data.landmarks.items.find((x) => x.id === t.dataset.mark) : null;
  if (at) map.setView([at.lat, at.lon], t.dataset.port ? 14 : 16);
});
async function rgDo(a) {
  if (a.do === "landmarks") {
    go("landmarks"); lmDraw();
    $("#lm-step2").scrollIntoView({ block: "start", behavior: "smooth" });
  } else if (a.do === "airport") {
    $("#icao").value = a.icao;
    go("airport"); openAirport(false);
  } else if (a.do === "check") {
    goArea("changes"); checkScenery();
  } else if (a.do === "tiles") {
    OT.sel = new Set(a.tiles);
    $("#ot-show").checked = true; $("#ot-area").value = "all";
    if (a.zl) $("#ot-zl").value = String(a.zl);
    go("orthos"); await loadTiles();
    $("#ot-list").scrollIntoView({ block: "center", behavior: "smooth" });
  } else if (a.do === "plan") {
    const d = await withBusy("Kacheln und Bildquellen werden geprüft …", () => api("/api/tiles/plan", { tiles: a.tiles.map((tile) => ({ tile, zl: a.zl, all: a.all })) }));
    if (!d) return;
    OT.sel = new Set(a.tiles); $("#ot-zl").value = String(a.zl); $("#ot-area").value = a.all ? "all" : "fine";
    OT.fresh = new Set(a.tiles);
    go("orthos"); showPlan(d);
    $("#rt-result").scrollIntoView({ block: "start", behavior: "smooth" });
  } else if (a.do === "overlays") {
    const d = await withBusy("Overlays werden erzeugt …", () => api("/api/region/overlays", { tiles: a.tiles }));
    if (d) await offerImport(d.change, "Die Overlays sind erzeugt. In X-Plane ist davon noch nichts.", d.warnings);
  }
}
window.addEventListener("ab-nav", () => { if (rgTab()) RG.layer.addTo(map); else RG.layer.remove(); });
// nach einem Import oder Rückgängigmachen stimmt das Ergebnis nicht mehr
window.addEventListener("ab-changes", () => {
  if (RG.data) $("#rg-notes").innerHTML = '<p class="muted">Seit dieser Prüfung wurde etwas erzeugt, importiert oder zurückgenommen. Eine neue Prüfung zeigt den aktuellen Stand.</p>';
});
