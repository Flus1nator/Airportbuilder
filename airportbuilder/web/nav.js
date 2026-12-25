/* Menü: vier Bereiche mit nummerierten Schritten, dazu Änderungen und Einstellungen.
   Je Bereich ist höchstens ein Schritt offen. Der Titel klappt auf und zu, die Nummer hakt von Hand ab. */
"use strict";

const NAV = { area: "airport", view: "buildings", mark: new Map(), auto: new Map(),
  step: { airport: "airport", orthos: "tiles", landmarks: "lm-area", route: "route-plan" } };
const NAV_STEPS = { airport: ["airport", "buildings", "layout", "lighting", "surroundings", "ap-import"], orthos: ["tiles", "scope", "make"],
  landmarks: ["lm-area", "lm-pick", "lm-check", "lm-view", "lm-import"], route: ["route-plan", "route-quality", "route-result"] };
const NAV_VIEWS = ["buildings", "library", "import"];       // Unteransichten des Schritts „Gebäude“
const NAV_AREAS = ["airport", "orthos", "landmarks", "route", "changes", "settings"];

const navStep = (name) => (NAV_VIEWS.includes(name) ? "buildings" : name);
const areaOf = (name) => Object.keys(NAV_STEPS).find((a) => NAV_STEPS[a].includes(navStep(name)));
const inArea = (area) => NAV.area === area;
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
// Wie go und goArea, schließt aber vorher den Flughafen, wenn der neue Bereich ohne ihn arbeitet. false = abgebrochen
async function navLeave(area) {
  return !["orthos", "landmarks", "route"].includes(area) || closeAirport();
}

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
// Kurzstand unter der Überschrift. done hakt den Schritt ab, ein Klick auf die Nummer geht aber vor.
function stepInfo(name, text, done) {
  document.getElementById(`step-${name}`).querySelector(".step-sub").textContent = text;
  if (done !== undefined) { NAV.auto.set(name, !!done); drawDone(name); }
}
const stepDone = (name) => NAV.mark.get(name) ?? NAV.auto.get(name) ?? false;
function drawDone(name) {
  const el = document.getElementById(`step-${name}`), on = stepDone(name);
  el.classList.toggle("done", on);
  el.querySelector(".step-no").setAttribute("aria-pressed", on);
}
// Alle Schritte eines Bereichs wieder offen, zum Beispiel nach dem Schließen des Flughafens
function resetSteps(area) {
  for (const s of NAV_STEPS[area]) { NAV.mark.delete(s); NAV.auto.delete(s); drawDone(s); }
}

document.addEventListener("click", async (e) => {
  const b = e.target.closest?.("[data-go], [data-area], [data-done]");
  if (!b) return;
  if (b.dataset.done) { NAV.mark.set(b.dataset.done, !stepDone(b.dataset.done)); return drawDone(b.dataset.done); }
  if (b.dataset.area) { if (await navLeave(b.dataset.area)) goArea(b.dataset.area); return; }
  const head = b.classList.contains("step-head"), area = areaOf(b.dataset.go);
  if (head && NAV.step[area] === navStep(b.dataset.go)) { NAV.step[area] = null; return navDraw(); }      // noch ein Klick klappt wieder zu
  // „Gebäude“ öffnet die zuletzt gewählte Unteransicht wieder
  go(head && b.dataset.go === "buildings" ? NAV.view : b.dataset.go);
  b.closest(".step")?.scrollIntoView({ block: "nearest" });
});

// Knöpfe im Schritt, die dasselbe tun wie ein Knopf in der festen Leiste: Text, Sperre und Hinweis kommen von dort
function mirror(copy, src) {
  const sync = () => {
    copy.textContent = src.textContent; copy.disabled = src.disabled; copy.title = src.title;
  };
  new MutationObserver(sync).observe(src, { attributes: true, childList: true, characterData: true, subtree: true });
  copy.addEventListener("click", () => src.click());
  sync();
}
document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".steps").forEach((s) => s.querySelectorAll(".step-no").forEach((n, i) => {
    n.dataset.no = i + 1;
    n.setAttribute("aria-label", `Schritt ${i + 1}, ${n.closest(".step").querySelector(".step-title").textContent}: erledigt`);
  }));
  document.querySelectorAll("[data-proxy]").forEach((c) => mirror(c, document.getElementById(c.dataset.proxy)));
  navDraw();
});
