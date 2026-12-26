/* Flughäfen auf der Karte: Markierungen, Steckbrief als Popup, Luftfahrtkarten. */
"use strict";

const AP = { data: null, group: L.layerGroup(), loading: false, popupFor: null };
const AP_COLORS = { heavy: "#8b5cf6", airline: "#3b82f6", jet: "#0ea5a4", ga: "#4d9b3f", light: "#c99a1a", water: "#38b6e6", heli: "#e0762b" };
const AP_MIL = "#b0453c";
// Ab welcher Zoomstufe eine Klasse erscheint: erst die großen, beim Hineinzoomen alle
const AP_ZOOM = { heavy: 0, airline: 5, jet: 7, ga: 8, light: 9, water: 10, heli: 11 };
const AP_MAX = 400;

const airportPane = map.createPane("airports");
airportPane.style.zIndex = 620;                       // über Gebäuden, unter Hinweisen und Popups
AP.group.addTo(map);
layerControl.addOverlay(AP.group, "Flughäfen");

async function loadAirports() {
  if (AP.loading) return;
  AP.loading = true;
  try { AP.data = await api("/api/airports", {}); drawAirports(); }
  catch (e) { logLine("Flughäfen auf der Karte: " + e.message); }
  finally { AP.loading = false; }
}

function drawAirports() {
  AP.group.clearLayers();
  if (!AP.data || !map.hasLayer(AP.group)) return;
  const z = map.getZoom(), box = map.getBounds().pad(0.1), keys = AP.data.keys;
  const hits = AP.data.airports.filter((a) => z >= AP_ZOOM[keys[a[5]]] && box.contains([a[3], a[4]])
    && !(S.project && !airportAway() && a[0] === S.project.icao && z >= 13));      // der geöffnete Airport ist ohnehin sichtbar
  hits.sort((a, b) => a[5] - b[5]);
  for (const a of hits.slice(0, AP_MAX)) {
    const key = keys[a[5]], big = a[5] <= 1, size = (big ? 20 : 15) + (z >= 9 ? 3 : 0);
    const icon = L.divIcon({ className: "", iconSize: [size, size],
      html: `<div class="ap ${key === "heli" ? "heli" : ""} ${a[8] ? "custom" : ""}" style="--c:${a[6] === 1 ? AP_MIL : AP_COLORS[key]};--h:${Number(a[7]) || 0}deg"></div>` });
    L.marker([a[3], a[4]], { icon, pane: "airports", keyboard: false, zIndexOffset: (10 - a[5]) * 100 })
      .bindTooltip(`${esc(a[1])} · ${esc(a[2])}`, { direction: "top", offset: [0, -size / 2] })
      .on("click", (ev) => {
        L.DomEvent.stopPropagation(ev);
        if (RT.drawing) penAirport(a[0], a[3], a[4]); else showAirport(a);      // beim Zeichnen wird der Flugplatz zum Wegpunkt
      })
      .addTo(AP.group);
  }
}
map.on("moveend", drawAirports);
window.addEventListener("ab-nav", drawAirports);
map.on("overlayadd", (e) => { if (e.layer === AP.group) drawAirports(); });

const legend = L.control({ position: "bottomright" });
legend.onAdd = () => {
  const el = L.DomUtil.create("details", "ap-legend");
  el.innerHTML = "<summary>Flughäfen</summary>" + [[AP_COLORS.heavy, "Airlines, auch Großraumjets"], [AP_COLORS.airline, "Airlines mit Jets"],
    [AP_COLORS.jet, "Business-Jets"], [AP_COLORS.ga, "Sport- und Reiseflugzeuge"], [AP_COLORS.light, "Ultraleicht, Segelflug"],
    [AP_COLORS.heli, "Hubschrauber"], [AP_COLORS.water, "Wasserflugzeuge"], [AP_MIL, "Militär"]]
    .map(([c, t]) => `<div><i style="background:${c}"></i>${t}</div>`).join("")
    + `<div><i style="background:none;box-shadow:0 0 0 2px var(--ok) inset"></i>Custom Scenery installiert</div>`;
  L.DomEvent.disableClickPropagation(el);
  return el;
};
legend.addTo(map);

async function showAirport(a) {
  const el = document.createElement("div");
  el.className = "ap-pop";
  el.innerHTML = `<h3><b>${esc(a[1])}</b> ${esc(a[2])}</h3><div class="muted">Steckbrief wird geladen …</div>`;
  const popup = L.popup({ maxWidth: 320, minWidth: 280, maxHeight: Math.max(220, map.getSize().y - 60), autoPanPadding: [20, 20] })
    .setLatLng([a[3], a[4]]).setContent(el).openOn(map);
  AP.popupFor = popup;
  let p;
  try { p = await api("/api/airport_info", { icao: a[0] }); }
  catch (e) { el.lastChild.textContent = e.message; popup.update(); return; }
  const rwy = p.rwy.slice(0, 5).map((r) => `${esc(r.name)}: ${Math.round(r.length)} × ${Math.round(r.width)} m, ${esc(r.surface_name)}`);
  if (p.rwy.length > 5) rwy.push(`und ${p.rwy.length - 5} weitere`);
  const place = [p.city, p.country].filter(Boolean).map(esc).join(", ");
  const packs = p.packs.map((x) => esc(x.name) + (x.own ? " (Airportbuilder)" : "") + (x.enabled ? "" : " (abgeschaltet)"));
  const row = (k, v) => (v ? `<dt>${k}</dt><dd>${v}</dd>` : "");
  const isOpen = S.project && S.project.icao === p.id;
  el.innerHTML = `<h3><b>${esc(p.icao || p.id)}</b>${p.iata ? ` / ${esc(p.iata)}` : ""} ${esc(p.name)}</h3>
    ${place ? `<div class="muted">${place}</div>` : ""}
    <div class="pills"><span class="pill ${p.use === "zivil" ? "civ" : "mil"}">${{ zivil: "Zivil", "militär": "Militär", gemischt: "Zivil und Militär" }[p.use]}</span>
      ${p.packs.length ? `<span class="pill own">Custom Scenery installiert</span>` : `<span class="pill">X-Plane-Standard${p.has3d ? " mit 3D-Gebäuden" : ", ohne 3D-Gebäude"}</span>`}</div>
    <dl>${row("Geeignet für", `<span title="Aus Runwaylänge, Belag und Parkpositionen in den X-Plane-Daten abgeleitet, keine amtliche Zulassung">${esc(p.class_text)}</span>`)}
      ${row(p.rwy.length === 1 ? "Runway" : "Runways", rwy.join("<br>"))}
      ${row("Heliports", p.pads ? String(p.pads) : "")}
      ${row("Parkplätze", p.ramps ? String(p.ramps) : "")}
      ${row("Höhe", `${p.elev_m} m (${Math.round(p.elev)} ft)`)}
      ${row("Tower", p.tower ? esc(p.tower) + " MHz" : "")}
      ${row("Installiert", packs.join("<br>"))}
      <dt>Verfügbar bei</dt><dd data-scn class="muted">wird gesucht …</dd></dl>
    <div class="ap-ends"><button type="button" class="btn" data-end="from">Start</button><button type="button" class="btn" data-end="to">Ziel</button></div>
    <button class="btn primary wide" data-open-ap>${isOpen ? "Bereits geöffnet: zum Airport" : `${esc(p.icao || p.id)} öffnen`}</button>`;
  // Start oder Ziel für den Routenplaner, ohne ICAO-Code mit der Kennung von X-Plane
  el.querySelectorAll("[data-end]").forEach((b) => b.addEventListener("click", () => { map.closePopup(); routeEnd(b.dataset.end, p.icao || p.id); }));
  el.querySelector("[data-open-ap]").addEventListener("click", () => {
    map.closePopup();
    if (isOpen) { goArea("airport"); map.setView(S.layout.center, 15); return; }
    $("#icao").value = p.id;
    openAirport(false);
  });
  popup.update();
  const dd = el.querySelector("[data-scn]");
  try {
    const r = await api("/api/scenery_search", { icao: p.id });
    if (AP.popupFor !== popup) return;
    const list = [...r.results, ...r.hidden].filter((x) => /^https:/.test(x.url || ""));
    dd.classList.toggle("muted", !list.length);
    dd.innerHTML = list.slice(0, 4).map((x) => `<a href="#" data-url="${esc(x.url)}" title="${esc(x.title)}">${esc(x.source)}</a>${
      x.free === undefined ? "" : ` (${x.free ? "kostenlos" : esc(x.price || "Payware")})`}`).join("<br>")
      + (list.length > 4 ? `<br>und ${list.length - 4} weitere` : "") || "nichts gefunden";
    dd.addEventListener("click", (ev) => {
      const l = ev.target.closest("a[data-url]");
      if (l) { ev.preventDefault(); openExternal(l.dataset.url); }
    });
  } catch (_) { dd.textContent = "Suche nicht möglich"; }
  popup.update();
}

// ------------------------------------------------------------------ Luftfahrtkarten
const osmPlain = () => L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",
  { maxZoom: 21, maxNativeZoom: 19, attribution: "© OpenStreetMap-Mitwirkende" });
layerControl.addBaseLayer(L.layerGroup([osmPlain(),
  L.tileLayer("https://nwy-tiles-api.prod.newaydata.com/tiles/{z}/{x}/{y}.png?path=latest/aero/latest",
    { minZoom: 7, maxZoom: 21, maxNativeZoom: 12, attribution: "© open flightmaps" })]), "Luftfahrtkarte (open flightmaps)");
let openAip = null;
function setupCharts() {
  const key = S.settings.openaip_key || "";
  if (openAip && openAip.key === key) return;
  if (openAip) {
    layerControl.removeLayer(openAip.layer);
    if (map.hasLayer(openAip.layer)) { map.removeLayer(openAip.layer); baseOsm.addTo(map); }
    openAip = null;
  }
  if (!key) return;
  const layer = L.layerGroup([osmPlain(), L.tileLayer(
    `https://api.tiles.openaip.net/api/data/openaip/{z}/{x}/{y}.png?apiKey=${encodeURIComponent(key)}`,
    { minZoom: 4, maxZoom: 21, maxNativeZoom: 14, attribution: "© openAIP (CC BY-NC)" })]);
  openAip = { key, layer };
  layerControl.addBaseLayer(layer, "Luftfahrtkarte weltweit (openAIP)");
}
map.on("baselayerchange", (e) => {
  if (/open flightmaps/.test(e.name) && map.getZoom() < 7) hintBriefly("Die Luftfahrtkarte erscheint ab einer näheren Zoomstufe.");
});
let briefTimer = null;
function hintBriefly(text) {
  const h = $("#map-hint");
  h.textContent = text; h.classList.remove("hidden");
  clearTimeout(briefTimer);
  briefTimer = setTimeout(() => { if (h.textContent === text) h.classList.add("hidden"); }, 5000);
}

// ------------------------------------------------------------------ Zwischenstand des Reiters „Flughafen“
registerArea("airport", {
  ready: () => !!S.project,
  key: () => S.project?.icao || "",
  phase: () => (!S.project ? "leer" : airportChange() ? "erzeugt" : S.imported ? "importiert" : "offen"),
  async save() {
    await api("/api/save", { project: S.project });
    setDirty(false); logLine("Projekt gespeichert.");
  },
  dump: () => ({ icao: S.project.icao, step: NAV.step.airport, view: NAV.view, imported: !!S.imported }),
  async load(d) {
    if (!d) {
      await closeAirport({ discard: true });
      resetSteps("airport"); NAV.step.airport = "airport"; NAV.view = "buildings"; navDraw();
      return;
    }
    $("#icao").value = d.icao;
    await openAirport(false);
    if (S.project?.icao !== d.icao) return;              // die Meldung zeigt openAirport
    NAV.view = d.view || "buildings"; NAV.step.airport = d.step ?? "buildings"; S.imported = !!d.imported;
    navDraw();
  },
});
