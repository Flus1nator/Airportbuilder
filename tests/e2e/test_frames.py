"""Die 3D-Ansichten zeichnen nur voll, solange sich etwas bewegt."""

COUNT = """() => new Promise((done) => {
  const p = WebGL2RenderingContext.prototype, clear = p.clear, at = [];
  p.clear = function (...a) { at.push(1); return clear.apply(this, a); };
  let frames = 0, seen = 0;
  const end = performance.now() + 2000;
  (function tick() {
    if (at.length > seen) { frames++; seen = at.length; }
    if (performance.now() < end) return requestAnimationFrame(tick);
    p.clear = clear; done(frames);
  })();
})"""


def test_view_rests_but_keeps_drawing(ui):
    ui.unsaved_builder()
    ui.page.evaluate("() => new Promise((ok) => setTimeout(ok, 1500))")       # die Eingaben davor klingen eine Sekunde nach
    frames = ui.page.evaluate(COUNT)
    assert 1 <= frames <= 9, "In Ruhe höchstens vier Bilder je Sekunde, aber nie gar keins"
