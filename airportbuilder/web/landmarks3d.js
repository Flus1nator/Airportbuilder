/* 3D-Vorschau einer Landmarke auf dem Luftbild. Gezeigt wird das Netz, das auch in die OBJ-Datei geschrieben wird. */
import * as THREE from "./vendor/three/three.module.min.js";
import { OrbitControls } from "./vendor/three/OrbitControls.js";
import { geometry } from "./viewer.js";
import { showFrame } from "./frames.js";
import { applyRange, fitDistance, followShadow, GROUND } from "./view3d.js";

const $ = (s) => document.querySelector(s);
const W = { id: null, raf: 0, no: 0, keep: [] };

function init() {
  const host = $("#lm-canvas");
  W.renderer = new THREE.WebGLRenderer({ antialias: true, logarithmicDepthBuffer: true });
  W.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  W.renderer.shadowMap.enabled = true;
  W.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  W.renderer.toneMapping = THREE.ACESFilmicToneMapping;
  host.prepend(W.renderer.domElement);
  W.scene = new THREE.Scene();
  W.scene.background = new THREE.Color("#a9bfd4");
  W.scene.add(new THREE.HemisphereLight("#dfe9f5", "#6b705c", 1.3));
  W.sun = new THREE.DirectionalLight("#fff4e0", 2.6);
  W.sun.castShadow = true;
  W.sun.shadow.mapSize.set(4096, 4096);
  W.sun.shadow.bias = -0.0005;
  W.sun.position.set(-0.9, 1.5, 1.1);
  Object.assign(W.sun.shadow.camera, { near: 1, far: 500 });
  W.scene.add(W.sun, W.sun.target);
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(GROUND, GROUND), new THREE.MeshStandardMaterial({ color: "#66745a", roughness: 1 }));
  ground.rotation.x = -Math.PI / 2; ground.position.y = -0.4; ground.receiveShadow = true;
  W.scene.add(ground);
  W.camera = new THREE.PerspectiveCamera(40, 1, 0.5, 1);             // Sichtweite und Nebel setzt applyRange
  W.controls = new OrbitControls(W.camera, W.renderer.domElement);
  applyRange(W.scene, W.camera, W.controls);
  W.controls.enableDamping = true;
  W.controls.maxPolarAngle = Math.PI * 0.495;
  window.addEventListener("resize", resize);
  $("#lm-close").addEventListener("click", close);
  $("#lm-v-change").addEventListener("click", () => { const id = W.id; close(); window.lmEdit(id, "3d"); });
  $("#lm-v-photos").addEventListener("click", () => { const id = W.id; close(); window.lmFromPhotos(id, "3d"); });
  $("#lm-prev").addEventListener("click", () => step(-1));
  $("#lm-next").addEventListener("click", () => step(1));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#lm-viewer").classList.contains("hidden")) close(); });
}
function resize() {
  const h = $("#lm-canvas");
  if (!h.clientWidth) return;
  W.renderer.setSize(h.clientWidth, h.clientHeight, false);
  W.camera.aspect = h.clientWidth / h.clientHeight;
  W.camera.updateProjectionMatrix();
}
function loop() {
  W.raf = requestAnimationFrame(loop);
  const moved = W.controls.update();
  followShadow(W.sun, W.camera, W.controls, 40);
  showFrame(W, moved);
}
function close() { dropOverlay($("#lm-viewer")); $("#lm-viewer").classList.add("hidden"); cancelAnimationFrame(W.raf); W.raf = 0; W.no++; }
// Beim Reiterwechsel geparkt (overlay.js): nicht zeichnen und keinen Grafikspeicher halten
function park() { cancelAnimationFrame(W.raf); W.raf = 0; gpuPark(W.renderer); }
function wake() {
  gpuWake(W.renderer, () => {
    if ($("#lm-viewer").classList.contains("hidden")) return;
    resize(); W.drawn = null;
    if (!W.raf) loop();
  });
}
function step(d) {
  const ids = [...document.querySelectorAll("#lm-made li[data-id]")].map((x) => x.dataset.id).filter((x, i, a) => a.indexOf(x) === i);
  if (ids.length) window.lmView(ids[(ids.indexOf(W.id) + d + ids.length) % ids.length]);
}
function status(t) { $("#lm-status").textContent = t; $("#lm-status").classList.toggle("hidden", !t); }
const texture = (url) => new Promise((ok) => {
  const t = new THREE.TextureLoader().load(url, () => ok(t), undefined, () => ok(null));
  t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = THREE.RepeatWrapping;
  t.anisotropy = W.renderer.capabilities.getMaxAnisotropy();
});
function add(mesh) { W.scene.add(mesh); W.keep.push(mesh); return mesh; }
function clear() {
  for (const m of W.keep) { W.scene.remove(m); m.geometry.dispose(); m.material.map?.dispose(); m.material.dispose(); }
  W.keep = [];
}

const post = async (path, body) => {
  const r = await serverFetch(path, { method: "POST", headers: { "X-Token": window.AB_TOKEN, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const d = await r.json();
  if (!r.ok) throw new Error(d.error);
  return d;
};
const de = (v) => Number(v).toLocaleString("de-DE");

// Eine Landmarke oder eine Gruppe. Bei Gruppen stehen die Modelle in ihren wirklichen Abständen.
// ext: {title, source} für ein Objekt aus einem fremden Paket (Reiter „Tools“).
async function open(id, ext) {
  if (!W.renderer) init();
  W.id = id;
  const no = ++W.no, group = lmGroup(id);
  $("#lm-viewer").style.top = document.querySelector(".topbar").offsetHeight + "px";
  $("#lm-viewer").style.bottom = document.querySelector(".logbar").offsetHeight + "px";
  $("#lm-viewer").classList.remove("hidden");
  resize(); wake();
  registerOverlay(NAV.area === "tools" ? "tools" : "landmarks", { root: $("#lm-viewer"), suspend: park, resume: wake, drop: close });
  // Schlägt das Laden fehl, darf nicht die vorige Landmarke unter den Knöpfen stehen bleiben
  clear();
  const foreign = !group && lmItem(id)?.foreign;
  for (const b of ["#lm-v-change", "#lm-v-photos", "#lm-prev", "#lm-next"]) $(b).classList.toggle("hidden", !!ext);
  $("#lm-title").textContent = group?.name || ext?.title || lmItem(id)?.name || "";
  $("#lm-info").textContent = "";
  $("#lm-v-photos").disabled = !!(group || foreign);
  $("#lm-v-change").textContent = group ? "Gruppe ändern" : foreign ? "Durch eigenes Modell ersetzen" : "Landmarke ändern";
  status("Modell wird erzeugt …");
  const found = [], failed = [];
  for (const m of group ? group.members : [id]) {
    if (group) status(`Modell ${found.length + failed.length + 1} von ${group.members.length} wird erzeugt …`);
    try { found.push(await (ext ? post("/api/packs_mesh", { source: ext.source, key: id }) : post("/api/landmarks_mesh", { id: m }))); } catch (e) { failed.push(e.message); }
    if (no !== W.no) return;
  }
  if (!found.length) { status("Fehler: " + failed[0]); return; }
  const lat = found.reduce((s, d) => s + d.lat, 0) / found.length, lon = found.reduce((s, d) => s + d.lon, 0) / found.length;
  const my = Math.PI * 6371008.8 / 180, mx = my * Math.cos(lat * Math.PI / 180);
  const pieces = found.flatMap((d) => [d, ...(d.more || [])].map((p) => ({ d, p })));
  const maps = await Promise.all(pieces.map(({ d, p }) => (p.tex ? texture(`/api/tex?k=${encodeURIComponent(p.tex)}&t=${encodeURIComponent(window.AB_TOKEN)}`) : p === d && d.texture ? texture(d.texture) : null)));
  if (no !== W.no) return;
  const b = new THREE.Box3();
  pieces.forEach(({ d, p }, i) => {
    const model = add(new THREE.Mesh(geometry(p.mesh), new THREE.MeshStandardMaterial({ map: maps[i], roughness: 0.8, side: THREE.DoubleSide })));
    model.position.set((d.lon - lon) * mx, 0, -(d.lat - lat) * my);
    model.rotation.y = -(d.heading || 0) * Math.PI / 180;
    model.scale.setScalar(d.scale || 1);
    model.castShadow = model.receiveShadow = true;
    model.updateMatrixWorld();
    b.expandByObject(model);
  });
  const first = found[0], count = de(found.reduce((s, d) => s + d.triangles, 0));
  $("#lm-title").textContent = group ? group.name : first.name;
  $("#lm-info").textContent = (group ? [`${found.length} Landmarken`, `${count} Dreiecke`, failed.length && `${failed.length} ohne Vorschau`]
    : [`${de(first.height)} m hoch`, `${count} Dreiecke`, first.source && `Daten: ${first.source}`, first.note]).filter(Boolean).join(" · ");
  const c = b.getCenter(new THREE.Vector3()), size = b.getSize(new THREE.Vector3());
  const s = Math.max(size.x, size.y, size.z, 15);
  c.y = b.max.y * 0.48;
  W.controls.target.copy(c);
  const k = size.y < s * 0.3 ? 0.55 : 1;       // flache Anlagen näher heran
  const off = new THREE.Vector3(1.15, 0.6, 1.35).multiplyScalar(s * k);
  if (s > 1000) off.setLength(Math.max(off.length(), fitDistance(b, c, off, W.camera)));   // große Anlagen ganz ins Bild
  W.camera.position.copy(c).add(off);
  const ortho = [...new Map(found.flatMap((d) => d.ortho).map((o) => [o.key, o])).values()];
  status(ortho.length ? "Luftbild wird geladen …" : "");
  await Promise.all(ortho.map(async (o) => {
    const t = await texture(`/ortho/${o.key}.jpg?t=${window.AB_TOKEN}`);
    if (!t || no !== W.no) return;
    const [[lat0, lon0], [lat1, lon1]] = o.bounds;
    const x0 = (lon0 - lon) * mx, x1 = (lon1 - lon) * mx, z0 = -(lat1 - lat) * my, z1 = -(lat0 - lat) * my;
    const p = add(new THREE.Mesh(new THREE.PlaneGeometry(x1 - x0, z1 - z0), new THREE.MeshStandardMaterial({ map: t, roughness: 1 })));
    p.rotation.x = -Math.PI / 2;
    p.position.set((x0 + x1) / 2, -0.2 + o.zoom * 0.005, (z0 + z1) / 2);
    p.receiveShadow = true;
  }));
  if (no === W.no) status("");
}
window.AB_landmark3d = open;

