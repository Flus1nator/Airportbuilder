/* Schont die Grafikkarte: Eine 3D-Ansicht zeichnet voll, solange sich etwas bewegt, sonst viermal je Sekunde. */
const BUSY = 1000, REST = 250;                       // ms: so lange nach einer Eingabe voll zeichnen, Abstand der Bilder in Ruhe
let until = 0;
for (const type of ["pointerdown", "pointermove", "pointerup", "wheel", "keydown", "input", "change"]) {
  addEventListener(type, () => { until = performance.now() + BUSY; }, { capture: true, passive: true });
}

/* view: { renderer, scene, camera }. moved: Kamera oder Modell bewegen sich gerade von selbst. */
export function showFrame(view, moved = false) {
  const c = view.renderer.domElement, size = `${c.width}x${c.height}`, now = performance.now();
  if (!moved && now > until && view.drawn && size === view.drawn.size && now - view.drawn.at < REST) return;
  view.renderer.render(view.scene, view.camera);
  view.drawn = { size, at: performance.now() };      // nach dem Zeichnen: Ein langsames Bild verschiebt das nächste
}
