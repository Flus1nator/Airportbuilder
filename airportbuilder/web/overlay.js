/* Ansichten über der Karte (3D, Baukasten, Texturen, Fotos) gehören zu einem Reiter. Beim Wechsel werden sie
   geparkt und kommen beim Zurückkehren wieder. Geparkte 3D-Ansichten geben ihren Grafikspeicher frei. */
"use strict";

const OVERLAYS = new Map();             // root -> { area, suspend, resume, drop, parked }

/* Aufrufen, sobald die Ansicht sichtbar wird. area: der Reiter, zu dem sie gehört.
   suspend: Zeichnen anhalten und Speicher freigeben. resume: wieder aufnehmen. drop: ganz schließen, ohne zu fragen.
   Ein- und ausblenden von root übernimmt diese Datei. */
function registerOverlay(area, { root, suspend, resume, drop }) {
  OVERLAYS.set(root, { area, suspend, resume, drop, parked: false });
  overlaySync();                        // der Reiter kann inzwischen gewechselt sein
}
// Die Ansicht schließt von selbst: Sie darf später nicht wieder auftauchen
function dropOverlay(root) { OVERLAYS.delete(root); }
const overlayArea = (root) => OVERLAYS.get(root)?.area;
const overlayParked = (root) => !!OVERLAYS.get(root)?.parked;
/* Bevor eine geparkte Ansicht neu belegt wird: Ungespeichertes darin nicht still überschreiben.
   false: Der Nutzer will es behalten und wird dorthin zurückgebracht. */
function overlayReplace(root, unsaved, question) {
  if (!overlayParked(root) || !unsaved || confirm(question)) return true;
  goArea(overlayArea(root));
  return false;
}
// Alle Ansichten eines Reiters (ohne Angabe: alle) schließen
function closeOverlays(area) {
  window.AB_task?.drop(area);           // Aufträge „Mit Claude“ gehören ebenso zum Reiter
  for (const [root, o] of [...OVERLAYS].reverse()) {
    if (area && o.area !== area) continue;
    OVERLAYS.delete(root);
    o.drop?.();
    root.classList.add("hidden");
  }
}
function overlaySync() {
  for (const [root, o] of OVERLAYS) {
    const here = o.area === NAV.area;
    if (!here && !o.parked) {
      if (root.classList.contains("hidden")) continue;
      o.parked = true;
      root.classList.add("hidden");
      o.suspend?.();
    } else if (here && o.parked) {
      o.parked = false;
      root.classList.remove("hidden");
      o.resume?.();
    }
  }
}
window.addEventListener("ab-nav", overlaySync);

/* Grafikspeicher eines three.js-Renderers freigeben und zurückholen. Der Renderer bleibt dabei derselbe,
   three.js lädt Netze und Texturen nach der Rückkehr von selbst neu. */
const GPU = new WeakMap();              // canvas -> { on, lost, then }
function gpuState(renderer) {
  const c = renderer.domElement;
  let g = GPU.get(c);
  if (g) return g;
  GPU.set(c, g = { on: true, lost: false, then: null });
  c.addEventListener("webglcontextlost", () => {
    g.lost = true;
    // Zurückholen erst nach diesem Ereignis: Vorher hat three.js es noch nicht freigegeben
    setTimeout(() => { if (g.on && g.lost) renderer.forceContextRestore(); });
  });
  c.addEventListener("webglcontextrestored", () => {
    g.lost = false;
    if (g.on) g.then?.(); else renderer.forceContextLoss();       // inzwischen schon wieder geparkt
  });
  return g;
}
function gpuPark(renderer) {
  if (!renderer) return;
  const g = gpuState(renderer);
  g.on = false;
  if (!g.lost && !renderer.getContext().isContextLost()) renderer.forceContextLoss();
}
// then: läuft, sobald wieder gezeichnet werden kann (meist sofort)
function gpuWake(renderer, then) {
  if (!renderer) return then?.();
  const g = gpuState(renderer);
  g.on = true; g.then = then;
  if (g.lost) renderer.forceContextRestore();
  else if (!renderer.getContext().isContextLost()) then?.();      // sonst steht die Verlustmeldung noch aus
}
window.gpuPark = gpuPark;
window.gpuWake = gpuWake;
