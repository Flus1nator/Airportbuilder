/* Airportbuilder – 3D-Vorschau (three.js). Zeigt das Projekt so, wie X-Plane es bauen würde:
   Facades als echte X-Plane-Geometrie, Objekte (Tower, Bibliotheksobjekte, importierte Modelle)
   als OBJ8 mit ihren Texturen, darunter die Ortho4XP-Luftbilder. */
import * as THREE from "./vendor/three/three.module.min.js";
import { OrbitControls } from "./vendor/three/OrbitControls.js";
import { showFrame } from "./frames.js";
import { applyRange, fitDistance, followShadow } from "./view3d.js";
import { drawField, drawTrees, markField, pickField, updateField } from "./airfield3d.js";

const $ = (s) => document.querySelector(s);
const V = {
  renderer: null, scene: null, camera: null, controls: null, groups: {}, ctx: null,
  loadNo: 0, fieldNo: 0, treeNo: 0, waiting: new Set(), field: null, moving: false, texCache: new Map(), meshCache: new Map(), pickables: [], selected: null, raf: 0, origin: null,
};

function status(t) { $("#v-status").textContent = t || ""; $("#v-status").classList.toggle("hidden", !t); }

function init() {
  const host = $("#v-canvas");
  V.renderer = new THREE.WebGLRenderer({ antialias: true, logarithmicDepthBuffer: true });
  V.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  V.renderer.shadowMap.enabled = true;
  V.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  V.renderer.outputColorSpace = THREE.SRGBColorSpace;
  V.renderer.toneMapping = THREE.ACESFilmicToneMapping;
  host.appendChild(V.renderer.domElement);
  V.scene = new THREE.Scene();
  V.scene.background = new THREE.Color("#9fb7cf");
  V.camera = new THREE.PerspectiveCamera(45, 1, 0.5, 1);             // Sichtweite und Nebel setzt applyRange
  V.controls = new OrbitControls(V.camera, V.renderer.domElement);
  applyRange(V.scene, V.camera, V.controls);
  V.controls.enableDamping = true;
  V.controls.maxPolarAngle = Math.PI * 0.495;
  V.controls.screenSpacePanning = false;
  const hemi = new THREE.HemisphereLight("#dfe9f5", "#5b6450", 1.1);
  V.scene.add(hemi);
  const sun = new THREE.DirectionalLight("#fff4e0", 2.2);
  sun.position.set(-400, 700, 300);
  sun.castShadow = true;
  sun.shadow.mapSize.set(4096, 4096);
  Object.assign(sun.shadow.camera, { near: 10, far: 3000 });          // Ausschnitt: followShadow
  sun.shadow.bias = -0.0004;
  V.scene.add(sun); V.sun = sun;
  for (const k of ["ground", "base", "generated", "imports", "library", "lines", "lights", "signs", "trees", "surface", "mark"]) {
    V.groups[k] = new THREE.Group(); V.scene.add(V.groups[k]);
  }
  window.addEventListener("resize", resize);
  let down = null;
  V.renderer.domElement.addEventListener("pointerdown", (e) => { down = [e.clientX, e.clientY]; });
  V.renderer.domElement.addEventListener("pointerup", (e) => {
    if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 4 && e.button === 0) pick(e);
    down = null;
  });
  const vis = (id, g) => $(id).addEventListener("change", (e) => { V.groups[g].visible = e.target.checked; });
  vis("#v-ortho", "ground"); vis("#v-base", "base"); vis("#v-generated", "generated"); vis("#v-imports", "imports"); vis("#v-library", "library");
  for (const k of ["lines", "lights", "signs", "trees", "surface"]) vis("#v-" + k, k);
  $("#v-radius").addEventListener("change", (e) => { window.AB_trees.radius(Number(e.target.value)); loadTrees(); });
  $("#vf-save").addEventListener("click", saveField);
  $("#vf-move").addEventListener("click", () => { V.moving = !V.moving; $("#vf-move").classList.toggle("active", V.moving); status(V.moving ? "Klick auf den Boden setzt die neue Stelle. Esc bricht ab." : ""); });
  $("#vf-remove").addEventListener("click", () => { window.AB_field.remove(V.field.item); loadField(); });
  $("#v-close").addEventListener("click", close);
  $("#v-all").addEventListener("click", showAll);
  $("#v-reload").addEventListener("click", () => V.ctx && load(V.ctx, true));
  $("#v-info-edit").addEventListener("click", () => {
    if (!V.selected) return;
    const d = V.selected.userData;
    if (d.base) return swap({ action: "alt", key: d.base.key }, true);   // das Original selbst ist nicht bearbeitbar
    close();
    window.AB_select && window.AB_select(d.id);
  });
  $("#v-info-swap").addEventListener("click", () => {
    if (!V.selected) return;
    const d = V.selected.userData;
    swap(d.base ? { action: "alt", key: d.base.key } : { action: "original", building_id: d.id });
  });
  $("#v-info-remove").addEventListener("click", () => {
    if (V.selected?.userData.base) swap({ action: "removed", key: V.selected.userData.base.key });
  });
  for (const [btn, action] of [["copy", "AB_copy"], ["store", "AB_store"], ["texture", "AB_texture"]]) {
    $(`#v-info-${btn}`).addEventListener("click", () => {
      const target = V.selected && targetOf(V.selected.userData);
      if (target) window[action](target, V.hit);
    });
  }
  $("#v-all-alt").addEventListener("click", () => swap({ action: "all_alt" }));
  $("#v-all-orig").addEventListener("click", () => swap({ action: "all_original" }));
  $("#v-restore").addEventListener("click", () => swap({ action: "restore_removed" }));
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || $("#viewer").classList.contains("hidden") || !$("#texedit").classList.contains("hidden")) return;
    if (V.moving) { stopMoving(); return status(""); }
    close();
  });
}

// Welches Gebäude ist gemeint? (Angabe für Kopieren, Bibliothek und Textur-Editor)
function targetOf(d) {
  if (d.base) return d.base.building ? { base: d.base.key } : null;
  const m = /^imp:([A-Za-z0-9_]+):o:(\d+)$/.exec(d.id || "");
  if (m) return { import: m[1], index: Number(m[2]) };
  return /^imp:/.test(d.id || "") ? null : { building: d.id };
}

// Gebäude austauschen und die Szene an Ort und Stelle neu aufbauen
async function swap(args, thenEdit = false) {
  if (V.busy) return;
  V.busy = true;
  status("Wird ausgetauscht …");
  try {
    const d = await window.AB_baseChoice(args);
    if (thenEdit) { close(); window.AB_select(d.select); return; }
    V.ctx.focus = null; V.ctx.selected = d.select;
    await load(V.ctx, true);
  } catch (err) { status("Fehler: " + err.message); }
  finally { V.busy = false; }
}

function resize() {
  const host = $("#v-canvas");
  const w = host.clientWidth || 800, h = host.clientHeight || 600;
  V.renderer.setSize(w, h, false);
  V.camera.aspect = w / h; V.camera.updateProjectionMatrix();
}

function loop() {
  V.raf = requestAnimationFrame(loop);
  const moved = V.controls.update();
  followShadow(V.sun, V.camera, V.controls);
  updateField(V.groups.lines, V.camera, V.controls.target);
  showFrame(V, moved);
}

function close() {
  dropOverlay($("#viewer"));
  $("#viewer").classList.add("hidden");
  cancelAnimationFrame(V.raf); V.raf = 0;
  V.loadNo++; V.fieldNo++; V.treeNo++;              // laufende Antworten gelten nicht mehr
  for (const stop of [...V.waiting]) stop();        // sonst fragt die geschlossene Vorschau nach Modellen, die es vielleicht nicht mehr gibt
}
// Beim Reiterwechsel geparkt (overlay.js): nicht zeichnen und keinen Grafikspeicher halten
function park() { cancelAnimationFrame(V.raf); V.raf = 0; gpuPark(V.renderer); }
function wake() {
  gpuWake(V.renderer, () => {
    if ($("#viewer").classList.contains("hidden")) return;
    resize(); V.drawn = null;
    if (!V.raf) loop();
  });
}

// ------------------------------------------------------------------ Daten
function url(path, params) {
  const q = new URLSearchParams({ ...params, t: window.AB_TOKEN });
  return `${path}?${q}`;
}
function texture(key) {
  if (!key) return null;
  let t = V.texCache.get(key);
  if (!t) {
    t = new THREE.Texture();
    t.userData.key = key;
    t.colorSpace = THREE.SRGBColorSpace;
    t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.anisotropy = V.renderer ? V.renderer.capabilities.getMaxAnisotropy() : 4;
    V.texCache.set(key, t);
  }
  if (!$("#viewer").classList.contains("hidden")) fetchTexture(t);
  return t;
}
/* Bild einer Textur holen, falls es noch fehlt. Das Versprechen endet auch bei Fehler und Abbruch */
function fetchTexture(t) {
  const u = t.userData;
  if (u.done || u.ready) return u.ready;
  const img = new Image();
  u.ready = new Promise((resolve) => {
    const end = (done) => { V.waiting.delete(stop); img.onload = img.onerror = null; u.done = done; if (!done) u.ready = null; resolve(); };
    const stop = () => { end(false); img.src = ""; };
    V.waiting.add(stop);
    img.onload = () => { t.image = img; t.needsUpdate = true; end(true); };
    img.onerror = () => end(true);
    img.src = url("/api/tex", { k: u.key });
  });
  return u.ready;
}
function material(texKey, color, opts = {}) {
  const map = texture(texKey);
  return new THREE.MeshStandardMaterial({ userData: { tex: texKey }, map, color: map ? "#ffffff" : (color || "#b0b8c8"),
    roughness: 0.85, metalness: 0.0, side: THREE.DoubleSide, alphaTest: map ? 0.5 : 0, ...opts });
}
// X-Plane zählt die Ecken im Uhrzeigersinn, three.js andersherum. Ohne Angleichen an die Normalen
// dreht das doppelseitige Material sie um: Dächer und Bäume wären dann von oben schwarz.
function matchWinding(m) {
  const { pos: p, nrm: n, idx } = m, out = idx.slice();
  for (let i = 0; i + 2 < idx.length; i += 3) {
    const a = idx[i] * 3, b = idx[i + 1] * 3, c = idx[i + 2] * 3;
    const ux = p[b] - p[a], uy = p[b + 1] - p[a + 1], uz = p[b + 2] - p[a + 2];
    const vx = p[c] - p[a], vy = p[c + 1] - p[a + 1], vz = p[c + 2] - p[a + 2];
    const dot = (uy * vz - uz * vy) * (n[a] + n[b] + n[c]) + (uz * vx - ux * vz) * (n[a + 1] + n[b + 1] + n[c + 1])
      + (ux * vy - uy * vx) * (n[a + 2] + n[b + 2] + n[c + 2]);
    if (dot < 0) { out[i + 1] = idx[i + 2]; out[i + 2] = idx[i + 1]; }
  }
  return out;
}
export function geometry(m) {
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(m.pos, 3));
  if (m.uv && m.uv.length) g.setAttribute("uv", new THREE.Float32BufferAttribute(m.uv, 2));
  if (m.nrm && m.nrm.length === m.pos.length) g.setAttribute("normal", new THREE.Float32BufferAttribute(m.nrm, 3));
  const n = m.pos.length / 3;
  const idx = m.nrm && m.nrm.length === m.pos.length ? matchWinding(m) : m.idx;
  g.setIndex(n > 65535 ? new THREE.Uint32BufferAttribute(idx, 1) : new THREE.Uint16BufferAttribute(idx, 1));
  if (!(m.nrm && m.nrm.length === m.pos.length)) g.computeVertexNormals();
  g.computeBoundingSphere();
  return g;
}
async function objMesh(ref) {
  if (!V.meshCache.has(ref)) {
    V.meshCache.set(ref, (async () => {
      const r = await serverFetch(url("/api/mesh", { ref }), { headers: { "X-Token": window.AB_TOKEN } });
      if (!r.ok) return null;
      const d = await r.json().catch(() => null);
      if (!d) return null;
      if (!d.idx || !d.idx.length) return { empty: true };      // z. B. reine Lichter: nichts zu zeichnen
      return { geo: geometry(d), mat: material(d.tex, "#c9ccd2") };
    })());
  }
  const r = await V.meshCache.get(ref);
  if (r?.mat) texture(r.mat.userData.tex);          // war das Laden beim Schließen abgebrochen, geht es hier weiter
  return r;
}

function clear(group) {
  for (const c of [...group.children]) {
    group.remove(c);
    c.traverse((o) => { if (o.geometry && !o.userData.shared) o.geometry.dispose(); if (o.isInstancedMesh) o.dispose(); });
  }
}

// ------------------------------------------------------------------ Rollfeld und Bäume
async function loadField() {
  selectField(null);
  const no = ++V.fieldNo;
  try {
    const f = await window.AB_api("/api/field", { icao: V.ctx.project.icao, edits: V.ctx.project.layout_edits });
    if (no !== V.fieldNo) return;
    V.origin = V.origin || f.origin; V.fieldData = f;
    for (const k of ["lines", "lights", "signs"]) clear(V.groups[k]);
    drawField(V.groups, f);
    V.drawn = null;
  } catch (err) { status("Fehler: Rollfeld: " + err.message); }
}

async function loadTrees() {
  const no = ++V.treeNo;
  const box = $("#v-tree-info");
  box.textContent = "Bäume werden gelesen …";
  try {
    const d = await window.AB_api("/api/trees", { project: V.ctx.project });
    if (no !== V.treeNo) return;
    for (const k of ["trees", "surface"]) clear(V.groups[k]);
    drawTrees(V.groups, d);
    V.drawn = null;
    const n = d.count.toLocaleString("de");
    box.textContent = !d.count ? "Im Umkreis stehen keine Bäume."
      : `${n} Bäume${d.thinned ? " (weiter weg ausgedünnt)" : ""}. ${d.over ? `${d.over.toLocaleString("de")} rote ragen in eine Anflugfläche.` : "Keiner ragt in eine Anflugfläche."}`;
    box.title = "Gerechnet mit ebenem Gelände auf Höhe der Schwelle. Wo genau ein Baum steht, entscheidet X-Plane selbst.";
  } catch (err) { if (no === V.treeNo) box.textContent = "Bäume nicht lesbar: " + err.message; }
}

const FIELD_NAMES = { sign: "Schild", line: "Linie", light: "Licht", windsock: "Windsack", beacon: "Leuchtfeuer", runway: "Runway-Befeuerung" };
// Eingaben je Element: [Schlüssel, Beschriftung, Auswahl oder Art, Wert]
function fieldInputs(it) {
  const o = V.fieldData.options, one = (list) => (list.length > 1 ? "" : list[0] ?? 0);
  if (it.kind === "sign") return [["text", "Text", "text", it.text], ["heading", "Ausrichtung (Grad)", "number", it.heading], ["size", "Größe", o.sign_sizes, it.size]];
  if (it.kind === "line") return [["type", "Art und Farbe", o.line_types, one(it.types)], ["light", "Lichter", o.line_lights, one(it.lights)]];
  if (it.kind === "light") return [["light_type", "Art", o.light_types, it.type], ["heading", "Ausrichtung (Grad)", "number", it.heading], ["angle", "Gleitwinkel (Grad)", "number", it.angle]];
  if (it.kind === "windsock") return [["lit", "Beleuchtung", { 0: "unbeleuchtet", 1: "beleuchtet" }, it.type]];
  if (it.kind === "beacon") return [["beacon_type", "Art", o.beacon_types, it.type]];
  const rw = V.fieldData.runways[it.runway], app = /app(\d)$/.exec(it.id);
  if (!app) return [["edge_lights", "Randbefeuerung", o.edge_lights, rw.edge_lights], ["centre_lights", "Mittellinie", { 0: "aus", 1: "an" }, rw.centre_lights]];
  const e = rw.ends[app[1]], k = `end${app[1]}_`;
  return [[k + "approach_lights", `Anflugbefeuerung ${e.number}`, o.approach_lights, e.approach_lights], [k + "tdz", "Aufsetzzone", { 0: "aus", 1: "an" }, e.tdz],
    [k + "reil", "REIL", { 0: "aus", 1: "rundum", 2: "einseitig" }, e.reil]];
}

function selectField(item, point) {
  stopMoving();
  V.field = item ? { item, point } : null;
  markField(item, V.groups.mark);
  V.drawn = null;
  $("#v-field").classList.toggle("hidden", !item);
  if (!item) return;
  const plain = (item.front || []).map((p) => p.t).join(" ");
  $("#vf-title").textContent = item.kind === "sign" ? `Schild „${plain}“` : item.name && item.kind !== "line" ? item.name : FIELD_NAMES[item.kind] + (item.name ? ` „${item.name}“` : "");
  $("#vf-sub").textContent = item.edge ? "Rand einer Rollfläche. Entfernen nimmt Linie und Lichter weg, die Fläche bleibt."
    : item.kind === "line" ? [...item.types.map((t) => V.fieldData.options.line_types[t] || `Linienart ${t}`), ...item.lights.map((t) => V.fieldData.options.line_lights[t])].join(", ")
      : item.kind === "sign" ? "{@Y} Richtung, {@L} Standort, {@R} Gebot, {@@} Rückseite" : item.runway && item.kind === "light" ? `Runway ${item.runway}` : "";
  const box = $("#vf-inputs");
  box.replaceChildren(...fieldInputs(item).map(([key, label, kind, value]) => {
    const l = document.createElement("label"), i = document.createElement(typeof kind === "object" ? "select" : "input");
    l.textContent = label + " ";
    i.dataset.key = key;
    if (typeof kind === "object") {
      if (value !== "" && !(value in kind)) kind = { ...kind, [value]: `Art ${value}` };
      if (value === "") i.add(new Option("unverändert (gemischt)", ""));
      for (const [k, t] of Object.entries(kind)) i.add(new Option(t, k));
    } else { i.type = kind; if (kind === "number") i.step = "any"; }
    i.value = String(value);
    i.dataset.was = i.value;
    l.append(i);
    return l;
  }));
  if (item.kind === "sign") {
    const l = document.createElement("label"), pick = document.createElement("select");
    pick.id = "vf-preset"; l.append("Vorlage ", pick);
    window.AB_signs.fill(pick, box.querySelector("[data-key=text]"));
    box.prepend(l);
  }
  $("#vf-move").classList.toggle("hidden", item.kind === "runway" || !!item.edge);
  $("#vf-remove").classList.toggle("hidden", item.kind === "runway");
}

async function saveField() {
  const change = {};
  for (const i of $("#vf-inputs").querySelectorAll("[data-key]")) if (i.value !== i.dataset.was) change[i.dataset.key] = i.dataset.key === "text" ? i.value : Number(i.value);
  if (!Object.keys(change).length) return status("Es ist nichts geändert.");
  window.AB_field.change(V.field.item, change);
  await loadField();
  status("Geändert. Beim nächsten Erzeugen kommt es in das Paket.");
}

function stopMoving() { V.moving = false; $("#vf-move").classList.remove("active"); }

// Neue Stelle auf dem Boden: x und z in Metern zurück in Grad
async function moveField(ray) {
  const at = ray.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), new THREE.Vector3());
  if (!at) return;
  const { item, point } = V.field, my = Math.PI * 6371008.8 / 180, mx = my * Math.cos(V.origin[1] * Math.PI / 180);
  if (item.kind === "line") window.AB_field.shift(item, -(at.z - point.z) / my, (at.x - point.x) / mx);
  else window.AB_field.change(item, { lat: V.origin[1] - at.z / my, lon: V.origin[0] + at.x / mx });
  stopMoving();
  await loadField();
  status("Verschoben.");
}

function lonlatToLocal(lon, lat) {
  const [lon0, lat0] = V.origin;
  const my = Math.PI * 6371008.8 / 180, mx = my * Math.cos(lat0 * Math.PI / 180);
  return [(lon - lon0) * mx, -(lat - lat0) * my];   // x Osten, z Süden
}

function drawGround(ctx) {
  const g = V.groups.ground;
  clear(g);
  const base = new THREE.Mesh(new THREE.PlaneGeometry(20000, 20000), new THREE.MeshStandardMaterial({ color: "#5f6d4f", roughness: 1 }));
  base.rotation.x = -Math.PI / 2; base.position.y = -0.3; base.receiveShadow = true;
  g.add(base);
  for (const o of ctx.ortho || []) {
    const [[s, w], [n, e]] = o.bounds;
    const [x0, z0] = lonlatToLocal(w, n), [x1, z1] = lonlatToLocal(e, s);
    const tex = new THREE.TextureLoader().load(`/ortho/${o.key}.jpg?t=${ctx.token}`);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = V.renderer.capabilities.getMaxAnisotropy();
    const m = new THREE.Mesh(new THREE.PlaneGeometry(x1 - x0, z1 - z0),
      new THREE.MeshStandardMaterial({ map: tex, roughness: 1 }));
    m.rotation.x = -Math.PI / 2;
    m.position.set((x0 + x1) / 2, -0.1 - o.zoom * 0.001, (z0 + z1) / 2);
    m.receiveShadow = true;
    g.add(m);
  }
  if (!(ctx.ortho || []).length && ctx.layout) {
    // ohne Luftbild: Runways und Rollflächen aus dem X-Plane-Layout
    for (const f of ctx.layout.features.features) {
      const k = f.properties.kind;
      if (!["runway", "pavement"].includes(k) || f.geometry.type !== "Polygon") continue;
      const ring = f.geometry.coordinates[0].map(([lon, lat]) => lonlatToLocal(lon, lat));
      const shape = new THREE.Shape(ring.map(([x, z]) => new THREE.Vector2(x, -z)));
      const m = new THREE.Mesh(new THREE.ShapeGeometry(shape), new THREE.MeshStandardMaterial({
        color: k === "runway" ? "#3b3f45" : "#55595f", roughness: 1, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: k === "runway" ? -12 : -6 }));
      m.rotation.x = -Math.PI / 2; m.position.y = k === "runway" ? 0.02 : 0.01;
      m.receiveShadow = true;
      g.add(m);
    }
  }
}

// Objektdateien eines zusammengesetzten Modells in die Gruppe setzen
async function addParts(grp, parts) {
  let missing = 0;
  await Promise.all((parts || []).map(async (p) => {
    const res = await objMesh(p.ref);
    if (!res) { missing++; return; }
    if (res.empty) return;
    const mesh = new THREE.Mesh(res.geo, res.mat);
    mesh.userData.shared = true;
    mesh.castShadow = true; mesh.receiveShadow = true;
    mesh.position.set(p.x, p.y, p.z);
    mesh.rotation.y = -p.heading * Math.PI / 180;
    grp.add(mesh);
  }));
  return missing;
}

// Wurde das Gebäude an die Stelle eines anderen gesetzt?
const insteadOf = (id) => !!V.ctx.project.buildings.find((b) => b.id === id)?.instead?.length;

async function drawScene(sc) {
  for (const k of ["base", "generated", "imports", "library"]) clear(V.groups[k]);
  V.pickables = [];
  let missing = 0;
  const partJobs = [];
  for (const b of sc.buildings) {
    const grp = new THREE.Group();
    grp.userData = { id: b.id, label: `${b.name || b.category} · ${b.facade ? b.facade.split("/").slice(-2).join("/") : ""}`
      + (b.fallback ? " (Ersatzkörper, Facade nicht lesbar)" : ""),
      dims: b.dims, replaces: (sc.base_replaces || {})[b.id], instead: insteadOf(b.id) };
    for (const m of b.meshes) {
      const mesh = new THREE.Mesh(geometry(m), material(m.tex, b.color));
      mesh.castShadow = true; mesh.receiveShadow = true;
      grp.add(mesh);
    }
    V.groups.generated.add(grp); V.pickables.push(grp);
    partJobs.push(addParts(grp, b.parts));
  }
  const baseJobs = (sc.base || []).map(async (b) => {
    const grp = new THREE.Group();
    grp.userData = { id: b.id, base: b, label: b.name + (b.fallback ? " (Ersatzkörper, Modell nicht lesbar)" : "") };
    for (const m of b.meshes) {
      const mesh = new THREE.Mesh(geometry(m), material(m.tex, "#b8bcc4"));
      mesh.castShadow = true; mesh.receiveShadow = true;
      grp.add(mesh);
    }
    V.groups.base.add(grp); V.pickables.push(grp);
    missing += await addParts(grp, b.parts);
  });
  const jobs = sc.objects.map(async (o) => {
    let res = await objMesh(o.ref);
    if (!res) {
      missing++;
      if (o.kind === "library" || o.kind === "import") return;
      // erzeugtes Gebäude ohne Modell: Ersatzkörper, damit es sichtbar und anklickbar bleibt
      res = { geo: new THREE.BoxGeometry(8, 12, 8).translate(0, 6, 0), mat: material(null, "#b8bcc4") };
    }
    if (res.empty) return;
    const mesh = new THREE.Mesh(res.geo, res.mat);
    mesh.userData.shared = true;
    mesh.castShadow = true; mesh.receiveShadow = true;
    const grp = new THREE.Group();
    grp.add(mesh);
    grp.position.set(o.x, 0, o.z);
    grp.rotation.y = -o.heading * Math.PI / 180;
    grp.userData = { id: o.id, label: `${o.name || ""} · ${o.ref.split("/").slice(-2).join("/")}`,
      dims: o.dims, replaces: (sc.base_replaces || {})[o.id], instead: insteadOf(o.id) };
    const target = o.kind === "library" ? V.groups.library : o.kind === "import" ? V.groups.imports : V.groups.generated;
    target.add(grp); V.pickables.push(grp);
  });
  await Promise.all([...jobs, ...baseJobs]);
  for (const n of await Promise.all(partJobs)) missing += n;
  return missing;
}

function focusOn(id) {
  const obj = V.pickables.find((g) => g.userData.id === id);
  if (!obj) return false;
  const box = new THREE.Box3().setFromObject(obj);
  const c = box.getCenter(new THREE.Vector3());
  const r = Math.max(15, box.getSize(new THREE.Vector3()).length());
  V.controls.target.copy(c);
  V.camera.position.set(c.x + r * 1.2, c.y + r * 0.8, c.z + r * 1.4);
  select(obj);
  return true;
}

// Herauszoomen, bis alle Gebäude im Bild sind
function showAll() {
  const box = new THREE.Box3();
  for (const g of V.pickables) box.expandByObject(g);
  if (box.isEmpty()) return;
  const c = box.getCenter(new THREE.Vector3()), dir = new THREE.Vector3(-.45, .5, .6);
  V.controls.target.copy(c);
  V.camera.position.copy(c).addScaledVector(dir.normalize(), Math.max(60, fitDistance(box, c, dir, V.camera)));
}

function select(obj) {
  V.hit = null;
  window.AB_onSelect?.(obj ? { data: obj.userData, target: targetOf(obj.userData) } : null);
  if (V.selected) V.selected.traverse((o) => { if (o.isMesh && o.userData.orig) { o.material = o.userData.orig; delete o.userData.orig; } });
  V.selected = obj;
  $("#v-info").classList.toggle("hidden", !obj);
  if (!obj) return;
  obj.traverse((o) => {
    if (!o.isMesh) return;
    o.userData.orig = o.material;
    o.material = o.material.clone();
    o.material.emissive = new THREE.Color("#2a4a80");
  });
  const d = obj.userData, b = d.base, alt = b && b.alternatives.length ? b.alternatives : null;
  $("#v-info-text").textContent = d.label + (b ? "" : d.dims ? ` · ${d.dims}` : "");
  $("#v-info-alt").textContent = b
    ? [b.dims && `Original: ${b.dims}`, b.building && (alt ? `Alternative: ${alt.slice(0, 3).map((a) => a.text).join(" + ")}${alt.length > 3 ? ` und ${alt.length - 3} weitere` : ""}`
      : "Alternative: wird aus dem Grundriss des Originals erzeugt")].filter(Boolean).join("\n")
    : d.replaces || d.instead ? "Ersetzt das Original an dieser Stelle." : "";
  $("#v-info-swap").textContent = b ? "Alternative" : "Original";
  $("#v-info-swap").classList.toggle("hidden", !(b ? b.building : d.replaces && !d.instead));
  $("#v-info-edit").classList.toggle("hidden", !!b && !b.building);
  $("#v-info-edit").title = b ? "Tauscht das Original gegen das erzeugte Gebäude und öffnet es im Gebäude-Editor" : "";
  $("#v-info-change").classList.toggle("hidden", !targetOf(d));
  $("#v-info-remove").classList.toggle("hidden", !b);
  for (const k of ["copy", "store", "texture"]) $(`#v-info-${k}`).classList.toggle("hidden", !targetOf(d));
}

function pick(e) {
  const rect = V.renderer.domElement.getBoundingClientRect();
  const p = new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
  const ray = new THREE.Raycaster();
  ray.setFromCamera(p, V.camera);
  if (V.moving) return moveField(ray);
  const hits = ray.intersectObjects(V.pickables.filter((g) => g.parent && g.parent.visible), true);
  const f = pickField(ray, [V.groups.lines, V.groups.lights, V.groups.signs], V.camera, V.controls.target);
  if (f && (!hits.length || f.distance < hits[0].distance)) { select(null); return selectField(f.item, f.point); }
  selectField(null);
  if (!hits.length) return select(null);
  let o = hits[0].object;
  while (o && !V.pickables.includes(o)) o = o.parent;
  select(o || null);
  const hit = hits[0], tex = hit.object.userData.orig?.userData.tex;
  if (o && hit.uv && tex) V.hit = { tex, u: hit.uv.x, v: hit.uv.y };
}

function showBaseBar(sc) {
  const i = sc.base_info || {};
  $("#v-basebar").classList.toggle("hidden", !i.kind || i.kind === "none");
  const problems = (i.problems || []).length ? ` Nicht lesbar: ${i.problems.join("; ")}` : "";
  $("#v-base-text").textContent = `${i.title}: ${i.buildings} Gebäude, ${i.exchanged} ausgetauscht oder entfernt.${problems} `
    + (i.buildings ? "Gebäude anklicken und „Alternative“ wählen, um es auszutauschen." : "");
  const n = (sc.removed || []).length;
  $("#v-restore").classList.toggle("hidden", !n);
  resize();
  $("#v-restore").textContent = `Entfernte zurückholen (${n})`;
}

async function load(ctx, keepCamera = false) {
  const no = ++V.loadNo;
  if (!keepCamera) { V.origin = null; loadField(); }
  $("#v-radius").value = String(window.AB_trees.radius());
  loadTrees();
  status("Szene wird berechnet …");
  try {
    const sc = await window.AB_api("/api/scene", { project: ctx.project });
    if (no !== V.loadNo) return;
    select(null);
    showBaseBar(sc);
    V.origin = sc.origin;
    if (!keepCamera) drawGround(ctx);
    const missing = await drawScene(sc);
    if (!keepCamera) {
      V.controls.target.set(0, 0, 0);
      V.camera.position.set(-350, 300, 450);
    }
    const want = ctx.focus || ctx.selected;
    if (want && keepCamera) select(V.pickables.find((g) => g.userData.id === want) || null);
    else if (want) focusOn(want);
    const nB = sc.buildings.length, nO = sc.objects.length + (sc.base || []).length;
    status(`${nB} Facade-Gebäude, ${nO} Objekte${missing ? `, ${missing} Modelle nicht gefunden` : ""}.`);
    setTimeout(() => status(""), 6000);
  } catch (err) {
    status("Fehler: " + err.message);
  }
}

// ------------------------------------------------------------------ Vorschaubilder
const T = { renderer: null, cache: new Map(), queue: Promise.resolve() };

async function drawThumb(body) {
  const sc = await window.AB_api("/api/model_scene", body);
  const scene = new THREE.Scene(), all = new THREE.Group();
  scene.background = new THREE.Color("#9fb7cf");
  scene.add(new THREE.HemisphereLight("#dfe9f5", "#5b6450", 1.4), all);
  const sun = new THREE.DirectionalLight("#fff4e0", 2.2);
  sun.position.set(0.8, 1.2, 1); scene.add(sun);
  for (const b of sc.buildings) {
    if (b.fallback) return null;
    const grp = new THREE.Group();
    for (const m of b.meshes) grp.add(new THREE.Mesh(geometry(m), material(m.tex, b.color)));
    await addParts(grp, b.parts);
    all.add(grp);
  }
  for (const o of sc.objects) {
    const grp = new THREE.Group();
    await addParts(grp, [{ ref: o.ref, x: o.x, y: 0, z: o.z, heading: o.heading }]);
    all.add(grp);
  }
  const box = new THREE.Box3().setFromObject(all);
  if (box.isEmpty()) return null;
  const maps = new Set();
  all.traverse((o) => { if (o.material?.map) maps.add(o.material.map); });
  await Promise.all([...maps].map(async (m) => { while (!m.userData.done) await fetchTexture(m); }));      // auch bei geschlossener Vorschau
  const c = box.getCenter(new THREE.Vector3()), r = box.getSize(new THREE.Vector3()).length() / 2 || 1;
  const floor = new THREE.Mesh(new THREE.CircleGeometry(r * 30, 40), new THREE.MeshStandardMaterial({ color: "#6d7a5c", roughness: 1 }));
  floor.rotation.x = -Math.PI / 2; floor.position.set(c.x, -0.05, c.z); scene.add(floor);
  const cam = new THREE.PerspectiveCamera(30, 2, r / 50, r * 60);
  cam.position.set(c.x + r * 2.4, c.y + r * 1.4, c.z + r * 2.9); cam.lookAt(c);
  if (!T.renderer) {
    T.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    T.renderer.setSize(520, 260, false);
    T.renderer.toneMapping = THREE.ACESFilmicToneMapping;
  }
  T.renderer.render(scene, cam);
  const src = T.renderer.domElement.toDataURL("image/jpeg", 0.85);
  all.traverse((o) => { if (o.geometry && !o.userData.shared) o.geometry.dispose(); });
  floor.geometry.dispose();
  return src;
}

window.AB3D = {
  // Bild eines Modells ({path, ring, height_m} oder {library: id}); nacheinander, damit nichts ruckelt
  thumb(body, version = "") {
    const key = JSON.stringify([body, version]);
    if (!T.cache.has(key)) {
      if (T.cache.size > 150) T.cache.delete(T.cache.keys().next().value);
      const job = T.queue.then(() => drawThumb(body));
      T.queue = job.catch(() => null);
      T.cache.set(key, T.queue);
    }
    return T.cache.get(key);
  },
  // Dateien der eigenen Bibliothek haben sich geändert
  refresh(project) {
    V.meshCache.clear(); T.cache.clear();
    if (V.ctx && !$("#viewer").classList.contains("hidden")) { V.ctx.project = project; V.ctx.focus = null; load(V.ctx, true); }
  },
  // Blick aus der Nähe auf eine Stelle (Meter ab dem Bezugspunkt)
  look(x, y, z, distance = 25) {
    V.controls.target.set(x, y, z);
    V.camera.position.set(x, y + distance * .8, z + distance * .6);
    V.controls.update(); V.camera.updateMatrixWorld(); V.drawn = null;
  },
  field: () => V.fieldData,
  loading: () => V.waiting.size > 0,
  // Szene mit geändertem Projekt neu aufbauen, Kamera bleibt stehen
  reload(project, selectId) {
    if (!V.ctx) return null;
    Object.assign(V.ctx, { project, focus: null, selected: selectId });
    return load(V.ctx, true);
  },
  open(ctx) {
    if (!V.renderer) init();
    const top = document.querySelector(".topbar");
    const foot = document.querySelector(".logbar");
    $("#viewer").style.top = (top ? top.offsetHeight : 46) + "px";
    $("#viewer").style.bottom = (foot ? foot.offsetHeight : 30) + "px";
    $("#viewer").classList.remove("hidden");
    V.ctx = ctx;
    select(null);
    resize(); wake();
    registerOverlay("airport", { root: $("#viewer"), suspend: park, resume: wake, drop: close });
    load(ctx);
  },
  close,
};
