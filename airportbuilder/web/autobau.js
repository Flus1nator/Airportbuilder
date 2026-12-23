/* Gebäude automatisch aus Fotos erzeugen: Fotos hochladen, rechnen lassen, Ergebnis prüfen, speichern und einsetzen.
   Gerechnet wird im Programm (auto_api.py). Das Ergebnis ist eine Vorlage für den Editor in fotobau.js. */
import * as THREE from "./vendor/three/three.module.min.js";
import { OrbitControls } from "./vendor/three/OrbitControls.js";
import { geometry } from "./viewer.js";

const A = { recipe: null, near: [], picked: new Set(), photos: [], result: null, origin: {}, running: false, timer: 0, use: {}, choice: {}, saved: null, no: 0 };
const G = {};
const el = (id) => document.getElementById("ab-" + id);
const show = (id, on) => el(id).classList.toggle("hidden", !on);
const num = (v, d = 1) => Number(v).toLocaleString("de-DE", { maximumFractionDigits: d });
const isOpen = () => !el("root").classList.contains("hidden");

// ------------------------------------------------------------------ Gebäude und Nachbarn
const ROOFS = { flat: "Flachdach", gable: "Satteldach", shed: "Pultdach", arch: "Bogendach" };
function renderSize() {
  const b = A.recipe.bodies[0], box = el("size"), fixed = !!A.recipe.site;
  const input = (k, label, v) => `<label>${label} <input type="number" data-k="${k}" min="2" max="500" step="0.1" value="${v}"></label>`;
  box.innerHTML = (fixed ? `<p class="small">${esc(b.name || "Gebäude")}: Der Grundriss kommt von der Karte. Die Höhe wird an die Fotos angepasst.</p>`
    : "<p class='muted small'>Ohne Gebäude auf der Karte braucht das Programm die ungefähren Maße. Genauer wird es, wenn du ein Gebäude auf der Karte oder in der 3D-Vorschau auswählst.</p>")
    + `<div class="grid2">${fixed ? "" : input("l", "Breite vorne (m)", b.l) + input("w", "Tiefe (m)", b.w)}${input("h", "Höhe (m)", b.h)}
      <label>Dach <select data-k="roof">${Object.entries(ROOFS).map(([k, v]) => `<option value="${k}"${b.roof.type === k ? " selected" : ""}>${v}</option>`).join("")}</select></label></div>`
    + (A.near.length ? `<div class="small" style="margin-top:8px">Angebaute Gebäude, die auf den Fotos mit zu sehen sind und dazugehören:</div>`
      + A.near.map((n) => `<label class="check"><input type="checkbox" data-near="${esc(n.id)}"${A.picked.has(n.id) ? " checked" : ""}> ${esc(n.label)}</label>`).join("") : "");
}
el("size").addEventListener("change", (e) => {
  const b = A.recipe.bodies[0], { k, near } = e.target.dataset;
  if (near) A.picked[e.target.checked ? "add" : "delete"](near);
  else if (k === "roof") { b.roof.type = e.target.value; A.sureRoof = true; }
  else if (k) { const v = Number(e.target.value); if (v >= 2 && v <= 500) b[k] = v; else e.target.value = b[k]; }
});
function startRecipe() {
  const near = A.near.filter((n) => A.picked.has(n.id));
  return { ...A.recipe, bodies: [A.recipe.bodies[0], ...near.map((n) => n.body)], replaces: [...A.recipe.replaces, ...near.map((n) => n.id)] };
}

// ------------------------------------------------------------------ Fotos
const read = (file) => new Promise((ok, bad) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => bad(new Error("Datei nicht lesbar")); r.readAsDataURL(file); });
async function addFiles(files) {
  if (A.running) return;
  busy(true, "Fotos werden gelesen …");
  const bad = [];
  for (const f of files) {
    try {
      const p = await api("/api/photo_add", { name: f.name, data: await read(f) });
      if (!A.photos.some((x) => x.id === p.id)) A.photos.push(p);
    } catch (e) { bad.push(`${f.name}: ${e.message}`); }
  }
  busy(false);
  render();
  if (bad.length) alert(bad.join("\n"));
}
function renderPhotos() {
  const rows = Object.fromEntries((A.result?.photos || []).map((p) => [p.id, p]));
  el("photos").innerHTML = A.photos.map((p) => {
    const r = rows[p.id], on = r && (A.use[p.id] ?? r.used);
    const path = r ? `<svg viewBox="0 0 1 1" preserveAspectRatio="none"><path d="${r.lines.map((l) => "M" + l.map((q) => q.join(" ")).join("L") + "Z").join("")}"/></svg>` : "";
    return `<div class="ab-photo${r && !on ? " off" : ""}" data-id="${p.id}"><div class="ab-pic"><img src="/api/photo?id=${p.id}&t=${window.AB_TOKEN}" alt="">${path}</div>
      <div class="row wrap">${r ? `<label class="check grow"><input type="checkbox" data-use${on ? " checked" : ""}> verwenden${r.used ? "" : " (nicht sicher erkannt)"}</label>
        ${r.choices > 1 ? `<button class="btn tiny" data-next title="Eine andere mögliche Lage zeigen">Anderer Vorschlag</button>` : ""}` : `<span class="small grow">${esc(p.name)}</span>`}
        <button class="btn tiny danger" data-del title="Foto entfernen">✕</button></div></div>`;
  }).join("") || `<div class="ab-empty muted">Noch keine Fotos. Ziehe Bilder hierher oder klicke links auf „Fotos hinzufügen“.</div>`;
}
el("photos").addEventListener("click", (e) => {
  const id = e.target.closest(".ab-photo")?.dataset.id;
  if (!id || A.running) return;
  if (e.target.dataset.del !== undefined) {
    A.photos = A.photos.filter((p) => p.id !== id);
    A.result = null; render();
  }
  if (e.target.dataset.next !== undefined) {
    const r = A.result.photos.find((p) => p.id === id);
    again({ choice: { [id]: r.choice + 1 }, use: { ...A.use, [id]: true } });
  }
});
el("photos").addEventListener("change", (e) => {
  const id = e.target.closest(".ab-photo")?.dataset.id;
  if (!id || e.target.dataset.use === undefined) return;
  if (A.running) { e.target.checked = !e.target.checked; return; }
  again({ use: { ...A.use, [id]: e.target.checked } });
});

// ------------------------------------------------------------------ Rechnen
function render() {
  const r = A.result;
  show("done", !!r && !A.running); show("3d", !!r); show("progress", A.running);
  el("run").disabled = A.running || !A.photos.length; el("add").disabled = el("manual").disabled = A.running;
  el("run").textContent = r ? "Neu erzeugen" : "Gebäude erzeugen";
  el("run").classList.toggle("accent", !r);
  const known = !!A.origin.building || !!A.origin.target;
  el("place").textContent = known ? "Speichern und Gebäude ersetzen" : "Speichern und einsetzen";
  el("place").classList.toggle("hidden", !S.project);
  renderPhotos();
}
function note(text, bad = false) { el("note").textContent = text; el("note").style.color = bad ? "var(--danger, #ff7b72)" : ""; }
async function run() {
  if (A.saved === null && A.result && !confirm("Das bisherige Ergebnis verwerfen und neu rechnen?")) return;
  Object.assign(A, { result: null, use: {}, choice: {}, saved: null });
  await launch("/api/auto_start", { recipe: startRecipe(), photos: A.photos, sure_roof: A.sureRoof });
}
async function again(d) {
  const use = d.use || A.use;
  if (!A.result.photos.some((p) => use[p.id] ?? p.used)) { alert("Mindestens ein Foto muss verwendet werden."); renderPhotos(); return; }
  A.use = use; A.saved = null;
  await launch("/api/auto_again", { use, choice: d.choice || {} });
}
async function launch(path, body) {
  note("");
  try { await api(path, body); } catch (e) { note(e.message, true); render(); return; }
  A.running = true; render(); poll(++A.no);
}
async function poll(no) {
  if (no !== A.no) return;
  let s;
  try { s = await api("/api/auto_status", {}); } catch (e) { s = { done: true, error: e.message }; }
  if (no !== A.no) return;
  if (!s.done) {
    el("root").querySelector(".ab-bar > div").style.width = `${Math.round(s.share * 100)}%`;
    el("step").textContent = `${s.step} … ${Math.floor(s.seconds / 60)}:${String(s.seconds % 60).padStart(2, "0")} min`;
    A.timer = setTimeout(() => poll(no), 600);
    return;
  }
  A.running = false;
  if (s.error) { note(s.error, s.error !== "Abgebrochen."); render(); return; }
  A.result = s.result; A.use = Object.fromEntries(s.result.photos.map((p) => [p.id, p.used]));
  if (!el("name").value) el("name").value = A.recipe.name || "";
  const n = s.result.photos.filter((p) => p.used).length, w = s.result.walls;
  note(n ? `${n} von ${s.result.photos.length} Fotos passen zum Gebäude. ${w.seen} von ${w.all} Wänden zeigen echte Fotos, die übrigen bekommen die passende Wandfarbe.
    Prüfe rechts unten, ob die roten Linien auf dem Gebäude liegen, und nimm falsche Fotos heraus.`
    : "Kein Foto ließ sich sicher zuordnen. Prüfe Grundriss, Höhe und angebaute Gebäude, probiere „Anderer Vorschlag“ oder verwende andere Fotos.", !n);
  render(); await draw();
}

// ------------------------------------------------------------------ 3D-Ansicht
function init3D() {
  const box = el("3d");
  G.renderer = new THREE.WebGLRenderer({ antialias: true });
  G.renderer.shadowMap.enabled = true;
  box.prepend(G.renderer.domElement);
  G.scene = new THREE.Scene(); G.scene.background = new THREE.Color("#9fc0dd");
  G.scene.add(new THREE.HemisphereLight("#dcebff", "#6d6a60", 1.7));
  const sun = G.sun = new THREE.DirectionalLight("#fff4e0", 2.2);
  sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -0.0006;
  const ground = new THREE.Mesh(new THREE.CircleGeometry(400, 48), new THREE.MeshStandardMaterial({ color: "#6f746c", roughness: 1 }));
  ground.rotation.x = -Math.PI / 2; ground.receiveShadow = true;
  G.model = new THREE.Group();
  G.scene.add(sun, sun.target, ground, G.model);
  G.camera = new THREE.PerspectiveCamera(42, 1, 0.1, 2000);
  G.controls = new OrbitControls(G.camera, G.renderer.domElement);
  G.controls.maxPolarAngle = Math.PI / 2 - 0.01;
  new ResizeObserver(resize).observe(box);
}
function resize() {
  const w = el("3d").clientWidth, h = el("3d").clientHeight;
  if (!G.renderer || !w || !h) return;
  G.renderer.setPixelRatio(window.devicePixelRatio || 1); G.renderer.setSize(w, h);
  G.camera.aspect = w / h; G.camera.updateProjectionMatrix();
}
function loop() { G.raf = requestAnimationFrame(loop); G.controls.update(); G.renderer.render(G.scene, G.camera); }
function clear3D() {
  for (const m of [...G.model.children]) { G.model.remove(m); m.geometry.dispose(); m.material.map?.dispose(); m.material.dispose(); }
}
async function draw() {
  const r = A.result, no = A.no;
  if (!r) return;
  if (!G.renderer) init3D();
  let sc;
  try { sc = await api("/api/photo_scene", { recipe: r.recipe }); } catch (e) { note(e.message, true); return; }
  if (no !== A.no || !isOpen()) return;
  clear3D();
  const load = new THREE.TextureLoader();
  for (const f of sc.faces) {
    if (!f.idx.length) continue;
    let map = null;
    if (f.tex) { map = load.load(`/api/tex?k=${f.tex}&t=${window.AB_TOKEN}`); map.colorSpace = THREE.SRGBColorSpace; map.anisotropy = 8; }
    const m = new THREE.Mesh(geometry(f), new THREE.MeshStandardMaterial({ map, color: map ? "#ffffff" : f.color, roughness: 0.85, side: THREE.DoubleSide }));
    m.castShadow = m.receiveShadow = true;
    G.model.add(m);
  }
  const [w, d, h] = sc.size, [cx, cy] = sc.center, big = Math.max(w, d, h, 4);
  G.sun.position.set(cx - big, big * 1.6, -cy + big * 1.4); G.sun.target.position.set(cx, 0, -cy);
  Object.assign(G.sun.shadow.camera, { left: -big, right: big, top: big, bottom: -big, far: big * 6 }); G.sun.shadow.camera.updateProjectionMatrix();
  if (!G.placed) {
    G.controls.target.set(cx, h * 0.4, -cy);
    G.camera.position.set(cx + big * 0.55, h * 0.4 + big * 0.4, -cy + big * 1.2);
    G.placed = true;
  }
  resize();
  if (!G.raf) loop();
  el("status").textContent = `${num(w)} × ${num(d)} m, ${num(h)} m hoch. Linke Maustaste drehen, rechte verschieben, Mausrad zoomen.`;
}

// ------------------------------------------------------------------ Übernehmen
async function save() {
  const name = el("name").value.trim();
  if (!name) { el("name").focus(); alert("Bitte einen Namen eingeben."); return null; }
  Object.assign(A.result.recipe, { name, category: el("category").value });
  busy(true, "Modell und Texturen werden geschrieben …");
  try {
    const d = await api("/api/photo_save", { recipe: A.result.recipe, id: A.saved });
    A.saved = d.item.id;
    await loadLibrary();
    logLine(`„${d.item.name}“ aus Fotos erzeugt und in der eigenen Bibliothek gespeichert (${d.triangles} Dreiecke, Textur ${d.texture.join(" × ")}).`);
    return d.item;
  } catch (e) { alert(e.message); return null; }
  finally { busy(false); }
}
async function place() {
  const item = await save(), { building, target, from3d } = A.origin;
  if (!item) return;
  if (!building && !target) {
    hide(); startPlacing({ pts: item.ring, heading: 0, body: { library: item.id }, name: item.name });
    return;
  }
  try {
    const id = building || target.building;
    const d = id ? await api("/api/photo_place", { project: S.project, id: item.id, replaces: A.result.recipe.replaces })
      : await api("/api/replace", { project: S.project, target, library: item.id });
    if (from3d) rpRemember();
    applyReplacement(d); hide();
    logLine(`„${item.name}“ ersetzt das bisherige Gebäude.`);
    if (from3d) await window.AB3D.reload(S.project, d.building.id); else selectBuilding(d.building.id, true);
  } catch (e) { alert(e.message); }
}
function hide() {
  el("root").classList.add("hidden");
  cancelAnimationFrame(G.raf); G.raf = 0; A.no++; clearTimeout(A.timer);
  if (A.running) api("/api/auto_cancel", {}).catch(() => {});
  A.running = false;
}
function close() {
  if (A.running && !confirm("Die laufende Berechnung abbrechen?")) return;
  if (!A.running && A.result && !A.saved && !confirm("Das erzeugte Gebäude ist noch nicht gespeichert. Trotzdem schließen?")) return;
  hide();
}
el("add").addEventListener("click", () => el("file").click());
el("file").addEventListener("change", (e) => { const f = [...e.target.files]; e.target.value = ""; if (f.length) addFiles(f); });
el("root").addEventListener("dragover", (e) => e.preventDefault());
el("root").addEventListener("drop", (e) => { e.preventDefault(); const f = [...e.dataTransfer.files]; if (f.length) addFiles(f); });
el("run").addEventListener("click", run);
el("cancel").addEventListener("click", () => { el("step").textContent = "Wird abgebrochen …"; api("/api/auto_cancel", {}).catch(() => {}); });
el("close").addEventListener("click", close);
el("save").addEventListener("click", async () => { const it = await save(); if (it) note(`„${it.name}“ liegt jetzt in deiner Bibliothek.`); });
el("place").addEventListener("click", place);
el("edit").addEventListener("click", async () => {
  const recipe = { ...A.result.recipe, name: el("name").value.trim(), category: el("category").value };
  hide(); await window.AB_photo.adopt({ recipe, neighbors: [] });
});
el("manual").addEventListener("click", async () => {
  if (A.result && !A.saved && !confirm("Das erzeugte Gebäude verwerfen?")) return;
  const recipe = { ...startRecipe(), photos: A.photos };
  hide(); await window.AB_photo.adopt({ recipe, neighbors: A.near.filter((n) => !A.picked.has(n.id)) });
});

window.AB_auto = {
  /** origin: {} | {building: id} | {target: Auswahl der 3D-Vorschau, from3d: true} */
  async start(origin) {
    let d;
    try { d = await api("/api/photo_start", origin.building || origin.target ? { project: S.project, ...origin } : {}); } catch (e) { alert(e.message); return; }
    const near = d.neighbors || [];
    Object.assign(A, { recipe: d.recipe, near, picked: new Set(near.filter((n) => n.near).map((n) => n.id)), photos: [], result: null, origin,
      use: {}, choice: {}, saved: null, running: false, sureRoof: !!d.sure_roof });
    G.placed = false;
    el("name").value = "";
    el("category").innerHTML = Object.entries(S.categories).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
    el("category").value = d.recipe.category || "generic";
    const root = el("root");
    root.style.top = document.querySelector(".topbar").offsetHeight + "px"; root.style.bottom = document.querySelector(".logbar").offsetHeight + "px";
    root.classList.remove("hidden");
    note(""); renderSize(); render();
  },
  state: A, scene: G,
};
