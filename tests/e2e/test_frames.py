"""Die 3D-Ansichten zeichnen nur voll, solange sich etwas bewegt."""

COUNT = """() => new Promise((done) => {
  const p = WebGL2RenderingContext.prototype, clear = p.clear, at = [];
  p.clear = function (...a) { at.push(1); return clear.apply(this, a); };
  let frames = 0, seen = 0;
  const end = performance.now() + 2000;
  (function tick() {
    if (at.length > seen) { frames++; seen = at.length; }
    if (performance.now() < end || !frames) return requestAnimationFrame(tick);
    p.clear = clear; done(frames);
  })();
})"""


def test_view_rests_but_keeps_drawing(ui):
    ui.unsaved_builder()
    ui.page.evaluate("() => new Promise((ok) => setTimeout(ok, 1500))")       # die Eingaben davor klingen eine Sekunde nach
    frames = ui.page.evaluate(COUNT)
    assert 1 <= frames <= 9, "In Ruhe höchstens vier Bilder je Sekunde, aber nie gar keins"


FRAMES = """async ([cost, idle]) => {
  const { showFrame } = await import("/static/frames.js");
  const real = performance.now.bind(performance);
  let t = 1e7, n = 0;
  performance.now = () => t;
  try {
    const view = { renderer: { domElement: Object.assign(document.body.appendChild(document.createElement("i")), { width: 9, height: 9 }), getPixelRatio: () => 1, render: () => { n++; } } };
    for (const end = t + idle; t < end;) { const before = n; showFrame(view); t += n > before ? cost : 16; }
  } finally { performance.now = real; }
  return n;
}"""


def test_slow_pictures_leave_time_for_the_program(ui):
    """Ohne Grafikkarte dauert ein Bild lange. In Ruhe gezeichnet nahm es dem Programm fast die ganze Rechenzeit weg."""
    assert 35 <= ui.page.evaluate(FRAMES, [16, 10_000]) <= 41, "mit Grafikkarte weiter etwa viermal je Sekunde"
    drawn = ui.page.evaluate(FRAMES, [500, 30_000])
    assert 10 <= drawn <= 13, f"{drawn} Bilder zu 0,5 s in 30 s: höchstens ein Fünftel der Zeit"
    assert ui.page.evaluate(FRAMES, [5000, 80_000]) == 10, "spätestens nach 3 Sekunden Pause kommt das nächste Bild"
