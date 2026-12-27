/* Legende auf der Karte: erklärt Linien und Farben des Bereichs, der gerade zu sehen ist. */
"use strict";

// Art: f = gefüllte Fläche, l = Linie, d = gestrichelt
const LEGEND = {
  airport() {
    if (!S.project) return AIRPORT_ROWS;
    const used = new Set(S.project.buildings.map((b) => b.category));
    return [
      ...Object.keys(S.categories).filter((c) => used.has(c)).map((c) => [COLORS[c] || COLORS.generic, "f", S.categories[c]]),
      ["#b0b8c8", "f", "Durchgezogen: wird gebaut"],
      ["#b0b8c8", "fd", "Gestrichelt, blass: wird weggelassen"],
      ["#ffb347", "d", "Orange gestrichelt: so groß wird das Modell in X-Plane"],
      ...(S.project.base_edits && Object.keys(S.project.base_edits).length ? [["#b0b8c8", "fd", "Fein gestrichelt: gehört zur Ausgangsszenerie"]] : []),
      ["#ffffff", "l", "Weißer Rand: ausgewählt"],
      ["#7a8496", "f", "Vorfeld und Rollwege"], ["#f2c744", "l", "Rollleitlinie"], ["#5fa8ff", "l", "Beleuchtete Linie"],
      ...(NAV.step.airport === "surroundings" ? [["#ffb52e", "f", "Anflugschneise"], ["#6ee797", "f", "Eigene Baumfläche"], ["#e8e8e8", "fd", "Fläche ohne Bewuchs"]] : []),
      ["#33d6c4", "d", "Rollweg-Netz für den Flugverkehr"], ["#ff6b6b", "d", "Netz auf der Runway"],
      ["#8b93a3", "d", "Flughafengrenze"],
    ];
  },
  orthos: () => [["#4fd08a", "f", "Aktiv in X-Plane"], ["#ff9f43", "f", "Inaktiv oder im Backup"],
    ["#b0b8c8", "l", "Durchgezogen: mit Airportbuilder erzeugt"], ["#b0b8c8", "d", "Gestrichelt: war schon vorhanden"],
    ["#ffffff", "f", "Ausgewählte Kachel"], ["#ffb454", "f", "Landmarke fehlt oder ist nur einfach"], ["#ffb454", "l", "Großer Rahmen: Bereich für „Region untersuchen“"]],
  landmarks: () => [["#ffb454", "l", "Rahmen: dieser Bereich wird untersucht"],
    ...LM.cats.map((c) => [c.color, "f", c.title]), ["#ffffff", "l", "Weißer Rand: ausgewählt"], ["#4fd08a", "l", "Grüner Rand: erzeugt"]],
  route: () => [["#ff4fd8", "l", "Geplante Route"], ["#4fd08a", "f", "Orthos vorhanden"], ["#ff9f43", "f", "Orthos inaktiv oder im Backup"],
    ...(RT.plan ? [["#5b9dff", "f", "Wird neu erzeugt"]] : [])],
};
const AIRPORT_ROWS = [["#4fd08a", "f", "Flughafen mit eigener Szenerie"], ["#8b93a3", "f", "Flughafen der X-Plane-Standardszenerie"]];
LEGEND.tools = LEGEND.changes = LEGEND.settings = () => (S.project ? LEGEND.airport() : AIRPORT_ROWS);

function drawLegend() {
  const rows = LEGEND[NAV.area]();
  document.getElementById("map-legend-rows").innerHTML = rows.map(([c, k, t]) =>
    `<div><i class="${[...k].map((x) => `lg-${x}`).join(" ")}" style="--c:${c}"></i>${esc(t)}</div>`).join("");
}
L.DomEvent.disableClickPropagation(document.getElementById("map-legend"));
L.DomEvent.disableScrollPropagation(document.getElementById("map-legend"));
document.getElementById("map-legend").open = localStorage.getItem("ab-legend") !== "zu";
// Beim Klick ist noch der alte Zustand da. „toggle“ käme erst später und ginge beim schnellen Beenden verloren.
document.querySelector("#map-legend summary").addEventListener("click", () => localStorage.setItem("ab-legend", document.getElementById("map-legend").open ? "zu" : "auf"));
window.addEventListener("ab-nav", drawLegend);
window.addEventListener("ab-legend", drawLegend);
