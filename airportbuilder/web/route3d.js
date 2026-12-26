/* Route in 3D: Gelände aus X-Plane mit den geplanten Luftbildern, an der Position der Route. */
import * as THREE from "./vendor/three/three.module.min.js";
import { OrbitControls } from "./vendor/three/OrbitControls.js";
import { geometry } from "./viewer.js";
import { showFrame } from "./frames.js";

const $ = (s) => document.querySelector(s);
const FT = 0.3048, STEP_M = 4000, MARK_M = 14000;       // nach dieser Strecke wird das Gelände nachgeladen
const F = { plan: null, renderer: null, scene: null, camera: null, controls: null, meshes: new Map(), marks: new Map(), at: null, raf: 0, list: [], play: false, last: 0, no: 0, open: false };

function init() {
  const host = $("#rt-canvas");
  F.renderer = new THREE.WebGLRenderer({ antialias: true, logarithmicDepthBuffer: true });
  F.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  F.renderer.outputColorSpace = THREE.SRGBColorSpace;
  host.prepend(F.renderer.domElement);
  F.scene = new THREE.Scene();
  F.scene.background = new THREE.Color("#a9c3dc");
  F.scene.fog = new THREE.Fog("#a9c3dc", 7000, 17000);
  F.camera = new THREE.PerspectiveCamera(50, 1, 2, 60000);
  F.controls = new OrbitControls(F.camera, F.renderer.domElement);
  F.controls.maxPolarAngle = Math.PI * .52;
  F.controls.addEventListener("start", () => { F.play = false; label(); });
  F.land = new THREE.Group();
  F.scene.add(F.land);
  F.scene.add(new THREE.HemisphereLight("#e8f0fa", "#77785f", 1.6));      // nur für die Landmarken, der Boden ist schon ausgeleuchtet
  const sun = new THREE.DirectionalLight("#fff3dc", 2.2);
  sun.position.set(-600, 900, 700); F.scene.add(sun);
  const sea = new THREE.Mesh(new THREE.CircleGeometry(40000, 48).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: "#1d4a6b" }));
  sea.position.y = -2;
  F.sea = sea; F.scene.add(sea);
  window.addEventListener("resize", resize);
  $("#rt-close").addEventListener("click", close);
  $("#rt-play").addEventListener("click", () => { F.play = !F.play; F.last = 0; label(); if (F.play) look(); });
  $("#rt-pos").addEventListener("input", () => { F.play = false; label(); F.dist = Number($("#rt-pos").value) / 1000 * total(); look(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && F.open && !$("#rt-root").classList.contains("hidden")) close(); });
}
const label = () => { $("#rt-play").textContent = F.play ? "Anhalten" : "Abfliegen"; };
const total = () => F.plan.profile[F.plan.profile.length - 1][0];
function resize() {
  const h = $("#rt-canvas");
  F.renderer.setSize(h.clientWidth, h.clientHeight, false);
  F.camera.aspect = h.clientWidth / Math.max(1, h.clientHeight); F.camera.updateProjectionMatrix();
}

// Punkt der Route nach d Seemeilen: Position, Höhe, Detailstufe
function along(d) {
  const p = F.plan.profile;
  let i = 0;
  while (i + 2 < p.length && p[i + 1][0] <= d) i++;
  const a = p[i], b = p[Math.min(i + 1, p.length - 1)], f = b[0] > a[0] ? Math.min(1, Math.max(0, (d - a[0]) / (b[0] - a[0]))) : 0;
  const mix = (k) => a[k] + (b[k] - a[k]) * f;
  return { alt: mix(1), ground: mix(3), lat: mix(4), lon: mix(5), zl: a[2] };
}
function local(lat, lon) {
  const m = Math.PI * 6371008.8 / 180;
  return [(lon - F.origin[0]) * m * Math.cos(F.origin[1] * Math.PI / 180), (F.origin[1] - lat) * m];
}

async function load(pos) {
  const no = ++F.no;
  F.at = pos;
  $("#rt-status").classList.remove("hidden");
  $("#rt-status").textContent = "Gelände und Luftbilder werden geladen …";
  let d;
  const near = F.list.filter((e) => window.L.latLng(e).distanceTo([pos.lat, pos.lon]) < MARK_M);
  try { d = await window.AB_api("/api/route/view", { lat: pos.lat, lon: pos.lon, points: near.map((e) => [e.lat, e.lon]) }); }
  catch (e) { $("#rt-status").textContent = e.message; return; }
  if (no !== F.no) return;
  const old = F.origin;
  F.origin = d.origin;
  if (old) {                               // alles auf den neuen Ursprung verschieben
    const [x, z] = local(old[1], old[0]);
    for (const m of F.meshes.values()) { m.position.x += x; m.position.z += z; }
  }
  const want = new Set(d.patches.map((p) => `${p.zl}/${p.x}/${p.y}`));
  for (const [k, m] of F.meshes) if (!want.has(k)) { drop(m); F.meshes.delete(k); }
  for (const [id, m] of F.marks) if (!near.some((e) => e.id === id)) { dropMark(m); F.marks.delete(id); }
  near.forEach((e, i) => mark(e, d.ground[i], no).catch(() => null));
  look();
  d.patches.sort((a, b) => a.dist - b.dist);
  let left = d.patches.length;
  const queue = [...d.patches];
  const worker = async () => {
    while (queue.length && no === F.no && F.open) {
      const p = queue.shift();
      await patch(p, d.version, no).catch(() => null);
      left -= 1;
      if (no === F.no) $("#rt-status").textContent = `Luftbilder werden geladen, noch ${left} Texturen …`;
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);
  if (no === F.no) $("#rt-status").classList.add("hidden");
}
function drop(m) { F.land.remove(m); m.geometry.dispose(); m.material.map?.dispose(); m.material.dispose(); }

// ------------------------------------------------------------------ Landmarken: erzeugte und importierte, dazu die angekreuzten Vorschläge
async function landmarks() {
  try {
    const d = await window.AB_api("/api/landmarks", {});
    const all = [...d.built.flatMap((b) => b.items), ...d.items.filter((x) => x.status === "importiert" || LM.on.has(x.id))];
    F.list = [...new Map(all.map((x) => [x.id, x])).values()];
  } catch (_) { F.list = []; }
}
async function mark(e, ground, no) {
  let g = F.marks.get(e.id);
  if (!g) {
    const d = await window.AB_api("/api/landmarks_mesh", { id: e.id, plain: true });
    const map = await new THREE.TextureLoader().loadAsync(d.texture);
    if (no !== F.no || F.marks.has(e.id)) { map.dispose(); return; }
    map.colorSpace = THREE.SRGBColorSpace; map.wrapS = THREE.RepeatWrapping;
    g = new THREE.Group();
    const model = new THREE.Mesh(geometry(d.mesh), new THREE.MeshStandardMaterial({ map, roughness: .85, side: THREE.DoubleSide }));
    model.rotation.y = -(d.heading || 0) * Math.PI / 180;
    g.add(model, tag(e.name, d.height));
    F.marks.set(e.id, g); F.scene.add(g);
  }
  const [x, z] = local(e.lat, e.lon);
  g.position.set(x, ground, z);
}
function tag(text, height) {
  const c = document.createElement("canvas"), x = c.getContext("2d"), font = "600 30px system-ui, sans-serif";
  x.font = font;
  c.width = Math.ceil(x.measureText(text).width) + 28; c.height = 46;
  x.fillStyle = "rgba(15,17,21,.8)"; x.fillRect(0, 0, c.width, c.height);
  x.fillStyle = "#ffd9a3"; x.font = font; x.textBaseline = "middle"; x.fillText(text, 14, 24);
  const map = new THREE.CanvasTexture(c);
  map.colorSpace = THREE.SRGBColorSpace;
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map, sizeAttenuation: false, depthTest: false, fog: false }));
  s.scale.set(.022 * c.width / c.height, .022, 1);
  s.center.set(.5, -.6); s.position.y = height;
  return s;
}
function dropMark(g) {
  F.scene.remove(g);
  g.traverse((o) => { if (o.isMesh) o.geometry.dispose(); o.material?.map?.dispose(); o.material?.dispose(); });
}

async function patch(p, version, no) {
  const key = `${p.zl}/${p.x}/${p.y}`, have = F.meshes.get(key);
  if (have && have.userData.px >= p.px) return;
  const q = new URLSearchParams({ z: p.zl, x: p.x, y: p.y, px: p.px, v: version, t: window.AB_TOKEN });
  const tex = await window.AB_pictureSlot(() => new THREE.TextureLoader().loadAsync(`/api/route/texture?${q}`));
  if (no !== F.no) { tex.dispose(); return; }
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = F.renderer.capabilities.getMaxAnisotropy();
  const n = p.n, pos = new Float32Array(n * n * 3), uv = new Float32Array(n * n * 2), idx = [];
  for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) {
    const k = i * n + j;
    pos.set([p.xs[j], p.h[k], p.zs[i]], k * 3);
    uv.set([j / (n - 1), 1 - i / (n - 1)], k * 2);
    if (i + 1 < n && j + 1 < n) idx.push(k, k + n, k + 1, k + 1, k + n, k + n + 1);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
  g.setIndex(idx);
  const m = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ map: tex, transparent: true }));   // die Luftbilder enthalten schon Licht und Schatten
  m.userData.px = p.px;
  if (F.meshes.has(key)) drop(F.meshes.get(key));
  F.meshes.set(key, m); F.land.add(m);
}

function look() {
  if (!F.origin) return;
  const a = along(F.dist), b = along(Math.min(total(), F.dist + .4)), c = along(Math.max(0, F.dist - .4));
  const [x, z] = local(a.lat, a.lon), [bx, bz] = local(b.lat, b.lon), [cx, cz] = local(c.lat, c.lon);
  let dx = bx - cx, dz = bz - cz;
  const len = Math.hypot(dx, dz) || 1;
  dx /= len; dz /= len;
  if (len === 1) { dx = 0; dz = -1; }
  const h = Math.max(a.alt, a.ground + 300) * FT;
  F.camera.position.set(x, h, z);
  F.controls.target.set(x + dx * 1500, h - 260, z + dz * 1500);
  F.controls.update();
  F.sea.position.x = x; F.sea.position.z = z;
  $("#rt-pos").value = total() ? F.dist / total() * 1000 : 0;
  $("#rt-where").textContent = `${F.dist.toFixed(1).replace(".", ",")} NM, ${Math.round(Math.max(a.alt, a.ground + 300) / 50) * 50} ft, Detailstufe ${a.zl}`;
  const m = Math.PI * 6371008.8 / 180;
  if (F.at && Math.hypot((a.lon - F.at.lon) * m * Math.cos(a.lat * Math.PI / 180), (a.lat - F.at.lat) * m) > STEP_M) load(a);
}
function loop(t) {
  F.raf = requestAnimationFrame(loop);
  if (F.play) {
    if (F.last) F.dist = Math.min(total(), F.dist + (t - F.last) / 1000 * 120 / 3600 * 4);   // 120 Knoten, vierfach
    F.last = t;
    if (F.dist >= total()) { F.play = false; label(); }
    look();
  }
  showFrame(F, F.play);
}
async function open(plan) {
  if (!F.renderer) init();
  if (F.plan !== plan) { for (const m of F.meshes.values()) drop(m); F.meshes.clear(); F.origin = null; F.dist = 0; }
  F.plan = plan; F.open = true; F.play = false; label();
  $("#rt-root").classList.remove("hidden");
  gpuWake(F.renderer, wake);
  registerOverlay("route", { root: $("#rt-root"), suspend: park, resume: () => gpuWake(F.renderer, wake), drop: close });
  $("#rt-credit").textContent = "Luftbilder: " + [...new Set(plan.tiles.map((t) => t.credit).filter(Boolean))].join(", ");
  $("#rt-pos").disabled = $("#rt-play").disabled = plan.profile.length < 2;
  resize();
  for (const m of F.marks.values()) dropMark(m);
  F.marks.clear();
  await landmarks();
  load(along(F.dist));
  wake();
}
// Zeichnen nur, solange die Ansicht offen und zu sehen ist
function wake() {
  if (!F.open || $("#rt-root").classList.contains("hidden")) return;
  resize(); F.drawn = null;
  cancelAnimationFrame(F.raf);
  F.raf = requestAnimationFrame(loop);
}
// Beim Reiterwechsel geparkt (overlay.js): Flug anhalten, nicht zeichnen, keinen Grafikspeicher halten
function park() {
  F.play = false; label();
  cancelAnimationFrame(F.raf);
  gpuPark(F.renderer);
}
function close() {
  dropOverlay($("#rt-root"));
  F.open = false; F.play = false; F.no++;
  cancelAnimationFrame(F.raf);
  $("#rt-root").classList.add("hidden");
}
window.AB_route3d = { open, busy: () => !$("#rt-status").classList.contains("hidden"), F };
