/* Gitter aller 1°-Kacheln im Bereich „Orthos“: jede Kachel lässt sich auf der Karte wählen. */
"use strict";

const GRID_ZOOM = 5, MAX_TILES = 6;
const grid = L.layerGroup().addTo(map);
const gridHint = L.DomUtil.create("div", "map-hint hidden", $("#map").parentElement);
gridHint.id = "ot-map-hint";

const tileId = (lat, lon) => (lat < 0 ? "-" : "+") + String(Math.abs(lat)).padStart(2, "0") + (lon < 0 ? "-" : "+") + String(Math.abs(lon)).padStart(3, "0");
// Leaflet zählt über den 180. Längengrad hinaus weiter
const tileAt = (p) => tileId(Math.max(-90, Math.min(89, Math.floor(p.lat))), Math.floor((((p.lng + 180) % 360) + 360) % 360 - 180));

// Die einzige Stelle, die auf Klick oder Eingabe die Auswahl OT.sel ändert
function toggleTile(id) {
  OT.hint = "";
  if (OT.sel.has(id)) OT.sel.delete(id);
  else if (OT.sel.size >= MAX_TILES) { OT.hint = "Höchstens sechs Kacheln auf einmal."; return drawTiles(); }
  else {
    OT.sel.add(id);
    if (OT.look.get(id)?.checked === false) OT.look.delete(id);          // beim letzten Mal nicht prüfbar: noch einmal fragen
    const t = otMain(id);
    if (t) $("#ot-area").value = t.own ? "fine" : "all";
  }
  if (!OT.sel.size) tileSummary();
  if (tilePlan()) clearPlan(); else drawTiles();
}

function drawGrid() {
  grid.clearLayers();
  const show = inArea("orthos") && $("#ot-show").checked, near = map.getZoom() >= GRID_ZOOM;
  const text = !show ? "" : near ? OT.hint : "Näher heranzoomen, um Kacheln zu wählen";
  gridHint.textContent = text;
  gridHint.classList.toggle("hidden", !text);
  if (!show || !near) return;
  const view = map.getBounds();
  const s = Math.max(-85, Math.floor(view.getSouth())), n = Math.min(85, Math.ceil(view.getNorth()));
  const w = Math.floor(view.getWest()), e = Math.ceil(view.getEast());
  const line = (points) => L.polyline(points, { className: "ot-grid", interactive: false }).addTo(grid);
  for (let lat = s; lat <= n; lat++) line([[lat, w], [lat, e]]);
  for (let lon = w; lon <= e; lon++) line([[s, lon], [n, lon]]);
  const wide = map.latLngToContainerPoint([s, w + 1]).x - map.latLngToContainerPoint([s, w]).x;
  for (let lat = s; lat < n; lat++) {
    for (let lon = w; lon < e; lon++) {
      const id = tileAt(L.latLng(lat + .5, lon + .5)), on = OT.sel.has(id);
      if (on) L.rectangle([[lat, lon], [lat + 1, lon + 1]], { className: otMain(id) ? "ot-sel ot-sel-pack" : "ot-sel", interactive: false }).addTo(grid);
      if (wide >= 70) {
        L.marker([lat, lon], { interactive: false, keyboard: false, icon: L.divIcon({ className: on ? "ot-id on" : "ot-id", html: id, iconSize: [62, 14], iconAnchor: [-5, 18] }) }).addTo(grid);
      }
    }
  }
}

// Der Klick wird auf der Karte ausgewertet, nicht am Rechteck: So kann ihn keine andere Ebene abfangen
map.on("click", (e) => {
  if (inArea("orthos") && $("#ot-show").checked && map.getZoom() >= GRID_ZOOM) toggleTile(tileAt(e.latlng));
});
map.on("moveend", drawGrid);

$("#ot-tile-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const id = $("#ot-tile").value.trim(), m = /^([+-]\d{2})([+-]\d{3})$/.exec(id);
  if (!m || +m[1] < -90 || +m[1] > 89 || +m[2] < -180 || +m[2] > 179) {
    OT.hint = "Kachelnamen wie +39+002 eingeben.";
    return drawTiles();
  }
  $("#ot-tile").value = "";
  if (!OT.sel.has(id)) toggleTile(id);
});
$("#ot-clear").addEventListener("click", () => {
  OT.sel.clear(); OT.hint = "";
  tileSummary();
  if (tilePlan()) clearPlan(); else drawTiles();
});
