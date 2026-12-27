/* Deepdive in 3D: eine Auswahl aus mehreren Paketen gemeinsam, oder zwei Objekte im Vergleich in zwei Fenstern mit gleicher Blickrichtung. */
import * as THREE from "./vendor/three/three.module.min.js";
import { OrbitControls } from "./vendor/three/OrbitControls.js";
import { geometry } from "./viewer.js";
import { showFrame } from "./frames.js";
import { applyRange, fitDistance, followShadow, GROUND } from "./view3d.js";

const $ = (s) => document.querySelector(s), MOST = 300, R = Math.PI * 6371008.8 / 180;
const P = { panes: [], raf: 0, no: 0, actions: null };

const post = async (path, body) => {
  const r = await serverFetch(path, { method: "POST", headers: { "X-Token": window.AB_TOKEN, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const d = await r.json();
  if (!r.ok) throw new Error(d.error);
  return d;
};

class Pane {
  constructor(host) {
    this.host = host; this.keep = []; this.maps = new Map();
    this.renderer = new THREE.WebGLRenderer({ antialias: true, logarithmicDepthBuffer: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.shadowMap.enabled = true;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    host.prepend(this.renderer.domElement);
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color("#a9bfd4");
    this.sun = new THREE.DirectionalLight("#fff4e0", 2.6);
    this.sun.castShadow = true;
    this.sun.shadow.mapSize.set(2048, 2048);
    this.sun.shadow.bias = -0.0005;
    this.sun.position.set(-0.9, 1.5, 1.1);
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(GROUND, GROUND), new THREE.MeshStandardMaterial({ color: "#66745a", roughness: 1 }));
    ground.rotation.x = -Math.PI / 2; ground.position.y = -0.4; ground.receiveShadow = true;
    this.scene.add(new THREE.HemisphereLight("#dfe9f5", "#6b705c", 1.3), this.sun, this.sun.target, ground);
    this.camera = new THREE.PerspectiveCamera(40, 1, 0.5, 1);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    applyRange(this.scene, this.camera, this.controls);
    this.controls.maxPolarAngle = Math.PI * 0.495;
  }
  resize() {
    if (!this.host.clientWidth) return;
    this.renderer.setSize(this.host.clientWidth, this.host.clientHeight, false);
    this.camera.aspect = this.host.clientWidth / this.host.clientHeight;
    this.camera.updateProjectionMatrix();
    this.drawn = null;
  }
  clear() {
    for (const m of this.keep) { this.scene.remove(m); m.geometry.dispose(); m.material.dispose(); }
    for (const t of this.maps.values()) t?.dispose();
    this.keep = []; this.maps.clear();
  }
  add(m) { this.scene.add(m); this.keep.push(m); this.drawn = null; return m; }      // drawn = null: sofort neu zeichnen
  async texture(url) {
    if (!this.maps.has(url)) {
      const t = await new Promise((ok) => { const x = new THREE.TextureLoader().load(url, () => ok(x), undefined, () => ok(null)); });
      if (t) { t.colorSpace = THREE.SRGBColorSpace; t.wrapS = THREE.RepeatWrapping; }
      this.maps.set(url, t);
    }
    return this.maps.get(url);
  }
  // Modell an seine Stelle setzen. at: Mitte der Ansicht. it nennt die Lage, d das Netz (dasselbe Modell wird nur einmal geladen)
  async place(d, it, at) {
    const box = new THREE.Box3(), mx = R * Math.cos(at.lat * Math.PI / 180);
    for (const p of [d, ...(d.more || [])]) {
      const map = p.tex ? await this.texture(`/api/tex?k=${encodeURIComponent(p.tex)}&t=${encodeURIComponent(window.AB_TOKEN)}`) : p === d && d.texture ? await this.texture(d.texture) : null;
      const m = this.add(new THREE.Mesh(geometry(p.mesh), new THREE.MeshStandardMaterial({ map, roughness: 0.8, side: THREE.DoubleSide })));
      m.position.set((it.lon - at.lon) * mx, 0, -(it.lat - at.lat) * R);
      m.rotation.y = -(it.heading || 0) * Math.PI / 180;
      m.scale.setScalar(d.scale || 1);
      m.castShadow = m.receiveShadow = true;
      m.updateMatrixWorld();
      box.expandByObject(m);
    }
    return box;
  }
  async photos(list, at) {
    const mx = R * Math.cos(at.lat * Math.PI / 180);
    for (const o of new Map(list.map((x) => [x.key, x])).values()) {
      const t = await this.texture(`/ortho/${o.key}.jpg?t=${window.AB_TOKEN}`);
      if (!t) continue;
      const [[lat0, lon0], [lat1, lon1]] = o.bounds, w = (lon1 - lon0) * mx, h = (lat1 - lat0) * R;
      const p = this.add(new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshStandardMaterial({ map: t, roughness: 1 })));
      p.rotation.x = -Math.PI / 2;
      p.position.set((lon0 - at.lon) * mx + w / 2, -0.2 + o.zoom * 0.005, -(lat0 - at.lat) * R - h / 2);
      p.receiveShadow = true;
    }
  }
  look(b) {
    if (b.isEmpty()) return;
    const c = b.getCenter(new THREE.Vector3()), size = b.getSize(new THREE.Vector3()), s = Math.max(size.x, size.y, size.z, 15);
    c.y = b.max.y * 0.4;
    const off = new THREE.Vector3(1.15, 0.7, 1.35).multiplyScalar(s);
    off.setLength(Math.max(fitDistance(b, c, off, this.camera), 20));
    this.controls.target.copy(c);
    this.camera.position.copy(c).add(off);
    this.controls.update();
    this.drawn = null;
  }
}

function status(t) { $("#p3-status").textContent = t; $("#p3-status").classList.toggle("hidden", !t); }
function init() {
  P.panes = ["#p3-a", "#p3-b"].map((s) => new Pane($(s)));
  const [a, b] = P.panes;
  let busy = false;
  for (const [from, to] of [[a, b], [b, a]]) from.controls.addEventListener("change", () => {      // beide Fenster zeigen dieselbe Blickrichtung
    if (busy || !P.pair) return;
    busy = true;
    to.camera.position.copy(from.camera.position); to.controls.target.copy(from.controls.target); to.controls.update();
    to.drawn = null;
    busy = false;
  });
  window.addEventListener("resize", () => P.panes.forEach((p) => p.resize()));
  $("#p3-close").addEventListener("click", close);
  $("#p3-prev").addEventListener("click", () => P.actions?.step(-1));
  $("#p3-next").addEventListener("click", () => P.actions?.step(1));
  for (const x of document.querySelectorAll("#p3-view [data-p3]")) x.addEventListener("click", () => P.actions?.act(x.dataset.p3, x.closest("[data-side]").dataset.side));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#p3-view").classList.contains("hidden")) close(); });
}
function loop() {
  P.raf = requestAnimationFrame(loop);
  for (const p of P.pair ? P.panes : P.panes.slice(0, 1)) { const moved = p.controls.update(); followShadow(p.sun, p.camera, p.controls, 40); showFrame(p, moved); }
}
function park() { cancelAnimationFrame(P.raf); P.raf = 0; P.panes.forEach((p) => gpuPark(p.renderer)); }
function wake() {
  P.panes.forEach((p) => gpuWake(p.renderer, () => { p.resize(); if (!P.raf && !$("#p3-view").classList.contains("hidden")) loop(); }));
}
function close() {
  P.no++; dropOverlay($("#p3-view")); $("#p3-view").classList.add("hidden");
  park(); P.panes.forEach((p) => p.clear());
}
function start(pair) {
  if (!P.panes.length) init();
  P.pair = pair;
  $("#p3-view").style.top = document.querySelector(".topbar").offsetHeight + "px";
  $("#p3-view").style.bottom = document.querySelector(".logbar").offsetHeight + "px";
  $("#p3-view").classList.remove("hidden");
  $("#p3-view").classList.toggle("p3-pair", pair);
  for (const x of document.querySelectorAll("#p3-view .p3-only")) x.classList.toggle("hidden", !pair);
  P.panes.forEach((p) => { p.clear(); p.resize(); });
  wake();
  registerOverlay("tools", { root: $("#p3-view"), suspend: park, resume: wake, drop: close });
  return ++P.no;
}
const mesh = (it) => (it.own ? post("/api/landmarks_mesh", { id: it.id }) : post("/api/packs_mesh", { source: it.source, key: it.id }));
const de = (v) => Number(v).toLocaleString("de-DE");

/* items: [{ source, own, id, path, name, lat, lon, heading }] */
async function show(items) {
  const no = start(false), pane = P.panes[0], list = items.slice(0, MOST);
  const at = { lat: list.reduce((s, x) => s + x.lat, 0) / list.length, lon: list.reduce((s, x) => s + x.lon, 0) / list.length };
  $("#p3-title").textContent = items.length === 1 ? items[0].name : `${items.length} Objekte`;
  $("#p3-info").textContent = "";
  const known = new Map(), all = new THREE.Box3(), photos = [];
  let done = 0, failed = 0;
  for (const it of list) {
    status(`Modell ${++done} von ${list.length} wird geladen …`);
    const k = !it.own && /\.(obj|agp)$/i.test(it.path || "") ? `${it.source}|${it.path}` : `${it.source}|${it.id}`;
    try {
      if (!known.has(k)) known.set(k, await mesh(it));
      if (no !== P.no) return;
      const d = known.get(k);
      if (done === 1 || done % 25 === 0) photos.push(...d.ortho);
      all.union(await pane.place(d, it, at));
      if (no !== P.no) return;
      if (done === 1) pane.look(all);
    } catch (e) { failed++; if (no !== P.no) return; }
  }
  pane.look(all);
  $("#p3-info").textContent = [items.length > MOST && `gezeigt werden die ersten ${MOST}`, failed && `${failed} ohne Vorschau`].filter(Boolean).join(" · ");
  status(failed === list.length ? "Keines der Modelle lässt sich anzeigen." : "Luftbild wird geladen …");
  await pane.photos(photos, at);
  if (no === P.no && failed < list.length) status("");
}

/* a, b wie bei show(), dazu title (Paket). actions: { step(±1), act("off" | "delete", "a" | "b"), state(seite), count } */
async function compare(a, b, actions) {
  const no = start(true);
  P.actions = actions;
  $("#p3-title").textContent = `Vergleich: ${a.name}`;
  $("#p3-info").textContent = actions.info;
  for (const x of ["#p3-prev", "#p3-next"]) $(x).classList.toggle("hidden", actions.count < 2);
  status("Modelle werden geladen …");
  const at = { lat: (a.lat + b.lat) / 2, lon: (a.lon + b.lon) / 2 }, both = new THREE.Box3(), photos = [];
  await Promise.all([a, b].map(async (it, n) => {
    const side = n ? "b" : "a", head = $(`#p3-head-${side}`);
    head.textContent = `${it.title}: ${it.name}`;
    try {
      const d = await mesh(it);
      if (no !== P.no) return;
      photos.push(...d.ortho);
      const box = await P.panes[n].place(d, it, at);
      both.union(box);
      if (no === P.no) head.textContent += ` (${de(Math.round(box.max.y - box.min.y))} m hoch, ${de(d.triangles)} Dreiecke)`;
    } catch (e) { if (no === P.no) head.textContent += `: ${e.message}`; }
  }));
  if (no !== P.no) return;
  marks();
  P.panes[0].look(both);
  status("Luftbild wird geladen …");
  await Promise.all(P.panes.map((p) => p.photos(photos, at)));
  if (no === P.no) status("");
}
// Vorgemerktes steht am Kopf des Fensters
function marks() {
  for (const side of ["a", "b"]) {
    const s = P.actions.state(side), box = document.querySelector(`#p3-view [data-side="${side}"]`);
    box.querySelector(".p3-state").textContent = s.text;
    for (const x of box.querySelectorAll("[data-p3]")) { x.disabled = !s.edit; x.setAttribute("aria-pressed", s.what === x.dataset.p3); x.classList.toggle("active", s.what === x.dataset.p3); }
  }
}
window.AB_packs3d = { show, compare, marks, close };
