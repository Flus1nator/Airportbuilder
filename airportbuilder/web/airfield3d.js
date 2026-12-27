/* Rollfeld und Bäume in der 3D-Vorschau: Linien, Lichter, Schilder, PAPI, Windsack, Wälder und Anflugflächen.
   Alles liegt in wenigen großen Netzen, damit auch große Flughäfen flüssig bleiben. */
import * as THREE from "./vendor/three/three.module.min.js";

const YELLOW = "#f2c230", WHITE = "#f4f4f4";
// Streifen je Linienart: [Versatz nach links, Breite, Strich, Lücke, Beginn]. Ohne Strich durchgezogen (Meter)
const STRIPES = {
  1: [[0, .2]], 2: [[0, .2, 2, 2]], 3: [[.2, .2], [-.2, .2]],
  4: [[.68, .22, .9, .9], [.23, .22, .9, .9], [-.23, .22], [-.68, .22]], 5: [[.23, .22, .9, .9], [-.23, .22]],
  6: [[.6, .2], [-.6, .2], [0, 1.2, .3, 1.5]], 7: [[0, .2], [.4, .2, 1.5, 1.5], [-.4, .2, 1.5, 1.5]],
  8: [[0, .2, 5, 12]], 9: [[.2, .2, 5, 12], [-.2, .2, 5, 12]],
  20: [[0, .2]], 21: [[.15, .3, .3, .3], [-.15, .3, .3, .3, .3]], 22: [[0, .2, 3, 3]],
};
const FAR = 220;                                  // ab diesem Abstand halten dünne Striche die Linien sichtbar (m)

export const lineColour = (t) => (t >= 20 && t < 50 ? WHITE : YELLOW);

/* Streifen eines Linienzugs als Vierecke anhängen */
function ribbon(out, p, [offset, width, dash = 0, gap = 0, start = 0], y, colour) {
  let run = 0;                                    // zurückgelegter Weg
  const period = dash + gap;
  for (let i = 0; i + 3 < p.length; i += 2) {
    const ax = p[i], az = p[i + 1], dx = p[i + 2] - ax, dz = p[i + 3] - az, len = Math.hypot(dx, dz);
    if (!len) continue;
    const ux = dx / len, uz = dz / len, lx = uz, lz = -ux;             // links der Laufrichtung
    const quad = (a, b) => {
      const n = out.pos.length / 3;
      for (const [d, s] of [[a, offset + width / 2], [b, offset + width / 2], [b, offset - width / 2], [a, offset - width / 2]]) {
        out.pos.push(ax + ux * d + lx * s, y, az + uz * d + lz * s);
        out.col.push(colour.r, colour.g, colour.b);
      }
      out.idx.push(n, n + 2, n + 1, n, n + 3, n + 2);
    };
    if (!dash) quad(0, len);
    else for (let k = Math.floor((run - start) / period); k * period + start < run + len; k++) {
      const a = Math.max(0, k * period + start - run), b = Math.min(len, k * period + start + dash - run);
      if (b > a) quad(a, b);
    }
    run += len;
  }
}

function flatMesh(out) {
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(out.pos, 3));
  g.setAttribute("color", new THREE.Float32BufferAttribute(out.col, 3));
  g.setIndex(out.idx);
  return new THREE.Mesh(g, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -20 }));
}

function drawLines(group, f) {
  const paint = { pos: [], col: [], idx: [] }, thin = { pos: [], col: [] }, owner = [];
  const black = new THREE.Color("#111111"), white = new THREE.Color(WHITE);
  for (const line of f.lines) for (const s of line.segs) {
    const t = s.t > 50 && s.t < 60 ? s.t - 50 : s.t, colour = new THREE.Color(lineColour(s.t));
    if (s.t) {
      const stripes = STRIPES[t] || STRIPES[1];
      if (s.t > 50) ribbon(paint, s.p, [0, 2 * Math.max(...stripes.map(([o, w]) => Math.abs(o) + w / 2)) + .3], .05, black);
      for (const st of stripes) ribbon(paint, s.p, st, .07, colour);
    }
    for (let i = 0; i + 3 < s.p.length; i += 2) {                      // unsichtbar, wo nur Lichter liegen: So lassen auch sie sich anklicken
      thin.pos.push(s.p[i], .1, s.p[i + 1], s.p[i + 2], .1, s.p[i + 3]);
      const c = s.t ? colour : new THREE.Color("#4d6a4d");
      thin.col.push(c.r, c.g, c.b, c.r, c.g, c.b);
      owner.push(line);
    }
  }
  for (const { p } of f.paint) {
    const n = paint.pos.length / 3;
    for (const [x, z] of p) { paint.pos.push(x, .06, z); paint.col.push(white.r, white.g, white.b); }
    paint.idx.push(n, n + 1, n + 2, n, n + 2, n + 3);
  }
  if (paint.idx.length) group.add(flatMesh(paint));
  if (!owner.length) return;
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(thin.pos, 3));
  g.setAttribute("color", new THREE.Float32BufferAttribute(thin.col, 3));
  const m = new THREE.LineSegments(g, new THREE.LineBasicMaterial({ vertexColors: true }));
  m.userData.item = (hit) => ({ kind: "line", ...owner[hit.index >> 1] });
  m.userData.far = true;
  group.add(m);
}

let dot = null;
function dotTexture() {
  if (dot) return dot;
  const c = document.createElement("canvas"); c.width = c.height = 32;
  const x = c.getContext("2d");
  x.fillStyle = "#fff"; x.beginPath(); x.arc(16, 16, 14, 0, 7); x.fill();
  dot = new THREE.CanvasTexture(c);
  return dot;
}

function drawLights(group, f) {
  const pos = [], col = [], owner = [], cache = {};
  for (const l of f.lights) {
    l.c.forEach((c, i) => {
      const k = cache[c] = cache[c] || new THREE.Color(c);
      pos.push(l.p[i * 3], l.p[i * 3 + 2], l.p[i * 3 + 1]); col.push(k.r, k.g, k.b); owner.push(l);
    });
  }
  if (!owner.length) return;
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
  const m = new THREE.Points(g, new THREE.PointsMaterial({ size: 6 * Math.min(window.devicePixelRatio, 2), sizeAttenuation: false, vertexColors: true, map: dotTexture(),
    alphaTest: .3, toneMapped: false, fog: false }));
  m.userData.item = (hit) => {
    const l = owner[hit.index];
    return l.kind === "line" ? { kind: "line", ...f.lines.find((x) => x.id === l.id) } : l;
  };
  group.add(m);
}

const FACE = { Y: ["#f2c230", "#111", "#111"], R: ["#c1121f", "#fff", "#fff"], L: ["#111", "#f2c230", "#f2c230"], B: ["#111", "#fff", "#fff"] };
const SIGN_H = { 1: .55, 2: .75, 3: .95, 4: 1.2, 5: .75 };
const faceCache = new Map();
function signFace(parts) {
  const key = JSON.stringify(parts);
  if (faceCache.has(key)) return faceCache.get(key);
  const c = document.createElement("canvas"), x = c.getContext("2d"), font = "700 46px Arial, sans-serif";
  x.font = font;
  const widths = parts.map((p) => Math.max(44, x.measureText(p.t).width + 26));
  c.width = Math.max(44, widths.reduce((a, b) => a + b, 0)); c.height = 64;
  let at = 0;
  parts.forEach((p, i) => {
    const [bg, fg, line] = FACE[p.s] || FACE.Y;
    x.fillStyle = bg; x.fillRect(at, 0, widths[i], 64);
    if (p.s === "L") { x.strokeStyle = line; x.lineWidth = 3; x.strokeRect(at + 4, 4, widths[i] - 8, 56); }
    x.fillStyle = fg; x.font = font; x.textAlign = "center"; x.textBaseline = "middle";
    x.fillText(p.t, at + widths[i] / 2, 34);
    at += widths[i];
  });
  const map = new THREE.CanvasTexture(c);
  map.colorSpace = THREE.SRGBColorSpace;
  const out = { mat: new THREE.MeshBasicMaterial({ map }), aspect: c.width / c.height };
  if (faceCache.size > 800) faceCache.clear();
  faceCache.set(key, out);
  return out;
}

const DARK = new THREE.MeshStandardMaterial({ color: "#22252a", roughness: 1 });
const flat = (color) => new THREE.MeshBasicMaterial({ color, toneMapped: false });
const MAT = { red: flat("#ff3b30"), white: flat("#fff6dc"), amber: flat("#ffb52e"), green: flat("#3ddc6a"), orange: new THREE.MeshStandardMaterial({ color: "#ff7a1a", side: THREE.DoubleSide }) };

function drawSigns(group, f) {
  for (const s of f.signs) {
    const front = signFace(s.front.length ? s.front : [{ s: "Y", t: "?" }]), h = SIGN_H[s.size] || .75, w = h * front.aspect;
    const back = s.back.length ? signFace(s.back).mat : DARK;
    const board = new THREE.Mesh(new THREE.BoxGeometry(w, h, .15), [DARK, DARK, DARK, DARK, front.mat, back]);
    board.position.y = .3 + h / 2;
    const foot = new THREE.Mesh(new THREE.BoxGeometry(w * .8, .3, .1), DARK);
    foot.position.y = .15;
    const g = new THREE.Group();
    g.add(board, foot);
    g.position.set(s.x, 0, s.z);
    g.rotation.y = -s.heading * Math.PI / 180;                          // Blickrichtung dessen, der auf die Vorderseite schaut
    g.userData.item = () => ({ kind: "sign", ...s });
    group.add(g);
  }
}

function pointModel(p) {
  const g = new THREE.Group();
  const box = (x, y, z, w, h, d, mat) => { const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat); m.position.set(x, y, z); g.add(m); };
  if (p.kind === "light") {
    const lamps = { 1: [["white", 0], ["red", 9]], 2: "wwrr", 3: "rrww", 4: "wwrr", 5: [["amber", 0]], 6: [["amber", -.4], ["amber", .4]], 7: "wr", 8: "rw" }[p.type] || "wr";
    const list = typeof lamps === "string" ? [...lamps].map((c, i) => [c === "r" ? "red" : "white", (i - (lamps.length - 1) / 2) * 9]) : lamps;
    for (const [c, x] of list) { box(x, .35, 0, p.type === 6 ? .5 : 1.6, .5, .8, DARK); box(x, .4, .42, p.type === 6 ? .4 : 1.4, .35, .05, MAT[c]); }
    g.rotation.y = -p.heading * Math.PI / 180;
  } else if (p.kind === "windsock") {
    box(0, 3, 0, .15, 6, .15, DARK);
    const sock = new THREE.Mesh(new THREE.CylinderGeometry(.25, .5, 3.5, 12, 1, true), MAT.orange);
    sock.rotation.z = Math.PI / 2; sock.position.set(1.9, 5.7, 0); g.add(sock);
  } else {
    box(0, 5, 0, .4, 10, .4, DARK);
    for (const [y, m] of [[10.3, "white"], [11, p.type === 2 ? "amber" : "green"]]) { const b = new THREE.Mesh(new THREE.SphereGeometry(.45, 12, 8), MAT[m]); b.position.y = y; g.add(b); }
  }
  g.position.set(p.x, 0, p.z);
  g.userData.item = () => p;
  return g;
}

/* groups: { lines, lights, signs }, alle leer */
export function drawField(groups, f) {
  drawLines(groups.lines, f);
  drawLights(groups.lights, f);
  drawSigns(groups.signs, f);
  for (const p of f.points) groups.lights.add(pointModel(p));
}

/* Vor jedem Bild: dünne Striche nur aus der Ferne, aus der Nähe zeigen die Flächen das genaue Muster */
export function updateField(group, camera, target) {
  const far = camera.position.distanceTo(target) > FAR;
  for (const m of group.children) if (m.userData.far) m.visible = far;
}

/* Angeklicktes Element: { item, point, distance } oder null */
export function pickField(ray, groups, camera, target) {
  const d = camera.position.distanceTo(target);
  ray.params.Line.threshold = Math.min(6, Math.max(.3, d * .006));
  ray.params.Points.threshold = Math.min(6, Math.max(.3, d * .006));
  const found = [];
  for (const g of groups) {
    if (!g.visible) continue;
    for (const hit of ray.intersectObjects(g.children, true)) {
      let o = hit.object;
      while (o && !o.userData.item) o = o.parent;
      if (o) found.push({ item: o.userData.item(hit), point: hit.point, distance: hit.distance, flat: !!hit.object.isLine });
    }
  }
  // Schilder und Lichter sind klein: Sie gehen vor, wenn dicht dahinter eine Linie liegt
  const best = found.filter((x) => !x.flat).sort((a, b) => a.distance - b.distance)[0];
  const line = found.filter((x) => x.flat).sort((a, b) => a.distance - b.distance)[0];
  return best && (!line || best.distance < line.distance * 1.1) ? best : line || best || null;
}

/* Markierung um das gewählte Element */
export function markField(item, group) {
  for (const c of [...group.children]) { group.remove(c); c.geometry.dispose(); }
  if (!item) return;
  const mat = new THREE.LineBasicMaterial({ color: "#4f9dff", depthTest: false, transparent: true });
  const add = (pts) => {
    const m = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), mat);
    m.renderOrder = 10; group.add(m);
  };
  if (item.kind === "line") for (const s of item.segs) {
    const pts = [];
    for (let i = 0; i < s.p.length; i += 2) pts.push(new THREE.Vector3(s.p[i], .3, s.p[i + 1]));
    add(pts);
  } else if (item.kind === "runway") {
    for (let i = 0; i < item.c.length; i++) ring(item.p[i * 3], item.p[i * 3 + 1], 1.2);
  } else ring(item.x, item.z, item.kind === "light" ? 16 : 2.5);
  function ring(x, z, r) {
    add(Array.from({ length: 25 }, (_, k) => new THREE.Vector3(x + r * Math.cos(k * Math.PI / 12), .3, z + r * Math.sin(k * Math.PI / 12))));
  }
}

// ------------------------------------------------------------------ Bäume
const CROWN = [() => new THREE.SphereGeometry(.27, 6, 4).scale(1, 1.6, 1).translate(0, .57, 0),
  () => new THREE.ConeGeometry(.2, .95, 6).translate(0, .52, 0), () => new THREE.SphereGeometry(.6, 5, 3).scale(1, .8, 1).translate(0, .45, 0)];
const GREEN = ["#5f9a4c", "#437a54", "#83a856"], OWN = ["#93d873", "#6cc282", "#b4dc70"], OVER = "#e0342b";

/* groups: { trees, surface }, beide leer */
export function drawTrees(groups, d) {
  const by = [[], [], []];
  for (let i = 0; i < d.trees.length; i += 4) by[d.trees[i + 3] & 3].push(i);
  by.forEach((list, look) => {
    if (!list.length) return;
    const m = new THREE.InstancedMesh(CROWN[look](), new THREE.MeshLambertMaterial({ color: "#ffffff" }), list.length);
    const mx = new THREE.Matrix4(), col = new THREE.Color();
    list.forEach((i, n) => {
      const [x, z, h, flag] = d.trees.slice(i, i + 4), tone = .85 + ((i * 7919) % 100) / 330;       // leicht verschieden hell
      const w = Math.min(h, 14);                                       // hohe Bäume werden nicht beliebig breit
      mx.makeScale(w, h, w).setPosition(x, 0, z);
      m.setMatrixAt(n, mx);
      m.setColorAt(n, col.set(flag & 4 ? OVER : (flag & 8 ? OWN : GREEN)[look]).multiplyScalar(flag & 4 ? 1 : tone));
    });
    m.frustumCulled = false;
    groups.trees.add(m);
  });
  for (const a of d.areas) {
    const pts = [...a.p, a.p[0]].map(([x, z]) => new THREE.Vector3(x, .4, z));
    const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineDashedMaterial({ color: a.kind === "none" ? "#e8e8e8" : "#6ee797", dashSize: 12, gapSize: 8 }));
    l.computeLineDistances();
    groups.trees.add(l);
  }
  for (const s of d.surfaces) {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(s.p.flat(), 3));
    g.setIndex([0, 1, 2, 0, 2, 3]);
    groups.surface.add(new THREE.Mesh(g, new THREE.MeshBasicMaterial({ color: "#ffb52e", transparent: true, opacity: .14, side: THREE.DoubleSide, depthWrite: false })));
    const edge = [...s.p, s.p[0]].map((p) => new THREE.Vector3(...p));
    groups.surface.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(edge), new THREE.LineBasicMaterial({ color: "#ffb52e" })));
  }
}
