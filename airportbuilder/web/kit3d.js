/* Baukasten, Griffe in der 3D-Ansicht: Körper auswählen und ziehen, Umriss, Höhe und Drehung ändern.
   Grundriss und Wandschlüssel werden wie in photomodel.py berechnet, damit Farben und Fenster an ihrer Wand bleiben. */
import * as THREE from "./vendor/three/three.module.min.js";

const MERGE_DEG = 32, MERGE_M = 3, GRAB = 14;
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const r3 = (v) => Math.round(v * 1000) / 1000;
const snap = (v, step) => r3(Math.round(v / step) * step);

// ------------------------------------------------------------------ Grundriss (wie photomodel.py)
export const area = (p) => p.reduce((s, a, i) => { const b = p[(i + 1) % p.length]; return s + a[0] * b[1] - b[0] * a[1]; }, 0) / 2;
export function footprint(b) {
  const ln = clamp(Number(b.l ?? 10), 0.05, 500), wd = clamp(Number(b.w ?? 10), 0.05, 500);
  if (b.shape === "round") {
    const r = wd / 2, l = Math.max(ln, r + 0.1), cy = -l / 2 + r;
    const arc = Array.from({ length: 17 }, (_, i) => [r * Math.cos(Math.PI + Math.PI * i / 16), cy + r * Math.sin(Math.PI + Math.PI * i / 16)]);
    return [...arc, [r, l / 2], [-r, l / 2]];
  }
  if (b.shape === "ngon") {
    const n = Math.floor(clamp(Number(b.n ?? 8), 3, 48)), r = clamp(Number(b.d ?? 6), 0.02, 300) / 2 / Math.cos(Math.PI / n), a0 = -Math.PI / 2 - Math.PI / n;
    return Array.from({ length: n }, (_, i) => [r * Math.cos(a0 + 2 * Math.PI * i / n), r * Math.sin(a0 + 2 * Math.PI * i / n)]);
  }
  if (b.shape === "poly") {
    const raw = (b.pts || []).slice(0, 200).map((p) => [Number(p[0]), Number(p[1])]);
    const pts = raw.filter((p, i) => Math.hypot(p[0] - raw.at(i - 1)[0], p[1] - raw.at(i - 1)[1]) > 0.02);
    return area(pts) > 0 ? pts : pts.reverse();
  }
  return [[-ln / 2, -wd / 2], [ln / 2, -wd / 2], [ln / 2, wd / 2], [-ln / 2, wd / 2]];
}
const normal = (a, b) => { const l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1; return [(b[1] - a[1]) / l, -(b[0] - a[0]) / l]; };
export function wallGroups(pts) {
  const n = pts.length;
  const joined = (i) => {
    const a = pts.at(i - 1), b = pts[i], c = pts[(i + 1) % n];
    if (Math.hypot(a[0] - b[0], a[1] - b[1]) > MERGE_M || Math.hypot(b[0] - c[0], b[1] - c[1]) > MERGE_M) return false;
    const p = normal(a, b), q = normal(b, c);
    return p[0] * q[0] + p[1] * q[1] > Math.cos(MERGE_DEG * Math.PI / 180);
  };
  const start = pts.findIndex((_, i) => !joined(i));
  if (start < 0) return [pts.map((_, i) => i)];
  const groups = [];
  for (let k = 0; k < n; k++) { const i = (start + k) % n; if (k && joined(i)) groups.at(-1).push(i); else groups.push([i]); }
  return groups.sort((a, b) => a[0] - b[0]);
}
export function bbox(pts) {
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  return { x0, x1, y0, y1, w: x1 - x0, d: y1 - y0, cx: (x0 + x1) / 2, cy: (y0 + y1) / 2 };
}
// Eigenes Koordinatensystem <-> Vorlage (rot = Grad im Uhrzeigersinn)
export function toWorld(b, p) {
  const a = (b.rot || 0) * Math.PI / 180, c = Math.cos(a), s = Math.sin(a);
  return [p[0] * c + p[1] * s + (b.x || 0), -p[0] * s + p[1] * c + (b.y || 0)];
}
function localDelta(b, dx, dy) {
  const a = (b.rot || 0) * Math.PI / 180, c = Math.cos(a), s = Math.sin(a);
  return [dx * c - dy * s, dx * s + dy * c];
}
// Umriss gültig? Keine zu kurzen Kanten, gegen den Uhrzeigersinn, keine Überschneidungen
export function outlineOk(pts) {
  const n = pts.length, side = (a, b, c) => Math.sign((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]));
  const on = (a, b, c) => side(a, b, c) === 0 && c[0] >= Math.min(a[0], b[0]) && c[0] <= Math.max(a[0], b[0]) && c[1] >= Math.min(a[1], b[1]) && c[1] <= Math.max(a[1], b[1]);
  if (n < 3 || area(pts) < 0.001) return false;
  for (let i = 0; i < n; i++) {
    const a = pts[i], b = pts[(i + 1) % n];
    if (Math.hypot(a[0] - b[0], a[1] - b[1]) < 0.05) return false;
    for (let j = i + 2; j < n; j++) {
      if (!i && j === n - 1) continue;
      const c = pts[j], d = pts[(j + 1) % n];
      if ((side(a, b, c) * side(a, b, d) < 0 && side(c, d, a) * side(c, d, b) < 0) || on(a, b, c) || on(a, b, d) || on(c, d, a) || on(c, d, b)) return false;
    }
  }
  return true;
}
// Neuer Umriss für Körper b. src[i] = alte Kante, aus der die neue Kante i entstanden ist: Wandangaben und „Wie …“-Verweise wandern mit.
export function applyOutline(recipe, b, pts, src) {
  const oldKey = [];
  for (const g of wallGroups(footprint(b))) for (const i of g) oldKey[i] = "w" + g[0];
  const old = b.faces || {}, faces = Object.fromEntries(Object.entries(old).filter(([k]) => !/^w\d+$/.test(k))), moved = new Map();
  for (const g of wallGroups(pts)) {
    const from = oldKey[src[g[0]]], key = "w" + g[0];
    if (!from) continue;
    const s = old[from] && structuredClone(old[from]);
    if (s) { if (moved.has(from)) delete s.items; faces[key] = s; }
    if (!moved.has(from)) moved.set(from, key);
  }
  b.faces = faces; b.pts = pts.map((p) => [r3(p[0]), r3(p[1])]); b.shape = "poly";
  delete b.l; delete b.w; delete b.d; delete b.n;
  for (const o of recipe.bodies) for (const [part, s] of Object.entries(o.faces || {})) {
    if (!s.same?.startsWith(b.id + "/w")) continue;
    const to = moved.get(s.same.slice(b.id.length + 1));
    if (to && !(o === b && to === part)) s.same = `${b.id}/${to}`; else delete s.same;
  }
}

// ------------------------------------------------------------------ Griffe
function icon(kind) {
  const c = document.createElement("canvas"); c.width = c.height = 64;
  const g = c.getContext("2d");
  const fill = { corner: "#fff", picked: "#ff9f1a", edge: "#4f9dff", height: "#2f7de0", rotate: "#2f7de0" }[kind];
  g.beginPath(); g.arc(32, 32, 27, 0, 7); g.fillStyle = fill; g.fill();
  g.lineWidth = 7; g.strokeStyle = kind === "corner" ? "#1d5fb8" : "#fff"; g.stroke();
  g.strokeStyle = g.fillStyle = "#fff"; g.lineWidth = 6;
  if (kind === "height") {
    g.beginPath(); g.moveTo(32, 18); g.lineTo(32, 46); g.stroke();
    for (const [y, d] of [[10, 12], [54, -12]]) { g.beginPath(); g.moveTo(32, y); g.lineTo(21, y + d); g.lineTo(43, y + d); g.fill(); }
  }
  if (kind === "rotate") {
    g.beginPath(); g.arc(32, 32, 14, -0.3, 4.6); g.stroke();
    g.beginPath(); g.moveTo(31, 8); g.lineTo(46, 19); g.lineTo(30, 28); g.fill();
  }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  return t;
}
const PX = { corner: 20, picked: 22, edge: 15, height: 32, rotate: 30 };

/* env: camera, renderer, controls, scene, model, host, recipe(), body(), vertex(), select(body, faceKey), pickVertex(i), commit(fn), changed() */
export function createKit(env) {
  const { camera, renderer, controls, scene, model, host } = env, dom = renderer.domElement;
  const ray = new THREE.Raycaster(), group = new THREE.Group(), ghost = new THREE.Group(), outline = new THREE.Group();
  const maps = Object.fromEntries(Object.keys(PX).map((k) => [k, icon(k)]));
  const stem = new THREE.Line(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: "#2f7de0", depthTest: false, transparent: true }));
  stem.renderOrder = 9; stem.frustumCulled = false;
  scene.add(ghost, outline, stem, group);
  let handles = [], drag = null;

  const bodyNow = () => drag?.next || env.body();
  const taper = (b) => (Math.abs((b.top ?? 1) - 1) < 1e-3 ? 1 : b.top);
  function topRing(b, pts) {
    const t = taper(b), cx = pts.reduce((s, p) => s + p[0], 0) / pts.length, cy = pts.reduce((s, p) => s + p[1], 0) / pts.length;
    return pts.map((p) => [cx + (p[0] - cx) * t, cy + (p[1] - cy) * t]);
  }
  const at = (b, p, z) => { const [x, y] = toWorld(b, p); return new THREE.Vector3(x, z, -y); };
  const roofRise = (b) => { const r = b.roof || {}; return r.type === "none" ? 0 : (["shed", "gable", "arch"].includes(r.type) ? r.h || 0 : 0) + (r.thick || 0); };
  const clear = (g) => { for (const m of [...g.children]) { g.remove(m); m.geometry?.dispose(); m.material?.dispose(); } };

  function drawOutline() {
    clear(outline);
    const b = bodyNow();
    if (!b || b.hidden) return;
    const pts = footprint(b), top = topRing(b, pts), z0 = b.z || 0, z1 = z0 + b.h, v = [];
    pts.forEach((p, i) => {
      const j = (i + 1) % pts.length;
      v.push(at(b, top[i], z1), at(b, top[j], z1), at(b, p, z0), at(b, pts[j], z0));
      if (pts.length <= 12) v.push(at(b, p, z0), at(b, top[i], z1));
    });
    const l = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(v), new THREE.LineBasicMaterial({ color: "#8cc4ff", depthTest: false, transparent: true, opacity: 0.85 }));
    l.renderOrder = 8;
    outline.add(l);
  }
  function drawGhost() {
    clear(ghost);
    const b = drag?.next;
    if (!b) return;
    const pts = footprint(b), top = topRing(b, pts), z0 = b.z || 0, z1 = z0 + b.h, v = [];
    pts.forEach((p, i) => {
      const j = (i + 1) % pts.length, a = at(b, p, z0), c = at(b, pts[j], z0), d = at(b, top[j], z1), e = at(b, top[i], z1);
      v.push(a, c, d, a, d, e);
    });
    for (const t of THREE.ShapeUtils.triangulateShape(top.map((p) => new THREE.Vector2(...p)), [])) v.push(...t.map((i) => at(b, top[i], z1)));
    const m = new THREE.Mesh(new THREE.BufferGeometry().setFromPoints(v),
      new THREE.MeshBasicMaterial({ color: "#4f9dff", transparent: true, opacity: 0.42, side: THREE.DoubleSide, depthWrite: false }));
    ghost.add(m);
  }

  // Griffe neu aufbauen (nach Auswahl oder Änderung)
  function sync() {
    for (const h of handles) { group.remove(h.sprite); h.sprite.material.dispose(); }
    handles = [];
    drawOutline();
    const b = bodyNow();
    stem.visible = false;
    if (!b || b.hidden) return;
    const pts = footprint(b), top = topRing(b, pts), box = bbox(top), z = (b.z || 0) + b.h;
    const add = (kind, pos, data, off = [0, 0]) => {
      const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: maps[kind], depthTest: false, depthWrite: false, transparent: true, toneMapped: false }));
      sprite.renderOrder = kind === "edge" ? 10 : 11;
      group.add(sprite);
      handles.push({ kind, pos, off, sprite, ...data });
    };
    const mid = (p, q) => [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2];
    if (b.shape === "box" || b.shape === "poly") {
      top.forEach((p, i) => add(b.shape === "poly" && env.vertex() === i ? "picked" : "corner", at(b, p, z), { type: "corner", i }));
      top.forEach((p, i) => add("edge", at(b, mid(p, top[(i + 1) % top.length]), z), { type: "edge", i }));
    } else {
      // Zylinder: Durchmesser; Rundbau: Breite an den Seiten, Tiefe vorne und hinten
      const t = taper(b), rx = (b.shape === "ngon" ? b.d / 2 : b.w / 2) * t, ry = (b.shape === "ngon" ? b.d / 2 : Math.max(b.l, b.w / 2 + 0.1) / 2) * t;
      [[0, -ry], [rx, 0], [0, ry], [-rx, 0]].forEach((p, i) => add("corner", at(b, p, z), { type: "size", i }));
    }
    add("height", at(b, [box.cx, box.cy], z + roofRise(b)), { type: "height" }, [0, -34]);
    add("rotate", at(b, [box.cx, box.y0], z), { type: "rotate", base: at(b, [box.cx, box.y0], z), out: at(b, [box.cx, box.y0 - 1], z).sub(at(b, [box.cx, box.y0], z)) });
    update();
  }
  const wpp = (p) => Math.max(0.0001, -p.clone().applyMatrix4(camera.matrixWorldInverse).z) * 2 * Math.tan(camera.fov * Math.PI / 360) / (dom.clientHeight || 1);
  // jedes Bild: Griffe gleich groß auf dem Schirm
  function update() {
    camera.updateMatrixWorld();
    for (const h of handles) {
      if (h.type === "rotate") {
        h.pos = h.base.clone().addScaledVector(h.out, 46 * wpp(h.base));
        stem.geometry.setFromPoints([h.base, h.pos]); stem.visible = true;
      }
      const px = PX[h.kind], s = px * wpp(h.pos);
      h.sprite.position.copy(h.pos); h.sprite.scale.set(s, s, 1);
      h.sprite.center.set(0.5 - h.off[0] / px, 0.5 + h.off[1] / px);
    }
  }
  function screen(h) {
    const v = h.pos.clone().project(camera);
    return v.z > 1 ? null : [(v.x + 1) / 2 * dom.clientWidth + h.off[0], (1 - v.y) / 2 * dom.clientHeight + h.off[1]];
  }
  function handleAt(x, y) {
    let best = null, dist = GRAB + 0.01;
    for (const h of handles) {
      const p = screen(h);
      if (!p) continue;
      const d = Math.hypot(p[0] - x, p[1] - y) - (h.type === "edge" ? 0 : 3);
      if (d < dist) { dist = d; best = h; }
    }
    return best;
  }
  function cast(e) {
    const r = dom.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, 1 - ((e.clientY - r.top) / r.height) * 2), camera);
  }
  // Punkt unter dem Mauszeiger auf der waagerechten Ebene in Höhe z, in Vorlagen-Koordinaten
  function ground(e, z) {
    cast(e);
    const p = ray.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), -z), new THREE.Vector3());
    return p && p.distanceTo(camera.position) < 2500 ? [p.x, -p.z] : null;
  }
  const meshes = (id) => model.children.filter((m) => m.userData.key.startsWith(id + "/"));
  function shift(id, dx, dy) { for (const m of meshes(id)) { m.position.x += dx; m.position.z -= dy; } }

  // ---------------------------------------------------------------- Ziehen
  function down(e) {
    if (e.button !== 0 || drag || e.target !== dom) return;
    document.activeElement?.blur?.();                           // offenes Zahlenfeld zuerst übernehmen
    const r = dom.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    const h = handleAt(mx, my), start = { x0: e.clientX, y0: e.clientY, moved: false, shown: false };
    if (h) {
      const b = env.body();
      drag = { ...start, h, id: b.id, base: structuredClone(b), wpp: wpp(h.pos), plane: h.type === "rotate" ? h.pos.y : (b.z || 0) + b.h };
    } else {
      cast(e);
      const hit = ray.intersectObjects(model.children)[0];
      if (!hit) { drag = { ...start, empty: true }; return; }   // leere Fläche: OrbitControls dreht die Ansicht
      const key = hit.object.userData.key, id = key.split("/")[0], was = env.body()?.id === id;
      if (!was) env.select(id, null);
      const b = env.body();
      drag = { ...start, id, key, was, move: true, base: structuredClone(b), plane: hit.point.y };
      drag.start = meshes(id).map((m) => [m, m.position.x, m.position.z]);
    }
    controls.enabled = false;
    dom.setPointerCapture(e.pointerId);
  }
  function move(e) {
    if (!drag) {
      const r = dom.getBoundingClientRect();
      if (e.target !== dom || e.buttons) return;
      const h = handleAt(e.clientX - r.left, e.clientY - r.top);
      if (h) dom.style.cursor = h.type === "height" ? "ns-resize" : h.type === "rotate" ? "grab" : "pointer";
      else { cast(e); dom.style.cursor = ray.intersectObjects(model.children)[0] ? "move" : ""; }
      return;
    }
    if (Math.hypot(e.clientX - drag.x0, e.clientY - drag.y0) > 4) drag.moved = true;
    if (!drag.moved || drag.empty) return;
    // Ausgangspunkt erst jetzt: beim Auswählen kann sich die Breite der Ansicht geändert haben
    drag.p0 ||= ground({ clientX: drag.x0, clientY: drag.y0 }, drag.plane);
    if (!drag.p0) return;
    const p = drag.h?.type === "height" ? drag.p0 : ground(e, drag.plane);
    if (!p) return;
    const b = drag.base, dx = p[0] - drag.p0[0], dy = p[1] - drag.p0[1], free = e.shiftKey, step = free ? 0.05 : 0.5;
    const next = structuredClone(b);
    if (drag.move) {
      next.x = clamp(snap((b.x || 0) + dx, step), -1000, 1000); next.y = clamp(snap((b.y || 0) + dy, step), -1000, 1000);
      for (const [m, x, z] of drag.start) { m.position.x = x + next.x - (b.x || 0); m.position.z = z - (next.y - (b.y || 0)); }
      drag.next = next;
      sync();
      return;
    }
    const h = drag.h, size = (v, was) => Math.max(0.05, snap(v, was < 1 ? 0.05 : step));
    if (h.type === "height") {
      // Bildschirmweg nach oben in Meter, auch bei steilem Blick brauchbar
      const look = camera.getWorldDirection(new THREE.Vector3()), flat = Math.max(0.35, Math.hypot(look.x, look.z));
      next.h = Math.min(400, size(b.h + (drag.y0 - e.clientY) * drag.wpp / flat, b.h));
    } else if (h.type === "rotate") {
      const c = bbox(footprint(b)), [cx, cy] = toWorld(b, [c.cx, c.cy]);
      const turn = Math.atan2(p[1] - cy, p[0] - cx) - Math.atan2(drag.p0[1] - cy, drag.p0[0] - cx);
      let rot = snap((b.rot || 0) - turn * 180 / Math.PI, free ? 1 : 5) % 360;
      if (rot > 180) rot -= 360; else if (rot <= -180) rot += 360;
      next.rot = rot;
      const [nx, ny] = toWorld(next, [c.cx, c.cy]);             // um die Mitte des Körpers drehen
      next.x = r3((next.x || 0) + cx - nx); next.y = r3((next.y || 0) + cy - ny);
    } else {
      const t = taper(b), d = localDelta(b, dx, dy).map((v) => v / t);
      if (b.shape === "poly") {
        const pts = footprint(b), n = pts.length, src = pts.map((_, i) => i);
        let i = h.i;
        if (h.type === "edge") {                                // neue Ecke einfügen
          const q = pts[(i + 1) % n];
          pts.splice(i + 1, 0, [(pts[i][0] + q[0]) / 2, (pts[i][1] + q[1]) / 2]);
          src.splice(i + 1, 0, i); i += 1;
        }
        pts[i] = [snap(pts[i][0] + d[0], step), snap(pts[i][1] + d[1], step)];
        if (!outlineOk(pts)) return;                            // Überschneidung: Schritt verwerfen
        next.pts = pts; drag.src = src; drag.vertex = i;
      } else if (b.shape === "box" || (b.shape === "round" && (h.i === 0 || h.i === 2))) {
        // gegenüberliegende Seite bleibt stehen
        const l = b.shape === "box" ? b.l : b.w, w = b.shape === "box" ? b.w : Math.max(b.l, b.w / 2 + 0.1);
        const [sx, sy] = b.shape === "round" ? [0, h.i ? 1 : -1]
          : h.type === "corner" ? [[-1, -1], [1, -1], [1, 1], [-1, 1]][h.i] : [[0, -1], [1, 0], [0, 1], [-1, 0]][h.i];
        const nl = sx ? Math.min(500, size(l + sx * d[0], l)) : l, nw = sy ? Math.min(500, size(w + sy * d[1], w)) : w;
        const [x, y] = toWorld(b, [sx * (nl - l) / 2, sy * (nw - w) / 2]);
        next.x = r3(x); next.y = r3(y);
        if (b.shape === "box") { next.l = nl; next.w = nw; } else next.l = Math.max(nw, r3(b.w / 2 + 0.1));
      } else if (b.shape === "round") {
        next.w = Math.min(500, size(b.w + (h.i === 1 ? 2 : -2) * d[0], b.w));
      } else {
        const axis = [[0, -1], [1, 0], [0, 1], [-1, 0]][h.i];
        next.d = Math.min(300, size(b.d + 2 * (d[0] * axis[0] + d[1] * axis[1]), b.d));
      }
    }
    drag.next = next;
    for (const m of meshes(drag.id)) { m.material.transparent = true; m.material.opacity = 0.2; m.material.depthWrite = false; }
    drawGhost(); sync();
  }
  function end(cancel) {
    const d = drag;
    if (!d) return;
    drag = null;
    controls.enabled = true;
    const b = !d.empty && env.body();
    const changed = b && d.next && JSON.stringify(d.next) !== JSON.stringify(d.base);
    if (cancel || !changed) {
      if (d.move) for (const [m, x, z] of d.start) { m.position.x = x; m.position.z = z; }
      for (const m of d.id ? meshes(d.id) : []) { m.material.opacity = 1; m.material.transparent = false; m.material.depthWrite = true; }
      clear(ghost);
      if (cancel) { sync(); return env.changed(); }
      if (d.empty) { if (!d.moved) env.select(null, null); }
      else if (!d.moved) {
        if (d.move && d.was) env.select(d.id, d.key);
        else if (d.h?.type === "corner" && b.shape === "poly") env.pickVertex(d.h.i);
      }
      sync();
      return env.changed();
    }
    env.commit(() => {
      const cur = env.body(), next = d.next;
      if (d.src) { applyOutline(env.recipe(), cur, next.pts, d.src); cur.x = next.x; cur.y = next.y; }
      else for (const k of ["x", "y", "l", "w", "d", "h", "rot"]) if (next[k] !== d.base[k]) cur[k] = next[k];
    }, d.vertex);
    sync();
  }
  host.addEventListener("pointerdown", down, true);              // vor OrbitControls
  dom.addEventListener("pointermove", move);
  dom.addEventListener("pointerup", () => end(false));
  dom.addEventListener("pointercancel", () => end(true));

  return { sync, update, shift, handleAt, screen,
    get handles() { return handles; },
    get dragging() { return !!drag && !drag.empty; },
    cancel() { end(true); },
    clearGhost() { clear(ghost); } };
}
