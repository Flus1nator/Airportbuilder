/* Textur-Editor: arbeitet auf einer Kopie der Textur im Speicher; gespeichert wird immer in die eigene Bibliothek. */
"use strict";

// ------------------------------------------------------------------ Bildfunktionen (ohne Oberfläche)
// Fehlende Werte glatt aus den bekannten ergänzen (Bildpyramide). ch: Float32Array je Kanal, w: Gewicht 0/1
function fillSmooth(ch, weight, w, h) {
  if (w <= 1 && h <= 1) return ch;
  const W = Math.max(1, w >> 1), H = Math.max(1, h >> 1), up = ch.map(() => new Float32Array(W * H)), uw = new Float32Array(W * H);
  let holes = false;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = y * w + x, k = weight[i];
    if (!k) { holes = true; continue; }
    const j = Math.min(H - 1, y >> 1) * W + Math.min(W - 1, x >> 1);
    uw[j] += k;
    for (let c = 0; c < ch.length; c++) up[c][j] += ch[c][i] * k;
  }
  if (!holes) return ch;
  for (let j = 0; j < uw.length; j++) if (uw[j]) { for (let c = 0; c < ch.length; c++) up[c][j] /= uw[j]; uw[j] = 1; }
  fillSmooth(up, uw, W, H);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = y * w + x;
    if (weight[i]) continue;
    const fx = Math.min(W - 1, Math.max(0, (x - 0.5) / 2)), fy = Math.min(H - 1, Math.max(0, (y - 0.5) / 2));
    const x0 = Math.floor(fx), y0 = Math.floor(fy), x1 = Math.min(W - 1, x0 + 1), y1 = Math.min(H - 1, y0 + 1), a = fx - x0, b = fy - y0;
    for (let c = 0; c < ch.length; c++) {
      ch[c][i] = (up[c][y0 * W + x0] * (1 - a) + up[c][y0 * W + x1] * a) * (1 - b) + (up[c][y1 * W + x0] * (1 - a) + up[c][y1 * W + x1] * a) * b;
    }
  }
  return ch;
}

/* Markierte Fläche durch eine passende Nachbarstelle ersetzen und die Übergänge angleichen.
   img: ImageData-Ausschnitt, mask: Uint8Array (1 = ersetzen), variant: 0 = beste Stelle, 1 = zweitbeste …
   Liefert {data, moved}; moved = false: keine passende Stelle, nur glatt gefüllt. */
function removeRegion(img, mask, variant = 0) {
  const { width: w, height: h, data: src } = img, out = new Uint8ClampedArray(src);
  let x0 = w, y0 = h, x1 = -1, y1 = -1;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (mask[y * w + x]) {
    if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
  }
  if (x1 < 0) return { data: out, moved: false };
  // Rand um die Markierung: daran wird gemessen, welche Stelle passt
  const ring = [], inner = [], band = Math.max(2, Math.round(Math.min(x1 - x0, y1 - y0) / 12));
  for (let y = Math.max(0, y0 - band); y <= Math.min(h - 1, y1 + band); y++) for (let x = Math.max(0, x0 - band); x <= Math.min(w - 1, x1 + band); x++) {
    if (mask[y * w + x]) { inner.push([x, y]); continue; }
    let near = false;
    for (const [dx, dy] of [[band, 0], [-band, 0], [0, band], [0, -band], [band, band], [-band, -band], [band, -band], [-band, band], [1, 0], [-1, 0], [0, 1], [0, -1]]) {
      const X = x + dx, Y = y + dy;
      if (X >= 0 && Y >= 0 && X < w && Y < h && mask[Y * w + X]) { near = true; break; }
    }
    if (near) ring.push([x, y]);
  }
  const thin = (list, n) => { const s = Math.max(1, list.length / n), r = []; for (let i = 0; i < list.length; i += s) r.push(list[Math.floor(i)]); return r; };
  const probe = thin(ring, 260), body = thin(inner, 160);
  const free = (dx, dy) => {
    if (x0 + dx < 0 || y0 + dy < 0 || x1 + dx >= w || y1 + dy >= h) return false;
    for (const [x, y] of body) if (mask[(y + dy) * w + x + dx]) return false;
    return true;
  };
  // Auch das Innere der Fundstelle zählt: lieber ruhige Wand als ein zusätzliches Fenster
  const mean = [0, 1, 2].map((c) => probe.reduce((s, [x, y]) => s + src[(y * w + x) * 4 + c], 0) / Math.max(1, probe.length));
  const cost = (dx, dy) => {
    let s = 0, n = 0;
    for (const [x, y] of probe) {
      const X = x + dx, Y = y + dy;
      if (X < 0 || Y < 0 || X >= w || Y >= h || mask[Y * w + X]) continue;
      const a = (y * w + x) * 4, b = (Y * w + X) * 4;
      const r = src[a] - src[b], g = src[a + 1] - src[b + 1], u = src[a + 2] - src[b + 2];
      s += r * r + g * g + u * u; n++;
    }
    if (n < probe.length * 0.6) return Infinity;
    let q = 0;
    for (const [x, y] of body) {
      const b = ((y + dy) * w + x + dx) * 4;
      for (let c = 0; c < 3; c++) q += (src[b + c] - mean[c]) ** 2;
    }
    return s / n + 0.4 * q / body.length;
  };
  const step = Math.max(1, Math.round(Math.max(x1 - x0, y1 - y0) / 24)), found = [];
  const add = (dx, dy) => {
    if (!free(dx, dy)) return;
    const c = cost(dx, dy);
    if (c < Infinity) found.push([c + Math.hypot(dx, dy) * 0.02, dx, dy]);     // bei Gleichstand die nähere Stelle
  };
  for (let dy = -y0; dy < h - y1; dy += step) for (let dx = -x0; dx < w - x1; dx += step) add(dx, dy);
  for (let dx = -x0; dx < w - x1; dx++) add(dx, 0);                             // gleiche Höhe: Fensterreihen, Fugen
  for (let dy = -y0; dy < h - y1; dy++) add(0, dy);
  found.sort((a, b) => a[0] - b[0]);
  const picks = [], apart = Math.max(3, Math.min(x1 - x0, y1 - y0) / 4);
  for (const f of found) {
    if (picks.length > 7) break;
    if (picks.every((p) => Math.hypot(p[1] - f[1], p[2] - f[2]) > apart)) picks.push(f);
  }
  let best = picks.length ? picks[variant % picks.length] : null;
  if (best && step > 1) {
    let [c, bx, by] = best;
    for (let dy = best[2] - step; dy <= best[2] + step; dy++) for (let dx = best[1] - step; dx <= best[1] + step; dx++) {
      if (!free(dx, dy)) continue;
      const k = cost(dx, dy);
      if (k < c) { c = k; bx = dx; by = dy; }
    }
    best = [c, bx, by];
  }
  // Farbunterschied am Rand glatt über die Fläche verteilen; ohne Fundstelle die Randfarben selbst
  const X0 = Math.max(0, x0 - band), Y0 = Math.max(0, y0 - band), W = Math.min(w - 1, x1 + band) - X0 + 1, H = Math.min(h - 1, y1 + band) - Y0 + 1;
  const diff = [0, 1, 2].map(() => new Float32Array(W * H)), weight = new Float32Array(W * H);
  for (const [x, y] of ring) {
    let X = 0, Y = 0;
    if (best) { X = x + best[1]; Y = y + best[2]; if (X < 0 || Y < 0 || X >= w || Y >= h || mask[Y * w + X]) continue; }
    const i = (y - Y0) * W + x - X0, a = (y * w + x) * 4, b = (Y * w + X) * 4;
    weight[i] = 1;
    for (let c = 0; c < 3; c++) diff[c][i] = src[a + c] - (best ? src[b + c] : 0);
  }
  fillSmooth(diff, weight, W, H);
  for (const [x, y] of inner) {
    const i = (y - Y0) * W + x - X0, a = (y * w + x) * 4, b = best ? ((y + best[2]) * w + x + best[1]) * 4 : 0;
    for (let c = 0; c < 3; c++) out[a + c] = Math.round((best ? src[b + c] : 0) + diff[c][i]);
  }
  return { data: out, moved: !!best };
}

// ------------------------------------------------------------------ Zustand
const TE = { target: null, info: null, tex: null, tool: "rect", sel: null, view: { x: 0, y: 0, s: 1 }, drag: null, variant: 0, no: 0 };
const teCanvas = $("#te-canvas canvas"), teCtx = teCanvas.getContext("2d");

function teStatus(t) { $("#te-status").textContent = t || ""; }

// Einzelnes Bild bearbeiten (Gebäude aus Fotos): done bekommt die fertige Zeichenfläche
window.AB_retouch = async (image, done) => {
  if (!texFree()) return;
  TE.no++;
  Object.assign(TE, { target: null, custom: done, tex: null, sel: null,
    info: { name: image.name, textures: [{ key: "", name: image.name, label: "", ...image, uv: [], canvas: null, undo: [], redo: [], box: null }] } });
  $("#te-title").textContent = image.name;
  $("#te-texture").innerHTML = `<option value="0">${esc(image.name)}</option>`;
  for (const id of ["te-all-row", "te-overwrite", "te-name-row"]) $("#" + id).classList.add("hidden");
  $("#te-save").textContent = "Übernehmen";
  const top = document.querySelector(".topbar"), foot = document.querySelector(".logbar");
  $("#texedit").style.top = top.offsetHeight + "px"; $("#texedit").style.bottom = foot.offsetHeight + "px";
  $("#texedit").classList.remove("hidden"); texOverlay();
  await showTexture(0);
};

window.AB_texture = async (target, hit) => {
  if (!texFree()) return;
  TE.custom = null; $("#te-name-row").classList.remove("hidden");
  const no = ++TE.no;
  let d;
  busy(true, "Texturen werden geladen …");
  try { d = await api("/api/texture_open", { project: S.project, target }); }
  catch (e) { alert(e.message); return; }
  finally { busy(false); }
  if (no !== TE.no) return;
  Object.assign(TE, { target, info: d, tex: null, sel: null });
  for (const t of d.textures) Object.assign(t, { canvas: null, undo: [], redo: [], box: null });
  $("#te-title").textContent = `Textur: ${d.name}`;
  $("#te-texture").innerHTML = d.textures.map((t, i) => `<option value="${i}">${esc(t.label ? t.label + ": " : "")}${esc(t.name)} (${t.w} × ${t.h})</option>`).join("");
  $("#te-name").value = d.own ? d.name : `${d.name} (angepasst)`;
  $("#te-all-row").classList.toggle("hidden", !target.building);
  $("#te-all").checked = false;
  $("#te-overwrite").classList.toggle("hidden", !d.own);
  $("#te-save").textContent = d.own ? "Als neues Modell speichern" : "In Bibliothek speichern und verwenden";
  if (target.library) $("#te-save").textContent = "Als neues Modell speichern";
  const top = document.querySelector(".topbar"), foot = document.querySelector(".logbar");
  $("#texedit").style.top = top.offsetHeight + "px"; $("#texedit").style.bottom = foot.offsetHeight + "px";
  $("#texedit").classList.remove("hidden"); texOverlay();
  teStatus("");
  const i = hit ? d.textures.findIndex((t) => t.key === hit.tex) : -1;
  await showTexture(Math.max(0, i));
  if (i >= 0 && TE.tex) {              // gleich zur angeklickten Stelle
    const t = TE.tex, fract = (v) => v - Math.floor(v), s = Math.max(TE.view.s, Math.min(2, TE.view.s * 3));
    const px = fract(hit.u) * t.w, py = (1 - fract(hit.v)) * t.h;
    TE.view = { s, x: teCanvas.clientWidth / 2 - px * s, y: teCanvas.clientHeight / 2 - py * s };
    TE.mark = [px, py]; teDraw();
  }
};

async function showTexture(i) {
  const t = TE.info.textures[i];
  $("#te-texture").value = String(i);
  TE.sel = null; TE.mark = null; TE.source = null; TE.tex = null;
  if (!t.canvas) {
    teStatus("Textur wird geladen …");
    const img = new Image();
    img.src = t.url || `/api/tex_full?k=${encodeURIComponent(t.key)}&t=${TOKEN}`;
    try { await img.decode(); } catch (_) { teStatus("Diese Textur lässt sich nicht lesen."); teDraw(); return; }
    const c = document.createElement("canvas");
    c.width = t.w; c.height = t.h;
    c.getContext("2d", { willReadFrequently: true }).drawImage(img, 0, 0);
    t.canvas = c; teStatus("");
  }
  TE.tex = t;
  $("#te-flatten-row").classList.toggle("hidden", !TE.info.textures.some((x) => x.has_normal));
  $("#te-unlit-row").classList.toggle("hidden", !TE.info.textures.some((x) => x.has_lit));
  const w = teCanvas.clientWidth, h = teCanvas.clientHeight, s = Math.min(w / t.w, h / t.h) * 0.94;
  TE.view = { s, x: (w - t.w * s) / 2, y: (h - t.h * s) / 2 };
  teDraw();
}
$("#te-texture").addEventListener("change", (e) => showTexture(Number(e.target.value)));

// ------------------------------------------------------------------ Zeichnen
function teDraw() {
  const r = window.devicePixelRatio || 1, w = teCanvas.clientWidth, h = teCanvas.clientHeight, t = TE.tex, v = TE.view;
  if (teCanvas.width !== Math.round(w * r) || teCanvas.height !== Math.round(h * r)) { teCanvas.width = Math.round(w * r); teCanvas.height = Math.round(h * r); }
  teCtx.setTransform(r, 0, 0, r, 0, 0);
  teCtx.clearRect(0, 0, w, h);
  if (t) {
    teCtx.imageSmoothingEnabled = v.s < 2;
    teCtx.imageSmoothingQuality = "high";
    teCtx.drawImage(t.canvas, v.x, v.y, t.w * v.s, t.h * v.s);
    if ($("#te-uv").checked) drawUv(t, v);
    teDrawSelection(v);
  }
  const has = !!(t && TE.sel), changed = !!TE.info?.textures.some((x) => x.box);
  for (const id of ["te-remove", "te-fill", "te-image"]) $("#" + id).disabled = !has;
  $("#te-variant").disabled = !(has && TE.lastRemove);
  $("#te-undo").disabled = !t?.undo.length; $("#te-redo").disabled = !t?.redo.length;
  $("#te-save").disabled = $("#te-overwrite").disabled = !changed;
}
function drawUv(t, v) {
  const uv = t.uv, X = (u) => v.x + u * t.w * v.s, Y = (q) => v.y + (1 - q) * t.h * v.s;
  teCtx.beginPath();
  for (let i = 0; i + 5 < uv.length; i += 6) {
    const du = Math.floor(Math.min(uv[i], uv[i + 2], uv[i + 4]) + 1e-4), dv = Math.floor(Math.min(uv[i + 1], uv[i + 3], uv[i + 5]) + 1e-4);
    teCtx.moveTo(X(uv[i] - du), Y(uv[i + 1] - dv)); teCtx.lineTo(X(uv[i + 2] - du), Y(uv[i + 3] - dv));
    teCtx.lineTo(X(uv[i + 4] - du), Y(uv[i + 5] - dv)); teCtx.closePath();
  }
  teCtx.fillStyle = "rgba(79,157,255,.10)"; teCtx.fill();
  teCtx.strokeStyle = "rgba(79,157,255,.8)"; teCtx.lineWidth = 0.7; teCtx.stroke();
}
function teDrawSelection(v) {
  const path = TE.sel || TE.drag?.pts;
  if (path && path.length > 1) {
    teCtx.beginPath();
    path.forEach(([x, y], i) => teCtx[i ? "lineTo" : "moveTo"](v.x + x * v.s, v.y + y * v.s));
    teCtx.closePath();
    teCtx.lineWidth = 1.5; teCtx.strokeStyle = "#000"; teCtx.setLineDash([]); teCtx.stroke();
    teCtx.strokeStyle = "#fff"; teCtx.setLineDash([5, 5]); teCtx.stroke(); teCtx.setLineDash([]);
  }
  const cross = (p, col) => {
    const x = v.x + p[0] * v.s, y = v.y + p[1] * v.s;
    teCtx.strokeStyle = col; teCtx.lineWidth = 2; teCtx.beginPath(); teCtx.arc(x, y, 9, 0, 7);
    teCtx.moveTo(x - 14, y); teCtx.lineTo(x + 14, y); teCtx.moveTo(x, y - 14); teCtx.lineTo(x, y + 14); teCtx.stroke();
  };
  if (TE.mark) cross(TE.mark, "#ff5ad1");
  if (TE.tool === "stamp") {
    if (TE.source) cross(TE.source, "#3fbf7f");
    if (TE.mouse) { teCtx.strokeStyle = "#fff"; teCtx.lineWidth = 1.5; teCtx.beginPath(); teCtx.arc(TE.mouse[0], TE.mouse[1], $("#te-size").value / 2 * v.s, 0, 7); teCtx.stroke(); }
  }
}
window.addEventListener("resize", () => { if (!$("#texedit").classList.contains("hidden")) teDraw(); });

// ------------------------------------------------------------------ Änderungen mit Rückgängig
function commitChange(t, x, y, before) {
  const after = t.canvas.getContext("2d").getImageData(x, y, before.width, before.height);
  t.undo.push({ x, y, before, after });
  if (t.undo.length > 40) t.undo.shift();
  t.redo = []; teTouch(t, x, y, before);
}
function teTouch(t, x, y, img) {
  const b = t.box || [x, y, x, y];
  t.box = [Math.min(b[0], x), Math.min(b[1], y), Math.max(b[2], x + img.width), Math.max(b[3], y + img.height)];
}
function stepHistory(from, to, key) {
  const t = TE.tex, c = t && t[from].pop();
  if (!c) return;
  t.canvas.getContext("2d").putImageData(c[key], c.x, c.y);
  t[to].push(c); TE.lastRemove = null;
  if (from === "undo" && !t.undo.length) t.box = null;
  if (from === "redo") teTouch(t, c.x, c.y, c.after);
  teDraw();
}
$("#te-undo").addEventListener("click", () => stepHistory("undo", "redo", "before"));
$("#te-redo").addEventListener("click", () => stepHistory("redo", "undo", "after"));

// Ausschnitt um die Auswahl samt Maske; pad = Rand in Vielfachen der Auswahlgröße
function region(pad) {
  const t = TE.tex, xs = TE.sel.map((p) => p[0]), ys = TE.sel.map((p) => p[1]);
  const bx0 = Math.max(0, Math.floor(Math.min(...xs))), by0 = Math.max(0, Math.floor(Math.min(...ys)));
  const bx1 = Math.min(t.w, Math.ceil(Math.max(...xs))), by1 = Math.min(t.h, Math.ceil(Math.max(...ys)));
  if (bx1 - bx0 < 2 || by1 - by0 < 2) return null;
  const m = pad ? Math.max(24, Math.round(Math.max(bx1 - bx0, by1 - by0) * pad)) : 0;
  const x = Math.max(0, bx0 - m), y = Math.max(0, by0 - m), w = Math.min(t.w, bx1 + m) - x, h = Math.min(t.h, by1 + m) - y;
  const c = document.createElement("canvas"); c.width = w; c.height = h;
  const g = c.getContext("2d", { willReadFrequently: true });
  g.beginPath(); TE.sel.forEach(([px, py], i) => g[i ? "lineTo" : "moveTo"](px - x, py - y)); g.closePath(); g.fill();
  const a = g.getImageData(0, 0, w, h).data, mask = new Uint8Array(w * h);
  for (let i = 0; i < mask.length; i++) mask[i] = a[i * 4 + 3] > 127 ? 1 : 0;
  return { x, y, w, h, mask, box: [bx0, by0, bx1 - bx0, by1 - by0] };
}
function doRemove(variant) {
  const t = TE.tex, g = t.canvas.getContext("2d"), r = region(3);
  if (!r) return;
  busy(true, "Umgebung wird ergänzt …");
  setTimeout(() => {
    try {
      const before = g.getImageData(r.x, r.y, r.w, r.h), res = removeRegion(before, r.mask, variant);
      g.putImageData(new ImageData(res.data, r.w, r.h), r.x, r.y);
      commitChange(t, r.x, r.y, before);
      TE.lastRemove = true; TE.variant = variant;
      teStatus(res.moved ? "Passt es nicht, „Andere Variante“ probieren oder mit dem Stempel nachbessern."
        : "Keine passende Stelle in der Nähe gefunden, die Fläche wurde glatt gefüllt.");
    } finally { busy(false); teDraw(); }
  }, 20);
}
$("#te-remove").addEventListener("click", () => doRemove(0));
$("#te-variant").addEventListener("click", () => {
  stepHistory("undo", "redo", "before"); TE.tex.redo = [];
  doRemove(TE.variant + 1);
});
function paintSelection(draw) {
  const t = TE.tex, g = t.canvas.getContext("2d"), r = region(0);
  if (!r) return;
  const before = g.getImageData(r.x, r.y, r.w, r.h);
  g.save(); g.beginPath(); TE.sel.forEach(([x, y], i) => g[i ? "lineTo" : "moveTo"](x, y)); g.closePath(); g.clip();
  draw(g, r.box); g.restore();
  commitChange(t, r.x, r.y, before); TE.lastRemove = null; teDraw();
}
$("#te-fill").addEventListener("click", () => paintSelection((g, [x, y, w, h]) => { g.fillStyle = $("#te-color").value; g.fillRect(x, y, w, h); }));
$("#te-image").addEventListener("click", () => $("#te-file").click());
$("#te-file").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  e.target.value = "";
  if (!f || !TE.sel) return;
  try {
    const img = await createImageBitmap(f);
    paintSelection((g, [x, y, w, h]) => {          // Fläche füllen, Seitenverhältnis bleibt, Überstand wird abgeschnitten
      const k = Math.max(w / img.width, h / img.height);
      g.imageSmoothingQuality = "high";
      g.drawImage(img, x + (w - img.width * k) / 2, y + (h - img.height * k) / 2, img.width * k, img.height * k);
    });
  } catch (_) { alert("Dieses Bild lässt sich nicht lesen."); }
});

// ------------------------------------------------------------------ Maus und Tastatur
const texPos = (e) => {
  const r = teCanvas.getBoundingClientRect(), v = TE.view;
  return [(e.clientX - r.left - v.x) / v.s, (e.clientY - r.top - v.y) / v.s];
};
function stamp(p) {
  const d = TE.drag, t = TE.tex, size = Number($("#te-size").value), r = size / 2, n = Math.ceil(size) + 2;
  const c = document.createElement("canvas"); c.width = c.height = n;
  const g = c.getContext("2d"), soft = g.createRadialGradient(n / 2, n / 2, r * 0.6, n / 2, n / 2, r);
  g.drawImage(d.copy, -(p[0] + d.off[0] - n / 2), -(p[1] + d.off[1] - n / 2));
  soft.addColorStop(0, "#000"); soft.addColorStop(1, "transparent");
  g.globalCompositeOperation = "destination-in"; g.fillStyle = soft; g.fillRect(0, 0, n, n);
  t.canvas.getContext("2d").drawImage(c, p[0] - n / 2, p[1] - n / 2);
  const b = d.box || [p[0], p[1], p[0], p[1]];
  d.box = [Math.min(b[0], p[0] - n), Math.min(b[1], p[1] - n), Math.max(b[2], p[0] + n), Math.max(b[3], p[1] + n)];
}
teCanvas.addEventListener("contextmenu", (e) => e.preventDefault());
teCanvas.addEventListener("pointerdown", (e) => {
  if (!TE.tex) return;
  teCanvas.setPointerCapture(e.pointerId);
  const p = texPos(e);
  TE.mark = null;
  if (e.button !== 0) { TE.drag = { pan: [e.clientX - TE.view.x, e.clientY - TE.view.y] }; return; }
  if (TE.tool === "stamp") {
    if (e.altKey) { TE.source = p; TE.offset = null; teDraw(); return; }
    if (!TE.source) { teStatus("Zuerst mit Alt+Klick eine Quelle wählen."); return; }
    TE.offset = TE.offset || [TE.source[0] - p[0], TE.source[1] - p[1]];
    const copy = document.createElement("canvas"); copy.width = TE.tex.w; copy.height = TE.tex.h;
    copy.getContext("2d").drawImage(TE.tex.canvas, 0, 0);
    TE.drag = { stamp: true, copy, off: TE.offset, last: p };
    stamp(p); teDraw(); return;
  }
  TE.sel = null; TE.lastRemove = null;
  TE.drag = { start: p, pts: [p] }; teDraw();
});
teCanvas.addEventListener("pointermove", (e) => {
  if (!TE.tex) return;
  const r = teCanvas.getBoundingClientRect(), d = TE.drag, p = texPos(e);
  TE.mouse = [e.clientX - r.left, e.clientY - r.top];
  if (!d) { if (TE.tool === "stamp") teDraw(); return; }
  if (d.pan) { TE.view.x = e.clientX - d.pan[0]; TE.view.y = e.clientY - d.pan[1]; }
  else if (d.stamp) {
    const gap = Math.max(1, $("#te-size").value / 6), n = Math.ceil(Math.hypot(p[0] - d.last[0], p[1] - d.last[1]) / gap);
    for (let i = 1; i <= n; i++) stamp([d.last[0] + (p[0] - d.last[0]) * i / n, d.last[1] + (p[1] - d.last[1]) * i / n]);
    d.last = p;
  } else if (TE.tool === "lasso") d.pts.push(p);
  else d.pts = [d.start, [p[0], d.start[1]], p, [d.start[0], p[1]]];
  teDraw();
});
teCanvas.addEventListener("pointerup", () => {
  const d = TE.drag, t = TE.tex;
  TE.drag = null;
  if (!d || !t) return;
  if (d.stamp) {
    const x = Math.max(0, Math.floor(d.box[0])), y = Math.max(0, Math.floor(d.box[1]));
    const w = Math.min(t.w, Math.ceil(d.box[2])) - x, h = Math.min(t.h, Math.ceil(d.box[3])) - y;
    if (w > 0 && h > 0) commitChange(t, x, y, d.copy.getContext("2d").getImageData(x, y, w, h));
  } else if (d.pts && d.pts.length > 2) {
    const clamp = ([x, y]) => [Math.min(t.w, Math.max(0, x)), Math.min(t.h, Math.max(0, y))];
    TE.sel = d.pts.map(clamp);
    if (!region(0)) TE.sel = null;
    else {                                             // Füllfarbe: Farbe neben der Auswahl
      const [x, y] = TE.sel[0], q = t.canvas.getContext("2d").getImageData(Math.min(t.w - 1, Math.max(0, Math.floor(x) - 2)), Math.min(t.h - 1, Math.floor(y)), 1, 1).data;
      $("#te-color").value = "#" + [q[0], q[1], q[2]].map((c) => c.toString(16).padStart(2, "0")).join("");
    }
  }
  teDraw();
});
teCanvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  const r = teCanvas.getBoundingClientRect(), v = TE.view, k = Math.exp(-e.deltaY * 0.0015);
  const s = Math.min(24, Math.max(0.03, v.s * k)), mx = e.clientX - r.left, my = e.clientY - r.top;
  TE.view = { s, x: mx - (mx - v.x) * s / v.s, y: my - (my - v.y) * s / v.s };
  teDraw();
}, { passive: false });
$$("[data-tool]").forEach((b) => b.addEventListener("click", () => {
  TE.tool = b.dataset.tool; TE.drag = null;
  $$("[data-tool]").forEach((x) => x.classList.toggle("active", x === b));
  $("#te-select-box").classList.toggle("hidden", TE.tool === "stamp");
  $("#te-stamp-box").classList.toggle("hidden", TE.tool !== "stamp");
  teDraw();
}));
$("#te-uv").addEventListener("change", teDraw);
document.addEventListener("keydown", (e) => {
  if ($("#texedit").classList.contains("hidden") || /^(INPUT|SELECT)$/.test(e.target.tagName) && e.target.type === "text") return;
  const key = e.key.toLowerCase();
  if ((e.ctrlKey || e.metaKey) && key === "z") { e.preventDefault(); $("#te-undo").click(); }
  else if ((e.ctrlKey || e.metaKey) && key === "y") { e.preventDefault(); $("#te-redo").click(); }
  else if (key === "delete" && TE.sel) doRemove(0);
  else if (key === "escape") { TE.sel = null; teDraw(); }
});

// ------------------------------------------------------------------ Schließen und Speichern
const texDirty = () => !!TE.info?.textures.some((t) => t.box);
const texFree = () => overlayReplace($("#texedit"), texDirty(), "Im Textur-Editor liegen noch nicht gespeicherte Änderungen. Verwerfen?");
// Gehört zu dem Reiter, aus dem sie geöffnet wurde
const texOverlay = () => registerOverlay(NAV.area, { root: $("#texedit"), resume: teDraw, drop: closeTexture });
function closeTexture() {
  dropOverlay($("#texedit"));
  $("#texedit").classList.add("hidden");
  TE.tex = TE.info = null; TE.no++;
}
$("#te-close").addEventListener("click", () => {
  if (TE.info?.textures.some((t) => t.box) && !confirm("Änderungen an der Textur verwerfen?")) return;
  closeTexture();
});

function useModel(b, from) {
  Object.assign(b, { facade: from.facade, obj: from.obj, parts: from.parts, offset: from.offset });
  if (from.obj) b.heading = from.heading;
}
async function saveTexture(overwrite) {
  if (TE.custom) {
    busy(true, "Ausschnitt wird übernommen …");
    try { await TE.custom(TE.info.textures[0].canvas); closeTexture(); } catch (e) { alert(e.message); } finally { busy(false); }
    return;
  }
  const target = TE.target, edits = [];
  for (const t of TE.info.textures.filter((x) => x.box)) {
    const [x, y, x1, y1] = t.box, c = document.createElement("canvas");
    c.width = x1 - x; c.height = y1 - y;
    c.getContext("2d").drawImage(t.canvas, -x, -y);
    edits.push({ key: t.key, patches: [{ x, y, png: c.toDataURL("image/png").split(",")[1] }] });
  }
  const all = $("#te-all").checked;
  busy(true, "Textur wird als eigene Kopie gespeichert …");
  let d;
  try {
    d = await api("/api/texture_save", { project: S.project, target, edits, name: $("#te-name").value, overwrite,
      flatten: $("#te-flatten").checked, unlit: $("#te-unlit").checked });
  } catch (e) { alert(e.message); return; }
  finally { busy(false); }
  let n = 0;
  if (target.building) {
    const b = findB(target.building);
    useModel(b, d.building); n = 1;
    if (all) for (const o of S.project.buildings) {
      const it = S.xp?.[o.id];
      if (o === b || !it || (it.object || it.facade) !== d.source_model) continue;
      const own = { ...d.building, heading: it.heading };        // jedes Gebäude behält seine Ausrichtung
      useModel(o, own); n++;
    }
  } else if (d.building) {
    if (target.import) {
      // wie „Durch Airportbuilder-Gebäude ersetzen“: der Import bleibt erhalten und lässt sich zurückholen
      const id = `import:${target.import}:${target.index}`, old = findB(id);
      if (old) { buildingGroup.removeLayer(S.bLayers.get(id)); S.bLayers.delete(id); S.project.buildings = S.project.buildings.filter((x) => x !== old); }
      Object.assign(d.building, { id, source: "import" });
      impEdit(impEntry(target.import), `o:${target.index}`, true).state = "replaced";
      for (const x of d.exclude || []) { const o = findB(x); if (o) o.excluded = true; }
      drawImports(); renderImports();
    }
    addNewBuilding(d.building); n = 1;
  }
  closeTexture();
  if (n) setDirty();
  logLine(`„${d.item.name}“ in der eigenen Bibliothek gespeichert${n ? ` und bei ${n} Gebäude${n > 1 ? "n" : ""} verwendet` : ""}. Die Originaldatei ist unverändert.`);
  await loadLibrary();
  window.AB3D?.refresh(S.project);
  if (S.selected && findB(S.selected)) refreshFacadeChoices(findB(S.selected));
}
$("#te-save").addEventListener("click", () => saveTexture(false));
$("#te-overwrite").addEventListener("click", () => saveTexture(true));
