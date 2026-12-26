/* Schont die Grafikkarte: Eine 3D-Ansicht zeichnet voll, solange sich etwas bewegt, sonst viermal je Sekunde.
   Ohne Grafikkarte dauert ein Bild lange: Dann belegt das Zeichnen in Ruhe höchstens ein Fünftel der Zeit. */
const BUSY = 1000, REST = 250, LONGEST = 3000;       // ms: so lange nach einer Eingabe voll zeichnen, Abstand der Bilder in Ruhe
let until = 0;
for (const type of ["pointerdown", "pointermove", "pointerup", "wheel", "keydown", "input", "change"]) {
  addEventListener(type, () => { until = performance.now() + BUSY; }, { capture: true, passive: true });
}

/* view: { renderer, scene, camera }. moved: Kamera oder Modell bewegen sich gerade von selbst. */
export function showFrame(view, moved = false) {
  const c = view.renderer.domElement, size = `${c.width}x${c.height}`, now = performance.now();
  const last = view.drawn;
  if (last && !last.cost) last.cost = now - last.from;       // Gezeichnet wird nebenher: Erst der nächste Aufruf zeigt, wie lange es gedauert hat
  if (!moved && now > until && last && size === last.size && now - last.from - last.cost < Math.min(LONGEST, Math.max(REST, last.cost * 4))) return;
  view.renderer.render(view.scene, view.camera);
  view.drawn = { size, from: now, cost: 0 };
}
