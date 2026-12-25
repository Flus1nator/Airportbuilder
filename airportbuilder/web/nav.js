/* Menü: drei Bereiche mit nummerierten Schritten, dazu Änderungen und Einstellungen. Je Bereich ist ein Schritt offen. */
"use strict";

const NAV = { area: "airport", view: "buildings",
  step: { airport: "airport", orthos: "region", route: "route-plan" } };
const NAV_STEPS = { airport: ["airport", "buildings", "layout", "lighting", "surroundings"], orthos: ["region", "orthos", "landmarks"],
  route: ["route-plan", "route-quality", "route-result"] };
const NAV_VIEWS = ["buildings", "library", "import"];       // Unteransichten des Schritts „Gebäude“
const NAV_AREAS = ["airport", "orthos", "route", "changes", "settings"];

const navStep = (name) => (NAV_VIEWS.includes(name) ? "buildings" : name);
const areaOf = (name) => Object.keys(NAV_STEPS).find((a) => NAV_STEPS[a].includes(navStep(name)));
// Ist dieser Schritt (oder diese Unteransicht) gerade zu sehen?
function at(name) {
  const area = areaOf(name);
  return NAV.area === area && NAV.step[area] === navStep(name) && (!NAV_VIEWS.includes(name) || NAV.view === name);
}
// Zu einem Schritt springen und seinen Bereich zeigen
function go(name) {
  const area = areaOf(name);
  if (!area) throw new Error(`Unbekannter Schritt: ${name}`);
  NAV.area = area; NAV.step[area] = navStep(name);
  if (NAV_VIEWS.includes(name)) NAV.view = name;
  navDraw();
}
function goArea(area) { NAV.area = area; navDraw(); }

function navDraw() {
  document.querySelectorAll("[data-area]").forEach((b) => {
    b.classList.toggle("active", b.dataset.area === NAV.area);
    if (b.dataset.area === NAV.area) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
  for (const a of NAV_AREAS) document.getElementById(`area-${a}`).classList.toggle("active", a === NAV.area);
  for (const [a, steps] of Object.entries(NAV_STEPS)) {
    for (const s of steps) {
      const open = NAV.step[a] === s, el = document.getElementById(`step-${s}`);
      el.classList.toggle("open", open);
      el.querySelector(".step-head").setAttribute("aria-expanded", open);
    }
  }
  document.querySelectorAll("[data-view]").forEach((b) => b.setAttribute("aria-selected", b.dataset.view === NAV.view));
  for (const v of NAV_VIEWS) document.getElementById(`tab-${v}`).classList.toggle("active", v === NAV.view);
  window.dispatchEvent(new Event("ab-nav"));
}
// Kurzstand unter der Überschrift; done zeigt einen Haken statt der Nummer
function stepInfo(name, text, done) {
  const el = document.getElementById(`step-${name}`);
  el.querySelector(".step-sub").textContent = text;
  if (done !== undefined) el.classList.toggle("done", !!done);
}

document.addEventListener("click", (e) => {
  const b = e.target.closest?.("[data-go], [data-area]");
  if (!b) return;
  if (b.dataset.area) return goArea(b.dataset.area);
  // „Gebäude“ öffnet die zuletzt gewählte Unteransicht wieder
  const name = b.classList.contains("step-head") && b.dataset.go === "buildings" ? NAV.view : b.dataset.go;
  go(name);
  if (b.classList.contains("step-head")) b.closest(".step").scrollIntoView({ block: "nearest" });
});
document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".steps").forEach((s) => s.querySelectorAll(".step-no").forEach((n, i) => { n.dataset.no = i + 1; }));
  navDraw();
});
