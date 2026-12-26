/* Schont die Grafikkarte: Eine 3D-Ansicht zeichnet voll, solange sich etwas bewegt, sonst viermal je Sekunde.
   Ohne Grafikkarte dauert ein Bild lange: Dann belegt das Zeichnen in Ruhe höchstens ein Fünftel der Zeit. */
const BUSY = 1000, REST = 250, LONGEST = 3000;       // ms: so lange nach einer Eingabe voll zeichnen, Abstand der Bilder in Ruhe
let until = 0;
for (const type of ["pointerdown", "pointermove", "pointerup", "wheel", "keydown", "input", "change"]) {
  addEventListener(type, () => { until = performance.now() + BUSY; }, { capture: true, passive: true });
}

// Eine verdeckte Ansicht zeichnet nicht und gibt ihren Bildspeicher frei, in großen Fenstern sind das mehrere Hundert MB
function parked(view) {
  const r = view.renderer, c = r.domElement, one = Math.ceil(r.getPixelRatio()), covered = getComputedStyle(c).visibility === "hidden";
  const small = c.width <= one && c.height <= one;
  if (covered && !small) {                              // auch wenn das Fenster zwischendurch seine Größe ändert
    view.parked = [c.width / r.getPixelRatio(), c.height / r.getPixelRatio()];
    r.setSize(1, 1, false);
  } else if (!covered && small && view.parked) r.setSize(...view.parked, false);
  return covered;
}

/* view: { renderer, scene, camera }. moved: Kamera oder Modell bewegen sich gerade von selbst. */
export function showFrame(view, moved = false) {
  if (parked(view)) return;
  const c = view.renderer.domElement, size = `${c.width}x${c.height}`, now = performance.now();
  const last = view.drawn;
  if (last && !last.cost) last.cost = now - last.from;       // Gezeichnet wird nebenher: Erst der nächste Aufruf zeigt, wie lange es gedauert hat
  if (!moved && now > until && last && size === last.size && now - last.from - last.cost < Math.min(LONGEST, Math.max(REST, last.cost * 4))) return;
  view.renderer.render(view.scene, view.camera);
  view.drawn = { size, from: now, cost: 0 };
}
