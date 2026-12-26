/* Gebäude aus Fotos: Baukörper anlegen, Fotoausschnitte auf die Flächen legen, in der Bibliothek speichern.
   Gerechnet wird im Programm selbst (photomodel.py, phototex.py), hier entstehen Vorlage und Ansicht. */
import * as THREE from "./vendor/three/three.module.min.js";
import { OrbitControls } from "./vendor/three/OrbitControls.js";
import { geometry } from "./viewer.js";
import { createKit, footprint, wallGroups, bbox, toWorld, outlineOk, applyOutline } from "./kit3d.js";
import { showFrame } from "./frames.js";
import { applyRange, fitDistance, followShadow, GROUND, MAX_DISTANCE } from "./view3d.js";

const MATS = { putz: "Putz", farbe: "Glatte Farbe", trapez: "Trapezblech", well: "Wellblech / Welleternit", ziegel: "Ziegelmauerwerk",
  beton: "Beton", holz: "Holzbretter", glas: "Glas", pappe: "Dachpappe", dachziegel: "Dachziegel" };
const ITEMS = { photo: "Fotoausschnitt", window: "Fenster", gate: "Tor", door: "Tür", text: "Schrift", area: "Farbfläche" };
const BASE = { wall: ["putz", "#e6e3dc"], roof: ["pappe", "#55585c"], edge: ["farbe", "#4a4d52"], soffit: ["farbe", "#c9c7c0"], rail: ["farbe", "#3a3d42"] };
const CORNERS = ["unten links", "unten rechts", "oben rechts", "oben links"];
const P = { recipe: null, id: null, scene: null, body: null, face: null, item: -1, undo: [], redo: [], dirty: false, no: 0, timer: 0,
  neighbors: [], vertex: null, ctx: {}, fromLibrary: false, corner: null, photo: null, images: new Map(), view: null, pane: "photo", drag: null, fview: null, tex: new Map() };
const G = {};                                                    // three.js
const el = (id) => document.getElementById("pb-" + id);
const num = (v, d = 2) => Number(v).toLocaleString("de-DE", { maximumFractionDigits: d });
const round = (v, d = 2) => Math.round(v * 10 ** d) / 10 ** d;

// ------------------------------------------------------------------ Vorlage ändern
const bodyOf = (id) => P.recipe.bodies.find((b) => b.id === id);
const curBody = () => bodyOf(P.body);
const curFace = () => P.scene?.faces.find((f) => f.key === P.face);
function spec(key, create = false) {
  const [id, part] = key.split("/"), b = bodyOf(id);
  if (!b) return {};
  b.faces ||= {};
  if (!b.faces[part] && create) b.faces[part] = {};
  return b.faces[part] || {};
}
const curItem = () => (P.face ? spec(P.face).items?.[P.item] : null);

function remember() {
  P.undo.push(JSON.stringify(P.recipe));
  if (P.undo.length > 60) P.undo.shift();
  P.redo = []; P.dirty = true;
}
function change(fn, panels = true) {
  remember(); fn();
  if (panels) renderPanels();
  buttons(); G.kit?.sync(); refreshSoon();
}
function history(from, to) {
  if (!P[from].length) return;
  P[to].push(JSON.stringify(P.recipe));
  P.recipe = JSON.parse(P[from].pop());
  P.dirty = true;
  if (P.body && !curBody()) { P.body = P.recipe.bodies[0]?.id; P.face = null; }
  if (!curItem()) P.item = -1;
  P.vertex = null;
  renderPanels(); buttons(); G.kit?.sync(); refresh();
}
function buttons() { el("undo").disabled = !P.undo.length; el("redo").disabled = !P.redo.length; }
const siteHere = () => !!P.recipe.site && P.recipe.site.icao === S.project?.icao;

// ------------------------------------------------------------------ Eingabefelder
function make(tag, attrs = {}, ...kids) {
  const x = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "on") for (const [ev, fn] of Object.entries(v)) x.addEventListener(ev, fn);
    else if (k in x && k !== "list") x[k] = v; else x.setAttribute(k, v);
  }
  x.append(...kids.filter(Boolean));
  return x;
}
const fill = (box, ...kids) => box.replaceChildren(...kids.filter(Boolean));
const button = (text, fn, cls = "btn tiny", title = "") => make("button", { className: cls, textContent: text, title, on: { click: fn } });
const grid = (...kids) => make("div", { className: "grid2" }, ...kids);
// get/set statt Objekt: nach „Rückgängig“ ist die Vorlage ein neues Objekt
function field(label, value, set, o = {}) {
  let input;
  if (o.options) {
    input = make("select", { on: { change: () => change(() => set(input.value), o.panels ?? true) } },
      ...Object.entries(o.options).map(([k, v]) => make("option", { value: k, textContent: v })));
    input.value = String(value);
  } else if (o.check) {
    input = make("input", { type: "checkbox", checked: !!value, on: { change: () => change(() => set(input.checked), o.panels ?? true) } });
    return make("label", { className: "check", title: o.title || "" }, input, " " + label);
  } else if (o.color) {
    input = make("input", { type: "color", value, on: { change: () => change(() => set(input.value), false) } });
  } else if (o.text) {
    input = make("input", { type: "text", value, on: { change: () => change(() => set(input.value), false) } });
  } else {
    input = make("input", { type: "number", value: round(value ?? 0, 3), step: o.step ?? 0.1, min: o.min ?? -1000, max: o.max ?? 1000,
      on: { change: () => {
        const v = Math.min(o.max ?? 1000, Math.max(o.min ?? -1000, Number(input.value)));
        if (!Number.isFinite(v) || input.value === "") { input.value = value; return; }
        input.value = v; change(() => set(v), o.panels ?? false);
      } } });
  }
  return make("label", { title: o.title || "" }, label, input);
}

// ------------------------------------------------------------------ Linke Seite: Baukörper
function renderPanels() { renderBodies(); renderFace(); renderPhotos(); }

function newId() { let n = 1; while (bodyOf("k" + n)) n++; return "k" + n; }
const outlineOf = (b) => footprint(b).map((p) => toWorld(b, p));
const topOf = (b) => { const r = b.roof || {}; return (b.z || 0) + b.h + (r.type === "none" ? 0 : (["shed", "gable", "arch"].includes(r.type) ? r.h || 0 : 0) + (r.thick || 0)); };
function addBody(kind) {
  const a = curBody() || P.recipe.bodies[0], id = newId(), all = P.recipe.bodies.length ? bbox(P.recipe.bodies.flatMap(outlineOf)) : { x1: -1, cy: 0 };
  const on = { x: a?.x || 0, y: a?.y || 0, z: a ? round(topOf(a)) : 0 }, flat = { type: "flat", h: 1.5, dir: 0, over: 0.2, thick: 0.2 };
  const next = (half) => ({ x: Math.ceil((all.x1 + 1 + half) * 2) / 2, y: Math.round((a?.y || 0) * 2) / 2, z: 0 });    // rechts neben das Modell
  const b = {
    box: { name: "Quader", shape: "box", l: 8, w: 8, h: 4, ...next(4), roof: flat },
    round: { name: "Rundbau", shape: "round", w: 7, l: 12, h: 6, ...next(3.5), roof: flat },
    cab: { name: "Kanzel", shape: "ngon", n: 8, d: 5, h: 2.8, top: 1.2, ...on, roof: { ...flat, over: 0.15 },
      faces: Object.fromEntries([0, 1, 2, 3, 4, 5, 6, 7].map((i) => [`w${i}`, i ? { same: `${id}/w0` }
        : { mat: "farbe", color: "#2f3a35", items: [{ type: "window", rect: [0.12, 0.7, 2.25, 1.7], cols: 1, rows: 1, color: "#2f3a35", color2: "#26343a", frame: 0.05 }] }])) },
    deck: { name: "Umlauf", shape: "ngon", n: 8, d: 7, h: 0.15, ...on, roof: { ...flat, over: 0, thick: 0.05 }, rail: { h: 1, out: -0.05 },
      faces: { w0: { mat: "farbe", color: "#4a4d52" } } },
    tube: { name: "Zylinder", shape: "ngon", n: 24, d: 6, h: 8, ...next(3), roof: flat },
    mast: { name: "Mast", shape: "ngon", n: 6, d: 0.08, h: 4, ...on, roof: { ...flat, over: 0, thick: 0.01 }, faces: { w0: { mat: "farbe", color: "#c8ccd0" } } },
  }[kind];
  if (P.recipe.bodies.length >= 60) return alert("Mehr als 60 Körper sind nicht möglich.");
  change(() => { P.recipe.bodies.push({ faces: {}, ...b, id, rot: 0 }); P.body = id; P.face = null; P.item = -1; P.vertex = null; });
  P.show = id;
}
function duplicate() {
  const b = curBody();
  if (!b) return;
  if (P.recipe.bodies.length >= 60) return alert("Mehr als 60 Körper sind nicht möglich.");
  change(() => {
    const c = structuredClone(b); c.id = newId(); c.name = `${c.name || "Körper"} (Kopie)`;
    c.x = round((c.x || 0) + Math.ceil(bbox(outlineOf(b)).w + 1));
    for (const s of Object.values(c.faces || {})) if (s.same?.startsWith(b.id + "/")) s.same = c.id + s.same.slice(b.id.length);
    P.recipe.bodies.push(c); P.body = c.id; P.face = null; P.item = -1; P.vertex = null; P.show = c.id;
  });
}
function removeBody() {
  const b = curBody();
  if (!b) return;
  if (P.recipe.bodies.length < 2) return alert("Mindestens ein Körper muss bleiben.");
  change(() => { P.recipe.bodies = P.recipe.bodies.filter((x) => x !== b); P.body = P.recipe.bodies[0].id; P.face = null; P.item = -1; P.vertex = null; });
}
function deleteCorner() {
  const b = curBody(), i = P.vertex;
  if (!b || b.shape !== "poly" || i === null) return;
  const pts = footprint(b), n = pts.length;
  if (n <= 3) return say("Ein Körper braucht mindestens drei Ecken.");
  const len = (k) => Math.hypot(pts[(k + 1) % n][0] - pts[k][0], pts[(k + 1) % n][1] - pts[k][1]), prev = (i + n - 1) % n;
  const src = pts.map((_, k) => k);
  if (len(i) > len(prev)) src[prev] = i;               // die längere der beiden Wände gibt ihr Aussehen weiter
  src.splice(i, 1); pts.splice(i, 1);
  if (!outlineOk(pts)) return say("Diese Ecke kann nicht gelöscht werden, sonst überschneidet sich der Umriss.");
  change(() => { applyOutline(P.recipe, b, pts, src); P.vertex = null; P.face = null; P.item = -1; });
}
function toFree() {
  const b = curBody();
  if (b && b.shape !== "poly") change(() => { const pts = footprint(b); applyOutline(P.recipe, b, pts, pts.map((_, i) => i)); P.vertex = null; });
}
function setOnTop() {
  const b = curBody();
  if (!b) return;
  const me = bbox(outlineOf(b)), below = P.recipe.bodies.filter((o) => {
    if (o === b || o.hidden) return false;
    const x = bbox(outlineOf(o));
    return Math.min(me.x1, x.x1) - Math.max(me.x0, x.x0) > 0.05 && Math.min(me.y1, x.y1) - Math.max(me.y0, x.y0) > 0.05 && (o.z || 0) <= (b.z || 0) + 0.01;
  });
  // ohne Körper darunter in gleicher oder tieferer Lage zählt jeder überlappende
  const all = below.length ? below : P.recipe.bodies.filter((o) => { const x = bbox(outlineOf(o));
    return o !== b && !o.hidden && Math.min(me.x1, x.x1) - Math.max(me.x0, x.x0) > 0.05 && Math.min(me.y1, x.y1) - Math.max(me.y0, x.y0) > 0.05; });
  if (!all.length) return say("Darunter liegt kein anderer Körper. Zieh ihn zuerst über einen anderen.");
  change(() => { b.z = round(Math.max(...all.map(topOf))); });
}
// Farbe oder Material für alle Wände bzw. das Dach eines Körpers
const wallKeys = (b) => wallGroups(footprint(b)).map((g) => "w" + g[0]);
function look(b, kind, prop) {
  let s = b.faces?.[kind === "wall" ? wallKeys(b)[0] : "roof"] || {};
  for (let n = 0; s.same && n < 20; n++) s = spec(s.same);
  return s[prop] || BASE[kind][prop === "mat" ? 0 : 1];
}
function paint(id, kind, prop, value) {
  const b = bodyOf(id);
  b.faces ||= {};
  for (const k of kind === "wall" ? wallKeys(b) : ["roof"]) {
    const s = b.faces[k] ||= {};
    if (s.same?.startsWith(id + "/") && wallKeys(b).includes(s.same.slice(id.length + 1))) continue;   // folgt ohnehin einer Wand dieses Körpers
    delete s.same;
    s[prop] = value;
  }
}
function renderBodies() {
  el("bodies").replaceChildren(...P.recipe.bodies.map((b) => make("li", { className: b.id === P.body ? "selected" : "", on: { click: () => selectFace(b.id, null) } },
    make("span", { className: "grow", textContent: b.name || b.id }),
    make("span", { className: "muted small", textContent: `${num(b.h, 1)} m` }),
    button(b.hidden ? "◌" : "●", (e) => { e.stopPropagation(); change(() => { b.hidden = !b.hidden; }); }, "btn tiny", b.hidden ? "Einblenden (wird sonst nicht gebaut)" : "Ausblenden und nicht bauen"))));
  renderNear();
  const b = curBody(), box = el("body");
  if (!b) { box.replaceChildren(make("p", { className: "muted small", textContent: "Klicke einen Körper an, um ihn zu ändern." })); return; }
  const id = b.id, set = (k) => (v) => { bodyOf(id)[k] = v; }, roof = b.roof ||= { type: "flat", h: 1.5, dir: 0, over: 0.3, thick: 0.2 };
  const setR = (k) => (v) => { bodyOf(id).roof[k] = k === "dir" ? Number(v) : v; };
  const size = { box: () => [field("Breite (m)", b.l, set("l"), { min: 0.05 }), field("Tiefe (m)", b.w, set("w"), { min: 0.05 })],
    round: () => [field("Breite (m)", b.w, set("w"), { min: 0.1 }), field("Tiefe (m)", b.l, set("l"), { min: 0.1 })],
    ngon: () => [field("Durchmesser (m)", b.d, set("d"), { min: 0.02 }), field("Ecken", b.n, set("n"), { min: 3, max: 48, step: 1 })],
    poly: () => {
      const bb = bbox(footprint(b)), scale = (axis) => (v) => {
        const c = bodyOf(id), pts = footprint(c), x = bbox(pts), f = v / (axis ? x.d : x.w), mid = axis ? x.cy : x.cx;
        for (const p of pts) p[axis] = mid + (p[axis] - mid) * f;
        applyOutline(P.recipe, c, pts, pts.map((_, i) => i));
      };
      return [field("Breite (m)", bb.w, scale(0), { min: 0.2 }), field("Tiefe (m)", bb.d, scale(1), { min: 0.2 })];
    } }[b.shape]();
  const slope = ["shed", "gable", "arch"].includes(roof.type);
  const dirs = roof.type === "shed" ? { 0: "steigt nach hinten", 90: "steigt nach rechts", 180: "steigt nach vorne", 270: "steigt nach links" }
    : { 0: "First quer (links–rechts)", 90: "First längs (vorne–hinten)" };
  const color = (label, kind) => field(label, look(b, kind, "color"), (v) => paint(id, kind, "color", v), { color: true });
  const mat = (label, kind) => field(label, look(b, kind, "mat"), (v) => paint(id, kind, "mat", v), { options: MATS, panels: false });
  const fold = (title, ...kids) => {
    const d = make("details", { open: !!P.open?.[title] }, make("summary", { textContent: title }), ...kids);
    d.addEventListener("toggle", () => { (P.open ||= {})[title] = d.open; });
    return d;
  };
  const big = (text, fn, title, cls = "btn tiny") => button(text, fn, cls, title);
  fill(box,
    field("Name", b.name || "", (v) => { bodyOf(id).name = v; renderBodies(); }, { text: true }),
    make("div", { className: "pb-actions" },
      big("Duplizieren", duplicate, "Strg+D"), big("Löschen", removeBody, "Entf", "btn tiny danger"),
      big("Obenauf setzen", setOnTop, "Unterkante auf die Oberseite des Körpers darunter setzen"),
      b.shape !== "poly" ? big("In freie Form umwandeln", toFree, "Danach lässt sich jede Ecke einzeln ziehen")
        : P.vertex !== null ? big("Ecke löschen", deleteCorner, "Entf", "btn tiny danger") : null),
    grid(...size, field("Höhe (m)", b.h, set("h"), { min: 0.01 }), field("Unterkante (m)", b.z || 0, set("z"), { min: -50 }),
      field("Drehung (°)", b.rot || 0, set("rot"), { step: 1, min: -360, max: 360 })),
    fold("Genaue Lage", grid(field("Lage rechts (m)", b.x || 0, set("x")), field("Lage hinten (m)", b.y || 0, set("y")),
      b.shape === "round" ? null : field("Oben breiter (Faktor)", b.top ?? 1, set("top"), { step: 0.05, min: 0.02, max: 10, title: "1 = senkrechte Wände, 1,2 = nach außen geneigte Kanzel" }))),
    make("div", { className: "pb-head", textContent: "Wände" }), grid(mat("Material", "wall"), color("Farbe", "wall")),
    make("div", { className: "pb-head", textContent: "Dach" }),
    grid(field("Form", roof.type, setR("type"), { options: { flat: "Flach", shed: "Pultdach", gable: "Satteldach", arch: "Tonnendach", none: "Kein Dach" } }),
      slope ? field("Dachhöhe (m)", roof.h, setR("h"), { min: 0 }) : null,
      roof.type === "none" ? null : mat("Material", "roof"), roof.type === "none" ? null : color("Farbe", "roof")),
    fold("Dach und Geländer genauer", grid(
      slope ? field("Richtung", String(roof.type === "shed" ? roof.dir : roof.dir % 180), setR("dir"), { options: dirs }) : null,
      roof.type === "none" ? null : field("Überstand (m)", roof.over, setR("over"), { min: 0, max: 10 }),
      roof.type === "none" ? null : field("Dicke (m)", roof.thick, setR("thick"), { min: 0, max: 5, step: 0.05 })),
    field("Geländer auf dem Dach", !!b.rail, (v) => { bodyOf(id).rail = v ? { h: 1, out: -0.1 } : null; }, { check: true }),
    b.rail ? grid(field("Geländerhöhe (m)", b.rail.h, (v) => { bodyOf(id).rail.h = v; }, { min: 0.2, max: 5 }),
      field("Nach außen (m)", b.rail.out, (v) => { bodyOf(id).rail.out = v; }, { min: -20, max: 10 })) : null));
}
function renderNear() {
  const near = P.neighbors.filter((n) => !P.recipe.replaces?.includes(n.id));
  el("near").classList.toggle("hidden", !near.length);
  el("near-list").replaceChildren(...near.map((n) => make("li", {}, make("span", { className: "grow small", textContent: n.label }),
    button("＋", () => change(() => {
      const nb = { ...structuredClone(n.body), id: newId() };
      P.recipe.bodies.push(nb); P.recipe.replaces = [...(P.recipe.replaces || []), n.id]; P.body = nb.id; P.face = null; P.item = -1; P.vertex = null;
    }), "btn tiny", "Als Körper übernehmen; das Gebäude der Karte wird beim Einsetzen weggelassen"))));
}
const say = (text) => { el("status").textContent = text; };

// ------------------------------------------------------------------ Rechte Seite: Fläche
function selectFace(body, key, item = -1) {
  if (body !== P.body) P.vertex = null;
  P.body = body; P.face = key;
  const items = key ? spec(key).items || [] : [];
  P.item = item >= 0 ? item : items.length ? 0 : -1;
  const it = curItem();
  if (it) { P.pane = it.type === "photo" ? "photo" : "face"; if (it.photo) showPhoto(it.photo); }
  renderPanels(); layout(); highlight(); G.kit?.sync(); drawPane();
}
// rechte Spalte nur, wenn eine Fläche gewählt ist
function layout() { el("main").classList.toggle("has-face", !!P.face); }
function renderFace() {
  const box = el("face"), f = curFace(), key = P.face;
  layout();
  if (!f) {
    box.replaceChildren(make("p", { className: "muted small", textContent: "Klicke in der 3D-Ansicht auf eine Wand oder ein Dach. Dann kannst du dort einen Fotoausschnitt, Fenster, Tore oder ein Material auflegen." }));
    return;
  }
  const s = spec(key), upd = (k) => (v) => { spec(key, true)[k] = v; }, [dm, dc] = BASE[f.kind];
  const body = bodyOf(key.split("/")[0]);
  const head = make("div", { className: "pb-title" }, make("strong", { textContent: `${body.name || body.id}: ${f.label}` }),
    f.kind === "wall" || f.kind === "roof" ? make("span", { className: "muted small", textContent: ` ${num(f.w)} × ${num(f.h)} m` }) : null);
  if (!["wall", "roof"].includes(f.kind)) return fill(box, head, field("Farbe", s.color || dc, upd("color"), { color: true }));
  const others = P.scene.faces.filter((x) => x.kind === f.kind && x.key !== key && !leadsTo(x.key, key));
  const same = field("Aussehen", s.same || "", (v) => { const t = spec(key, true); if (v) { t.same = v; } else delete t.same; P.item = -1; },
    { options: { "": "Eigenes", ...Object.fromEntries(others.map((x) => [x.key, `Wie ${bodyOf(x.key.split("/")[0]).name || ""}: ${x.label}`])) } });
  if (s.same) return fill(box, head, same, make("p", { className: "muted small", textContent: "Diese Fläche zeigt dasselbe Bild wie die gewählte. „Eigenes“ löst sie wieder." }));
  const walls = P.scene.faces.filter((x) => x.kind === "wall" && x.key.startsWith(body.id + "/") && x.key !== key);
  const items = s.items || [];
  fill(box, head, same,
    grid(field("Material", s.mat || dm, upd("mat"), { options: MATS, panels: false }), field("Farbe", s.color || dc, upd("color"), { color: true })),
    field("Verwitterung", s.dirt ?? 0.3, upd("dirt"), { min: 0, max: 1, step: 0.1 }),
    f.kind === "wall" && walls.length ? button("Aussehen auf alle Wände des Baukörpers übertragen", () => change(() => {
      for (const w of walls) bodyOf(body.id).faces[w.key.split("/")[1]] = { same: key };
    }), "btn tiny wide") : null,
    make("div", { className: "pb-head", textContent: "Auf der Fläche" }),
    make("div", { className: "row wrap pb-add" }, ...Object.entries(ITEMS).map(([k, v]) => button("＋ " + v, () => addItem(k), k === "photo" ? "btn tiny primary" : "btn tiny"))),
    make("ul", { className: "pb-list" }, ...items.map((it, i) => make("li", { className: i === P.item ? "selected" : "", on: { click: () => selectFace(body.id, key, i) } },
      make("span", { className: "grow", textContent: ITEMS[it.type] + (it.type === "text" ? ` „${it.text}“` : "") }),
      button("↑", (e) => { e.stopPropagation(); if (i) change(() => { const l = spec(key).items; [l[i - 1], l[i]] = [l[i], l[i - 1]]; P.item = i - 1; }); }, "btn tiny", "Weiter nach hinten (wird früher gemalt)"),
      button("✕", (e) => { e.stopPropagation(); change(() => { spec(key).items.splice(i, 1); P.item = Math.min(P.item, spec(key).items.length - 1); }); drawPane(); }, "btn tiny danger", "Löschen")))),
    make("div", { id: "pb-item" }));
  renderItem();
}
// Verweist a (über „Wie …“) auf b? Dann wäre die Gegenrichtung ein Kreis
function leadsTo(a, b) {
  for (let n = 0; a && n < 50; n++) { if (a === b) return true; a = spec(a).same; }
  return false;
}
function addItem(type) {
  const f = curFace(), key = P.face, w = f.w, h = f.h;
  if (type === "photo" && !P.recipe.photos.length) { el("file").click(); P.afterPhoto = () => addItem("photo"); return; }
  const pw = Math.min(w * 0.8, 1.5), it = {
    photo: () => ({ type, photo: P.photo || P.recipe.photos[0].id, quad: startQuad(P.photo || P.recipe.photos[0].id), rect: null }),
    window: () => ({ type, rect: [round((w - pw) / 2), round(Math.max(0, h * 0.4)), round(pw), round(Math.min(1.2, h * 0.5))], cols: 2, rows: 1, color: "#f2f2f0", color2: "#3b4a57", blind: 0 }),
    gate: () => ({ type, rect: [round(w * 0.15), 0, round(w * 0.7), round(h * 0.75)], cols: 6, rows: 3, color: "#e8e8e6", color2: "#b3252b", pattern: "glatt" }),
    door: () => ({ type, rect: [round(w * 0.1), 0, round(Math.min(1, w * 0.8)), round(Math.min(2.1, h * 0.9))], color: "#6d7378" }),
    text: () => ({ type, text: "Schrift", rect: [round(w * 0.2), round(h * 0.75), round(w * 0.6), round(Math.min(0.8, h * 0.2))], color: "#26282c", color2: "#e6e6e2" }),
    area: () => ({ type, rect: [0, 0, round(w), round(h * 0.2)], color: "#8a8d92", mat: "farbe" }),
  }[type]();
  change(() => { const s = spec(key, true); s.items ||= []; s.items.push(it); P.item = s.items.length - 1; P.pane = type === "photo" ? "photo" : "face"; });
  if (type === "photo") setSplit("both");
  if (it.photo) showPhoto(it.photo);
  drawPane();
}
function startQuad(id) {
  const p = P.recipe.photos.find((x) => x.id === id), x = p.w * 0.25, y = p.h * 0.25;
  return [[x, p.h - y], [p.w - x, p.h - y], [p.w - x, y], [x, y]].map((q) => q.map((v) => round(v, 1)));
}
function renderItem() {
  const box = document.getElementById("pb-item"), it = curItem(), f = curFace(), key = P.face, i = P.item;
  if (!box) return;
  if (!it) { box.replaceChildren(); return; }
  const live = () => spec(key).items[i], set = (k) => (v) => { live()[k] = v; }, kids = [];
  if (it.type === "photo") {
    kids.push(field("Foto", it.photo, (v) => { Object.assign(live(), { photo: v, quad: startQuad(v) }); delete live().raw; showPhoto(v); },
      { options: Object.fromEntries([...P.recipe.photos.map((p) => [p.id, p.name || "Foto"]), ...(P.recipe.photos.some((p) => p.id === it.photo) ? [] : [[it.photo, "Retuschierter Ausschnitt"]])]) }));
    kids.push(field("Bedeckt", it.rect ? "part" : "all", (v) => { live().rect = v === "all" ? null : [round(f.w * 0.1), round(f.h * 0.1), round(f.w * 0.8), round(f.h * 0.8)]; },
      { options: { all: "die ganze Fläche", part: "einen Teil der Fläche" } }));
    kids.push(make("p", { className: "muted small", textContent: it.raw ? "Dieser Ausschnitt ist retuschiert." : it.rect ? "Setze die vier Punkte im Foto auf die Ecken des Teils." : f.kind === "roof"
      ? "Setze die vier Punkte auf die Dachecken (Luftbild). „Unten“ ist die Traufe vorne." : "Setze die vier Punkte im Foto auf die Ecken der Wand (bei Giebeln auf die Traufecken)." }));
    kids.push(make("div", { id: "pb-ratio", className: "small" }));
    kids.push(make("div", { className: "row wrap" }, button("Stellen retuschieren …", retouch, "btn tiny", "Autos, Personen oder Schilder aus dem entzerrten Ausschnitt entfernen"),
      it.raw ? button("Retusche verwerfen", () => { change(() => { const l = live(); Object.assign(l, l.raw); delete l.raw; showPhoto(l.photo); }); drawPane(); }) : null));
  }
  if (it.rect) {
    const r = (k) => (v) => { live().rect[k] = v; };
    kids.push(grid(field("Von links (m)", it.rect[0], r(0)), field("Von unten (m)", it.rect[1], r(1)),
      field("Breite (m)", it.rect[2], r(2), { min: 0.02 }), field("Höhe (m)", it.rect[3], r(3), { min: 0.02 }),
      field("Anzahl", it.n ?? 1, set("n"), { min: 1, max: 100, step: 1, panels: true }),
      (it.n ?? 1) > 1 ? field("Abstand (m)", it.step ?? it.rect[2], set("step"), { min: 0.01, title: "von linker Kante zu linker Kante" }) : null));
  }
  const n = (k, label, d, o) => field(label, it[k] ?? d, set(k), o), c = (k, label, d) => field(label, it[k] || d, set(k), { color: true });
  if (it.type === "photo") kids.push(grid(n("bright", "Helligkeit", 1, { min: 0.2, max: 3 }), n("contrast", "Kontrast", 1, { min: 0.2, max: 3 }),
    n("sat", "Farbsättigung", 1, { min: 0.2, max: 3 })), field("Weicher Rand", it.soft, set("soft"), { check: true, panels: false }));
  if (it.type === "window") kids.push(grid(n("cols", "Flügel nebeneinander", 2, { min: 1, max: 40, step: 1 }), n("rows", "übereinander", 1, { min: 1, max: 40, step: 1 }),
    c("color", "Rahmen", "#f2f2f0"), c("color2", "Glas", "#3b4a57"), n("frame", "Rahmenbreite (m)", 0.07, { min: 0.01, max: 0.5, step: 0.01 }),
    n("blind", "Jalousie zu (0 bis 1)", 0, { min: 0, max: 1 })), field("Nachts beleuchtet", it.lit, set("lit"), { check: true, panels: false }));
  if (it.type === "gate") kids.push(grid(n("cols", "Felder nebeneinander", 6, { min: 1, max: 60, step: 1 }), n("rows", "Reihen", 3, { min: 1, max: 30, step: 1 }),
    field("Muster", it.pattern || "glatt", set("pattern"), { options: { glatt: "Einfarbig", schach: "Schachbrett" }, panels: false }), c("color", "Farbe", "#e8e8e6"), c("color2", "Zweite Farbe", "#b3252b")));
  if (it.type === "door") kids.push(grid(c("color", "Farbe", "#6d7378")), field("Mit Glas", it.glass, set("glass"), { check: true, panels: false }));
  if (it.type === "text") kids.push(field("Text", it.text, set("text"), { text: true }), grid(c("color", "Schrift", "#26282c"), c("color2", "Schild", "#e6e6e2")),
    ...[["bold", "Fett"], ["italic", "Kursiv"], ["back", "Mit Schild dahinter"], ["stretch", "Auf die ganze Fläche strecken"]].map(([k, l]) => field(l, it[k], set(k), { check: true, panels: false })));
  if (it.type === "area") kids.push(grid(field("Material", it.mat || "farbe", set("mat"), { options: MATS, panels: false }), c("color", "Farbe", "#808080")));
  fill(box, ...kids);
  if (it.type === "photo" && !it.raw) showRatio();
}
let ratioNo = 0;
async function showRatio() {
  const it = curItem(), f = curFace(), no = ++ratioNo, box = document.getElementById("pb-ratio");
  if (!it || !f || !box) return;
  let ratio;
  try { ({ ratio } = await api("/api/photo_ratio", { photo: it.photo, quad: it.quad })); } catch (e) { if (no === ratioNo) box.textContent = e.message; return; }
  if (no !== ratioNo || !box.isConnected) return;
  const key = P.face, b = bodyOf(key.split("/")[0]), w = it.rect ? it.rect[2] : (f.quad[1][0] - f.quad[0][0]) * f.w, h = it.rect ? it.rect[3] : (f.quad[2][1] + f.quad[3][1]) / 2 * f.h;
  const wantH = round(w / ratio), wantW = round(h * ratio), part = key.split("/")[1];
  const off = Math.abs(w / h / ratio - 1) * 100;
  const kids = [`Aus dem Foto geschätzt: Breite : Höhe = ${num(ratio)} : 1, im Modell ${num(w / h)} : 1${off < 4 ? " (passt)" : ""}. `];
  if (off >= 4 && f.kind === "wall" && (it.rect || Math.abs((b.top ?? 1) - 1) < 1e-3)) {
    const setH = () => change(() => { if (it.rect) spec(key).items[P.item].rect[3] = wantH; else bodyOf(b.id).h = round(b.h * wantH / h); });
    const setW = () => change(() => { if (it.rect) spec(key).items[P.item].rect[2] = wantW; else bodyOf(b.id)[["w0", "w2"].includes(part) ? "l" : "w"] = wantW; });
    kids.push(make("div", { className: "row wrap" }, button(`Höhe auf ${num(wantH)} m`, setH), it.rect || b.shape === "box" ? button(`Breite auf ${num(wantW)} m`, setW) : null));
  }
  fill(box, ...kids);
}

// ------------------------------------------------------------------ Fotos
function renderPhotos() {
  el("photos").replaceChildren(...P.recipe.photos.map((p) => make("div", { className: "pb-thumb" + (p.id === P.photo ? " selected" : ""), title: p.name,
    on: { click: () => { showPhoto(p.id); P.pane = "photo"; renderPhotos(); drawPane(); } } }, make("img", { src: photoUrl(p.id), alt: p.name || "Foto", loading: "lazy" }))),
  button("＋ Fotos", () => { P.afterPhoto = null; el("file").click(); }, "btn"));
}
const photoUrl = (id) => `/api/photo?id=${id}&t=${window.AB_TOKEN}`;
function showPhoto(id) {
  if (P.photo !== id) P.view = null;
  P.photo = id;
  if (!P.images.has(id)) {
    const img = new Image();
    img.onload = () => { if (P.photo === id) drawPane(); };
    img.src = photoUrl(id); P.images.set(id, img);
  }
  return P.images.get(id);
}
async function addFiles(files) {
  const errors = [];
  let last = null;
  busy(true, "Fotos werden gelesen …");
  for (const f of files) {
    try {
      const data = await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => no(new Error("nicht lesbar")); r.readAsDataURL(f); });
      const p = await api("/api/photo_add", { name: f.name, data });
      if (!P.recipe.photos.some((x) => x.id === p.id)) { remember(); P.recipe.photos.push(p); }
      last ||= p.id;
    } catch (e) { errors.push(`${f.name}: ${e.message}`); }
  }
  busy(false);
  if (last) { showPhoto(last); P.pane = "photo"; setSplit("both"); }
  renderFace(); renderPhotos(); buttons(); drawPane();       // auch die Auswahl „Foto“ kennt die neuen
  const next = P.afterPhoto; P.afterPhoto = null;
  if (last && next) next();
  if (errors.length) alert(errors.join("\n"));
}
async function retouch() {
  const it = curItem(), f = curFace(), key = P.face, i = P.item;
  if (!it || !f) return;
  const ratio = it.rect ? it.rect[2] / it.rect[3] : ((f.quad[1][0] - f.quad[0][0]) * f.w) / ((f.quad[2][1] + f.quad[3][1]) / 2 * f.h);
  try {
    const r = await api("/api/photo_rectify", { photo: it.photo, quad: it.quad, ratio });
    window.AB_retouch({ url: photoUrl(r.id), w: r.w, h: r.h, name: `${f.label}, entzerrter Ausschnitt` }, async (canvas) => {
      const p = await api("/api/photo_add", { name: "Retusche", data: canvas.toDataURL("image/jpeg", 0.96) });
      if (spec(key).items?.[i] === undefined) return;
      change(() => {
        const l = spec(key).items[i];
        Object.assign(l, { raw: l.raw || { photo: l.photo, quad: l.quad }, photo: p.id, quad: [[0, p.h], [p.w, p.h], [p.w, 0], [0, 0]] });
      });
      showPhoto(p.id); drawPane();
    });
  } catch (e) { alert(e.message); }
}

// ------------------------------------------------------------------ Mitte unten: Foto oder Fläche in 2D
const canvas = el("canvas"), ctx = canvas.getContext("2d");
function fit(w, h) {
  const s = Math.min(canvas.clientWidth / w, canvas.clientHeight / h) * 0.94;
  return { s, x: (canvas.clientWidth - w * s) / 2, y: (canvas.clientHeight - h * s) / 2 };
}
// Bild der gewählten Fläche; „Wie …“-Flächen zeigen das Bild ihres Vorbilds
function faceImage(f) {
  if (!f?.tex) return null;
  if (!P.images.has(f.tex)) {
    const img = new Image();
    img.onload = drawPane;
    img.src = `/api/tex?k=${f.tex}&t=${window.AB_TOKEN}`; P.images.set(f.tex, img);
  }
  return P.images.get(f.tex);
}
function drawPane() {
  if (!P.recipe || el("root").classList.contains("hidden")) return;
  const r = window.devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight;
  canvas.width = Math.round(w * r); canvas.height = Math.round(h * r);
  ctx.setTransform(r, 0, 0, r, 0, 0);
  for (const b of document.querySelectorAll("[data-pb-pane]")) b.classList.toggle("active", b.dataset.pbPane === P.pane);
  const say = (t) => { el("pane-hint").textContent = t; };
  if (P.pane === "face") return drawFacePane(say);
  const img = P.photo && P.images.get(P.photo);
  if (!img) return say("Füge unten Fotos hinzu: möglichst scharf, ohne Weitwinkel und mit allen vier Ecken der Wand im Bild.");
  if (!img.naturalWidth) return say("Foto wird geladen …");
  P.view ||= fit(img.naturalWidth, img.naturalHeight);
  const v = P.view, X = (p) => [v.x + p[0] * v.s, v.y + p[1] * v.s];
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(img, v.x, v.y, img.naturalWidth * v.s, img.naturalHeight * v.s);
  const it = curItem();
  if (it?.type !== "photo" || it.photo !== P.photo) return say(P.face ? "Mit „＋ Fotoausschnitt“ rechts legst du dieses Foto auf die gewählte Fläche." : "Wähle in der 3D-Ansicht eine Fläche.");
  say(it.raw ? "Retuschierter Ausschnitt" : "Punkte auf die Ecken ziehen. Mausrad zoomt, rechte Maustaste verschiebt. Pfeiltasten rücken den letzten Punkt.");
  if (it.raw) return;
  const q = it.quad, at = quadMap(q);
  ctx.lineWidth = 1; ctx.strokeStyle = "rgba(255,255,255,.55)";
  ctx.beginPath();
  if (at) for (let i = 1; i < 4; i++) {
    for (const [a, b] of [[[i / 4, 0], [i / 4, 1]], [[0, i / 4], [1, i / 4]]]) { ctx.moveTo(...X(at(...a))); ctx.lineTo(...X(at(...b))); }
  }
  ctx.stroke();
  ctx.lineWidth = 2; ctx.strokeStyle = at ? "#4f9dff" : "#e5534b";
  ctx.beginPath(); q.forEach((p, i) => ctx[i ? "lineTo" : "moveTo"](...X(p))); ctx.closePath(); ctx.stroke();
  ctx.font = "12px sans-serif";
  q.forEach((p, i) => {
    const [x, y] = X(p);
    ctx.fillStyle = i === P.corner ? "#ff5ad1" : "#4f9dff"; ctx.beginPath(); ctx.arc(x, y, 6, 0, 7); ctx.fill();
    ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.5; ctx.stroke();
    ctx.fillStyle = "#000a"; ctx.fillRect(x + 9, y - 8, ctx.measureText(CORNERS[i]).width + 8, 16);
    ctx.fillStyle = "#fff"; ctx.fillText(CORNERS[i], x + 13, y + 4);
  });
  if (P.drag?.corner !== undefined) {                                // Lupe
    const [px, py] = q[P.drag.corner], [mx, my] = X(q[P.drag.corner]), R = 62, k = Math.max(4, v.s * 4);
    const cx = mx > w / 2 ? R + 8 : w - R - 8, cy = my > h / 2 ? R + 8 : h - R - 8;
    ctx.save(); ctx.beginPath(); ctx.arc(cx, cy, R, 0, 7); ctx.clip();
    ctx.fillStyle = "#111"; ctx.fillRect(cx - R, cy - R, 2 * R, 2 * R);
    ctx.drawImage(img, cx - px * k, cy - py * k, img.naturalWidth * k, img.naturalHeight * k);
    ctx.strokeStyle = "#ff5ad1"; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(cx - R, cy); ctx.lineTo(cx + R, cy); ctx.moveTo(cx, cy - R); ctx.lineTo(cx, cy + R); ctx.stroke();
    ctx.restore(); ctx.strokeStyle = "#fff"; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(cx, cy, R, 0, 7); ctx.stroke();
  }
}
// Einheitsquadrat -> Viereck im Foto (perspektivisch); null, wenn die Ecken sich überkreuzen
function quadMap(q) {
  const s = q.map((p, i) => { const b = q[(i + 1) % 4], c = q[(i + 2) % 4]; return (b[0] - p[0]) * (c[1] - b[1]) - (b[1] - p[1]) * (c[0] - b[0]); });
  if (!(s.every((x) => x > 0) || s.every((x) => x < 0))) return null;
  const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = q;
  const dx1 = x1 - x2, dx2 = x3 - x2, dx3 = x0 - x1 + x2 - x3, dy1 = y1 - y2, dy2 = y3 - y2, dy3 = y0 - y1 + y2 - y3, d = dx1 * dy2 - dx2 * dy1;
  const g = (dx3 * dy2 - dx2 * dy3) / d, k = (dx1 * dy3 - dx3 * dy1) / d;
  const a = x1 - x0 + g * x1, b = x3 - x0 + k * x3, c = y1 - y0 + g * y1, e = y3 - y0 + k * y3;
  return (u, v) => { const z = g * u + k * v + 1; return [(a * u + b * v + x0) / z, (c * u + e * v + y0) / z]; };
}
function drawFacePane(say) {
  const f = curFace(), img = faceImage(f);
  if (!f || !["wall", "roof"].includes(f.kind)) return say("Wähle in der 3D-Ansicht eine Wand oder ein Dach.");
  say(`${f.label}: ${num(f.w)} × ${num(f.h)} m. Teile mit der Maus verschieben, an der rosa Ecke die Größe ändern.`);
  const v = P.fview = fit(f.w, f.h), Y = (y) => v.y + (f.h - y) * v.s;
  if (img?.naturalWidth) ctx.drawImage(img, v.x, v.y, f.w * v.s, f.h * v.s);
  ctx.strokeStyle = "#fff8"; ctx.lineWidth = 1; ctx.beginPath();
  f.quad.forEach((p, i) => ctx[i ? "lineTo" : "moveTo"](v.x + p[0] * f.w * v.s, Y(p[1] * f.h))); ctx.closePath(); ctx.stroke();
  (spec(P.face).same ? [] : spec(P.face).items || []).forEach((it, i) => {
    if (!it.rect) return;
    const [x, y, w, h] = it.rect;
    for (let n = 0; n < (it.n ?? 1); n++) {
      ctx.strokeStyle = i === P.item ? "#4f9dff" : "#4f9dff66"; ctx.lineWidth = i === P.item ? 2 : 1; ctx.setLineDash(n ? [4, 4] : []);
      ctx.strokeRect(v.x + (x + n * (it.step ?? w)) * v.s, Y(y + h), w * v.s, h * v.s);
    }
    ctx.setLineDash([]);
    if (i === P.item) { ctx.fillStyle = "#ff5ad1"; ctx.fillRect(v.x + (x + w) * v.s - 5, Y(y + h) - 5, 10, 10); }
  });
}
const mouse = (e) => { const r = canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
canvas.addEventListener("contextmenu", (e) => e.preventDefault());
canvas.addEventListener("pointerdown", (e) => {
  const [mx, my] = mouse(e), it = curItem();
  canvas.setPointerCapture(e.pointerId);
  if (P.pane === "face") {
    const f = curFace(), v = P.fview, items = P.face && !spec(P.face).same ? spec(P.face).items || [] : [];
    if (!f || !v || e.button) return;
    const x = (mx - v.x) / v.s, y = f.h - (my - v.y) / v.s;
    if (it?.rect && Math.hypot(x - it.rect[0] - it.rect[2], y - it.rect[1] - it.rect[3]) * v.s < 12) { remember(); P.drag = { size: true }; return; }
    for (let i = items.length - 1; i >= 0; i--) {
      const r = items[i].rect;
      if (r && x >= r[0] && x <= r[0] + r[2] && y >= r[1] && y <= r[1] + r[3]) {
        if (i !== P.item) { P.item = i; renderFace(); }
        remember(); P.drag = { move: [x - r[0], y - r[1]] }; drawPane(); return;
      }
    }
    return;
  }
  const v = P.view;
  if (!v) return;
  if (e.button === 0 && it?.type === "photo" && it.photo === P.photo && !it.raw) {
    const d = it.quad.map((p) => Math.hypot(v.x + p[0] * v.s - mx, v.y + p[1] * v.s - my)), i = d.indexOf(Math.min(...d));
    if (d[i] < 16) { remember(); P.corner = i; P.drag = { corner: i }; drawPane(); return; }
  }
  P.drag = { pan: [mx - v.x, my - v.y] };
});
canvas.addEventListener("pointermove", (e) => {
  const d = P.drag, [mx, my] = mouse(e);
  if (!d) return;
  const it = curItem(), f = curFace();
  if (d.pan) Object.assign(P.view, { x: mx - d.pan[0], y: my - d.pan[1] });
  else if (d.corner !== undefined) it.quad[d.corner] = [round((mx - P.view.x) / P.view.s, 1), round((my - P.view.y) / P.view.s, 1)];
  else {
    const x = (mx - P.fview.x) / P.fview.s, y = f.h - (my - P.fview.y) / P.fview.s, r = it.rect;
    if (d.size) { r[2] = round(Math.max(0.1, x - r[0])); r[3] = round(Math.max(0.1, y - r[1])); }
    else { r[0] = round(x - d.move[0]); r[1] = round(y - d.move[1]); }
  }
  drawPane();
});
canvas.addEventListener("pointerup", () => {
  const d = P.drag;
  P.drag = null;
  if (!d) return;
  if (!d.pan) { renderItem(); buttons(); refresh(); }
  drawPane();
});
canvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  const v = P.view;
  if (P.pane !== "photo" || !v) return;
  const [mx, my] = mouse(e), s = Math.min(16, Math.max(0.03, v.s * Math.exp(-e.deltaY * 0.0015)));
  P.view = { s, x: mx - (mx - v.x) * s / v.s, y: my - (my - v.y) * s / v.s };
  drawPane();
}, { passive: false });
for (const b of document.querySelectorAll("[data-pb-pane]")) b.addEventListener("click", () => { P.pane = b.dataset.pbPane; drawPane(); });
function setSplit(split) {
  el("mid").dataset.split = split;
  el("fotos").classList.toggle("active", split !== "3d");
}
el("fotos").addEventListener("click", () => setSplit(el("mid").dataset.split === "3d" ? "both" : "3d"));

// ------------------------------------------------------------------ 3D-Ansicht
function init3D() {
  G.renderer = new THREE.WebGLRenderer({ antialias: true, logarithmicDepthBuffer: true });
  G.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  G.renderer.toneMapping = THREE.ACESFilmicToneMapping;
  G.renderer.shadowMap.enabled = true;
  el("3d").appendChild(G.renderer.domElement);
  G.scene = new THREE.Scene(); G.scene.background = new THREE.Color("#9fb7cf");
  G.camera = new THREE.PerspectiveCamera(40, 1, 0.1, 1);              // die Sichtweite setzt applyRange
  G.controls = new OrbitControls(G.camera, G.renderer.domElement);
  applyRange(G.scene, G.camera, G.controls);
  G.controls.maxPolarAngle = Math.PI * 0.52;
  G.scene.add(new THREE.HemisphereLight("#dfe9f5", "#7d8378", 1.5));
  const sun = new THREE.DirectionalLight("#fff4e0", 2.1);
  sun.position.set(-40, 70, 55); sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -0.0006; sun.shadow.normalBias = 0.05;
  Object.assign(sun.shadow.camera, { left: -60, right: 60, top: 60, bottom: -60, near: 1, far: 260 });
  G.scene.add(sun); G.sun = sun;
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(GROUND, GROUND), new THREE.MeshStandardMaterial({ color: "#77796f", roughness: 1 }));
  floor.rotation.x = -Math.PI / 2; floor.position.y = -0.03; floor.receiveShadow = true;
  const lines = new THREE.GridHelper(100, 20, "#5d6058", "#6a6d64"); lines.position.y = -0.01;
  G.model = new THREE.Group();
  G.scene.add(floor, lines, G.model);
  const c = document.createElement("canvas"); c.width = 512; c.height = 128;
  const g = c.getContext("2d"); g.font = "bold 90px sans-serif"; g.fillStyle = "#fff"; g.textAlign = "center"; g.fillText("VORNE", 256, 95);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  G.front = new THREE.Mesh(new THREE.PlaneGeometry(6, 1.5), new THREE.MeshBasicMaterial({ map: t, transparent: true, opacity: 0.8 }));
  G.front.rotation.x = -Math.PI / 2; G.scene.add(G.front);
  G.kit = createKit({ camera: G.camera, renderer: G.renderer, controls: G.controls, scene: G.scene, model: G.model, host: el("3d"),
    recipe: () => P.recipe, body: curBody, vertex: () => P.vertex,
    select: (body, key) => {                                   // Klick ins Leere: erst die Fläche, dann der Körper
      if (body === null && P.face) return selectFace(P.body, null);
      selectFace(body, key);
      if (body) el("bodies").querySelector(".selected")?.scrollIntoView({ block: "nearest" });
    },
    pickVertex: (i) => { P.vertex = i; renderBodies(); },
    commit: (fn, vertex) => { remember(); fn(); if (vertex !== undefined) P.vertex = vertex; renderPanels(); buttons(); refresh(); },
    changed: () => { if (P.pending) { P.pending = false; refresh(); } } });
  P.kit = G.kit;
  new ResizeObserver(resize).observe(el("3d"));
  new ResizeObserver(() => { P.view = null; drawPane(); }).observe(canvas.parentElement);
}
function loop() { G.raf = requestAnimationFrame(loop); const moved = G.controls.update(); G.kit.update(); followShadow(G.sun, G.camera, G.controls); showFrame(G, moved); }
function resize() {
  if (el("root").classList.contains("hidden") || !G.renderer) return;
  const w = el("3d").clientWidth, h = el("3d").clientHeight;
  if (w && h) { G.renderer.setSize(w, h); G.camera.aspect = w / h; G.camera.updateProjectionMatrix(); }
}
// neuer Körper außerhalb des Bildes: alles zeigen
function reveal() {
  const b = bodyOf(P.show);
  P.show = null;
  if (!b) return;
  G.camera.updateMatrixWorld();
  if (outlineOf(b).some(([x, y]) => { const v = new THREE.Vector3(x, topOf(b), -y).project(G.camera); return v.z > 1 || Math.abs(v.x) > 0.95 || Math.abs(v.y) > 0.95; })) frame();
}
// „Alles zeigen“ und „Von oben“
function frame(top = false) {
  if (!P.scene) return;
  const [w, d, h] = P.scene.size, [cx, cy] = P.scene.center, v = G.camera.fov * Math.PI / 360, a = Math.min(v, Math.atan(Math.tan(v) * G.camera.aspect));
  const dist = Math.max(8, Math.hypot(w, d, h) / 2 / Math.sin(a)), dir = top ? new THREE.Vector3(0, 1, 0.001) : new THREE.Vector3(0.38, 0.5, 0.78);
  G.controls.target.set(cx, top ? 0 : h * 0.4, -cy);
  let away = top ? dist + h : dist;
  if (away > MAX_DISTANCE) {                    // die Kugel ums Modell passt nicht mehr: genau nach den Ecken rechnen
    const box = new THREE.Box3(new THREE.Vector3(cx - w / 2, 0, -cy - d / 2), new THREE.Vector3(cx + w / 2, h, -cy + d / 2));
    away = fitDistance(box, G.controls.target, dir, G.camera);
  }
  G.camera.position.copy(G.controls.target).addScaledVector(dir.normalize(), away);
  G.controls.update();
}
window.addEventListener("resize", resize);
function tex(key) {
  if (!key) return null;
  if (!P.tex.has(key)) {
    const t = new THREE.TextureLoader().load(`/api/tex?k=${key}&t=${window.AB_TOKEN}`);
    t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = G.renderer.capabilities.getMaxAnisotropy();
    P.tex.set(key, t);
  }
  return P.tex.get(key);
}
function highlight() {
  for (const m of G.model.children) m.material.emissive.set(m.userData.key === P.face ? "#0c2140" : m.userData.key.startsWith(P.body + "/") && !P.face ? "#081629" : "#000000");
}
function refreshSoon() { clearTimeout(P.timer); P.timer = setTimeout(refresh, 120); }
async function refresh(framed = false) {
  clearTimeout(P.timer);
  const no = ++P.no, wait = "Wird berechnet …";
  say(wait);
  let sc;
  try { sc = await api("/api/photo_scene", { recipe: P.recipe }); }
  catch (e) { if (no === P.no) el("status").textContent = e.message; return; }
  if (no !== P.no || !P.recipe) return;
  if (G.kit.dragging) { P.pending = true; return; }           // nach dem Ziehen neu rechnen
  G.kit.clearGhost();
  P.scene = sc;
  if (P.face && !curFace()) { P.face = null; P.item = -1; }
  for (const m of [...G.model.children]) { G.model.remove(m); m.geometry.dispose(); m.material.dispose(); }
  const used = new Set();
  for (const f of sc.faces) {
    if (!f.idx.length) continue;
    used.add(f.tex);
    const m = new THREE.Mesh(geometry(f), new THREE.MeshStandardMaterial({ map: tex(f.tex), color: f.tex ? "#ffffff" : f.color, roughness: 0.85, side: THREE.DoubleSide }));
    m.castShadow = m.receiveShadow = true; m.userData.key = f.key;
    G.model.add(m);
  }
  for (const [k, t] of P.tex) if (!used.has(k)) { t.dispose(); P.tex.delete(k); P.images.delete(k); }
  const [w, d, h] = sc.size, [cx, cy] = sc.center;
  G.front.position.set(cx, 0.02, -cy + d / 2 + 1.6);
  if (framed === true) frame();
  highlight(); G.kit.sync(); renderFace(); drawPane();
  if (P.show) reveal();
  if (el("status").textContent === wait) say([`${num(w, 1)} × ${num(d, 1)} m, ${num(h, 1)} m hoch`, ...sc.problems].join(" · "));      // ein Hinweis von unterwegs bleibt stehen
}

// ------------------------------------------------------------------ Öffnen, Schließen, Speichern
// Übernommenes fremdes Modell durchscheinend an seiner Stelle, als Vorlage zum Nachbauen
async function showShadow(id) {
  if (G.shadow) { G.scene.remove(G.shadow); G.shadow.traverse((m) => { m.geometry?.dispose(); m.material?.dispose(); }); G.shadow = null; }
  if (!id || !P.recipe.site) return;
  const recipe = P.recipe;
  let d;
  try { d = await api("/api/landmarks_mesh", { id, plain: true, original: true }); } catch (e) { return say(e.message); }
  if (P.recipe !== recipe && P.ctx.shadow !== id) return;                 // inzwischen ist etwas anderes offen
  const s = recipe.site, [mx, my] = metersPerDeg(s.lat), a = (s.heading || 0) * Math.PI / 180, group = new THREE.Group();
  const e = (d.lon - s.lon) * mx, n = (d.lat - s.lat) * my;
  for (const p of [d, ...(d.more || [])]) group.add(new THREE.Mesh(geometry(p.mesh), new THREE.MeshBasicMaterial({ color: "#8fb7ff", transparent: true, opacity: 0.28, depthWrite: false, side: THREE.DoubleSide })));
  group.position.set(e * Math.cos(a) - n * Math.sin(a), 0, -(e * Math.sin(a) + n * Math.cos(a)));
  group.rotation.y = -((d.heading || 0) - (s.heading || 0)) * Math.PI / 180;
  group.scale.setScalar(d.scale || 1);
  G.shadow = group;
  G.scene.add(group);
}
async function open(d, id = null, ctx = {}, fromLibrary = false) {
  // Ein Baukasten aus einem anderen Reiter kann noch ungespeichert geparkt sein
  if (!overlayReplace(el("root"), P.dirty, "Im Baukasten liegt noch ein Gebäude mit nicht gespeicherten Änderungen. Verwerfen?")) return false;
  if (!G.renderer) init3D();
  G.kit.cancel();
  Object.assign(P, { recipe: d.recipe, id, ctx, fromLibrary, neighbors: d.neighbors || [], scene: null, body: d.recipe.bodies[0].id, face: null,
    item: -1, vertex: null, show: null, pending: false, undo: [], redo: [], dirty: false, photo: null, view: null, pane: "photo", corner: null });
  P.recipe.photos ||= [];
  el("name").value = P.recipe.name || "";
  el("category").innerHTML = Object.entries(S.categories).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
  el("category").value = P.recipe.category || "generic";
  el("quality").value = P.recipe.quality === "2048" ? "2048" : "4096";
  el("close").textContent = `← ${ctx.back || "Zurück"}`;
  el("hint").classList.toggle("hidden", localStorage.getItem("pbHint") === "aus");
  setSplit("3d");
  const top = document.querySelector(".topbar"), foot = document.querySelector(".logbar"), root = el("root");
  root.style.top = top.offsetHeight + "px"; root.style.bottom = foot.offsetHeight + "px";
  root.classList.remove("hidden");
  watchPanel(true);
  for (const m of [...G.model.children]) { G.model.remove(m); m.geometry.dispose(); m.material.dispose(); }
  if (P.recipe.photos[0]) showPhoto(P.recipe.photos[0].id);
  renderPanels(); buttons();
  wake();
  registerOverlay(NAV.area, { root, suspend: park, resume, drop: close });
  G.kit.sync();
  showShadow(ctx.shadow);
  await refresh(true);
}
// Platz für die Claude-Leiste (.cl-root) rechts, damit der Editor bedienbar bleibt
let panelWatch = null;
function watchPanel(on) {
  panelWatch?.disconnect(); panelWatch = null;
  const root = el("root");
  root.style.right = "";
  if (!on) return;
  const fit = () => {
    const c = document.querySelector(".cl-root"), r = c && getComputedStyle(c).visibility !== "hidden" ? c.getBoundingClientRect() : null;
    const right = r && r.width && r.left > window.innerWidth * 0.4 ? Math.round(window.innerWidth - r.left) + "px" : "";
    if (root.style.right !== right) root.style.right = right;
  };
  panelWatch = new MutationObserver(() => requestAnimationFrame(fit));
  panelWatch.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "style", "hidden"] });
  fit();
}
function wake() {
  gpuWake(G.renderer, () => {
    if (el("root").classList.contains("hidden")) return;
    resize(); G.drawn = null;
    if (!G.raf) loop();
  });
}
// Beim Reiterwechsel geparkt (overlay.js): Vorlage, Rückgängig und Claude-Gespräch bleiben, nur das Zeichnen ruht
function park() {
  G.kit.cancel();
  P.claudeOpen = !!window.AB_claude?.park();
  watchPanel(false);
  cancelAnimationFrame(G.raf); G.raf = 0;
  gpuPark(G.renderer);
}
function resume() {
  document.querySelector(".cl-return")?.remove();
  watchPanel(true);
  if (P.claudeOpen) window.AB_claude.unpark();
  wake();
  P.view = null; drawPane();
}
function close() {
  dropOverlay(el("root"));
  G.kit?.cancel();
  window.AB_claude?.close();
  document.querySelector(".cl-return")?.remove();
  watchPanel(false);
  el("root").classList.add("hidden");
  cancelAnimationFrame(G.raf); G.raf = 0; P.no++; P.dirty = false;
}
// „Zurück“ und „Verwerfen“
function leave() {
  if (P.dirty && !confirm("Nicht gespeicherte Änderungen am Gebäude verwerfen?")) return;
  const back = P.ctx.onBack;
  close();
  back?.();
}
// Was die Karte über dieses Gebäude weiß; den Rest ergänzt das Programm (claude_context.py)
function placeOf() {
  if (!S.project) return {};
  const r = P.recipe, all = S.project.buildings, mine = P.id && all.filter((b) => (b.obj || "").split("/")[1] === P.id);
  const b = siteHere() ? all.find((x) => (r.replaces || []).includes(x.id)) : mine?.length === 1 ? mine[0] : null;
  const out = siteHere() || b ? { airport: S.layout?.name || "" } : {};
  if (b) out.building = { name: b.name, height_m: b.height_m, height_source: b.height_source };
  if (b && !r.site) { const [lon, lat] = ringCenter(b.ring); out.placed = { icao: S.project.icao, lon, lat, heading: currentHeading(b) }; }
  return out;
}
function askClaude() {
  if (!window.AB_claude) return say("Die Claude-Hilfe ist nicht verfügbar.");
  const no = P.recipe;
  window.AB_claude.open({ getRecipe: () => P.recipe, place: placeOf, photos: () => P.recipe.photos || [], backLabel: "Zurück zum Baukasten",
    apply: (r) => {                                             // ein Schritt für „Rückgängig“
      if (el("root").classList.contains("hidden") || !r?.bodies?.length || !no) return;
      const keep = Object.fromEntries(["photos", "site", "name", "category", "replaces", "quality"].filter((k) => k in P.recipe).map((k) => [k, P.recipe[k]]));
      remember();
      P.recipe = { ...structuredClone(r), ...keep };
      P.body = P.recipe.bodies.some((b) => b.id === P.body) ? P.body : P.recipe.bodies[0].id;
      P.face = null; P.item = -1; P.vertex = null;
      renderPanels(); buttons(); G.kit.sync(); refresh();
    } });
}
async function save() {
  G.kit.cancel();
  P.recipe.name = el("name").value.trim();
  if (!P.recipe.name) { el("name").focus(); alert("Bitte oben einen Namen eingeben."); return null; }
  busy(true, "Modell und Texturen werden geschrieben …");
  try {
    if (P.ctx.write) { const item = await P.ctx.write(P.recipe); P.dirty = false; return item; }      // eine Landmarken-Gruppe verteilt der Server selbst
    const d = await api("/api/photo_save", { recipe: P.recipe, id: P.id, draft: !!P.ctx.draft });
    P.id = d.item.id; P.dirty = false;
    await loadLibrary();
    if (S.project && !P.ctx.draft) {          // schon eingesetzte Exemplare auf die neue Größe bringen
      let n = 0;
      for (const b of S.project.buildings) {
        if ((b.obj || "").split("/")[1] !== d.item.id) continue;
        let [lon, lat] = ringCenter(b.ring), h = currentHeading(b);
        const s = d.item.site;
        if (s && s.icao === S.project.icao && Math.hypot((s.lon - lon) * metersPerDeg(lat)[0], (s.lat - lat) * metersPerDeg(lat)[1]) < 15) { lon = s.lon; lat = s.lat; h = s.heading; }
        Object.assign(b, { ring: placeLocal(d.item.ring, lon, lat, h), heading: h, height_m: d.item.height_m, obj: d.item.obj }); n++;
      }
      if (n) { drawBuildings(); setDirty(); }
      window.AB3D?.refresh(S.project);
    }
    const low = d.scale < 0.95 ? ` Für volle Schärfe ist das Gebäude zu groß, die Texturen haben ${Math.round(d.scale * 100)} % der gewünschten Auflösung.` : "";
    logLine(`„${d.item.name}“ ${P.ctx.draft ? "gemerkt" : "in der eigenen Bibliothek gespeichert"} (${d.triangles} Dreiecke, Textur ${d.texture.join(" × ")}).${low}`);
    return d.item;
  } catch (e) { alert(e.message); return null; }
  finally { busy(false); }
}
// „Änderung übernehmen“: speichern, schließen und an den Aufrufer geben bzw. einsetzen
async function take() {
  const item = await save();
  if (!item) return;
  const recipe = P.recipe, done = P.ctx.onSave;
  if (done) { close(); return done(item, recipe); }
  if (P.fromLibrary || !S.project) return close();
  if (siteHere()) {
    try {
      const d = await api("/api/photo_place", { project: S.project, id: item.id, replaces: recipe.replaces });
      close(); applyReplacement(d); selectBuilding(d.building.id, true);
      logLine(`„${item.name}“ steht jetzt an seinem Standort. ${d.exclude.length} Gebäude der Karte werden dafür weggelassen.`);
    } catch (e) { alert(e.message); }
    return;
  }
  close();
  if (!document.getElementById("viewer").classList.contains("hidden")) window.AB3D.close();
  startPlacing({ pts: item.ring, heading: 0, body: { library: item.id }, name: item.name });
}
el("name").addEventListener("change", () => { P.recipe.name = el("name").value.trim(); P.dirty = true; });
el("category").addEventListener("change", () => { P.recipe.category = el("category").value; P.dirty = true; });
el("quality").addEventListener("change", () => { P.recipe.quality = el("quality").value; P.dirty = true; });
el("undo").addEventListener("click", () => history("undo", "redo"));
el("redo").addEventListener("click", () => history("redo", "undo"));
el("save").addEventListener("click", take);
el("discard").addEventListener("click", leave);
el("close").addEventListener("click", leave);
el("claude").addEventListener("click", askClaude);
el("frame").addEventListener("click", () => frame());
el("top").addEventListener("click", () => frame(true));
el("hint-x").addEventListener("click", () => { el("hint").classList.add("hidden"); localStorage.setItem("pbHint", "aus"); });
el("file").addEventListener("change", (e) => { const f = [...e.target.files]; e.target.value = ""; if (f.length) addFiles(f); });
el("root").addEventListener("dragover", (e) => e.preventDefault());
el("root").addEventListener("drop", (e) => { e.preventDefault(); const f = [...e.dataTransfer.files]; if (f.length) addFiles(f); });
for (const b of document.querySelectorAll("[data-pb-add]")) b.addEventListener("click", () => addBody(b.dataset.pbAdd));
// Pfeiltaste: Körper in die Richtung rücken, die auf dem Schirm dorthin zeigt
function nudge(dir, step) {
  const b = curBody(), v = G.camera.getWorldDirection(new THREE.Vector3());
  if (!b) return;
  const flat = Math.hypot(v.x, v.z) > 1e-3 ? [v.x, -v.z] : [0, 1];
  const up = Math.abs(flat[0]) > Math.abs(flat[1]) ? [Math.sign(flat[0]), 0] : [0, Math.sign(flat[1])], right = [up[1], -up[0]];
  const dx = (right[0] * dir[0] - up[0] * dir[1]) * step, dy = (right[1] * dir[0] - up[1] * dir[1]) * step;
  change(() => { b.x = round((b.x || 0) + dx); b.y = round((b.y || 0) + dy); });
  G.kit.shift(b.id, dx, dy);
}
document.addEventListener("keydown", (e) => {
  if (el("root").classList.contains("hidden") || !$("#texedit").classList.contains("hidden") || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)
    || e.target.isContentEditable || !$("#busy").classList.contains("hidden")) return;
  const k = e.key.toLowerCase(), it = curItem(), d = { arrowleft: [-1, 0], arrowright: [1, 0], arrowup: [0, -1], arrowdown: [0, 1] }[k];
  const ctrl = e.ctrlKey || e.metaKey;
  if (k === "escape" && G.kit.dragging) { e.preventDefault(); G.kit.cancel(); }
  else if (G.kit.dragging) return;
  else if (ctrl && k === "z") { e.preventDefault(); history(e.shiftKey ? "redo" : "undo", e.shiftKey ? "undo" : "redo"); }
  else if (ctrl && k === "y") { e.preventDefault(); history("redo", "undo"); }
  else if (ctrl && k === "d") { e.preventDefault(); duplicate(); }
  else if (k === "delete") { e.preventDefault(); if (P.vertex !== null && curBody()?.shape === "poly") deleteCorner(); else removeBody(); }
  else if (d && el("mid").dataset.split !== "3d" && P.pane === "photo" && it?.type === "photo" && !it.raw && P.corner !== null) {
    e.preventDefault();
    const n = e.shiftKey ? 10 : 1;
    change(() => { const q = curItem().quad[P.corner]; q[0] += d[0] * n; q[1] += d[1] * n; }, false); renderItem(); drawPane();
  } else if (d && !ctrl && !e.altKey) { e.preventDefault(); nudge(d, e.shiftKey ? 0.1 : 0.5); }
});
window.addEventListener("beforeunload", (e) => { if (P.dirty) { e.preventDefault(); e.returnValue = ""; } });

window.AB_photo = {
  async edit(id, ctx) {
    try {
      const d = await api("/api/photo_open", { id });
      if (d.retouched && !confirm("Die fertige Textur dieses Gebäudes wurde im Textur-Editor verändert. Beim Speichern hier entsteht sie neu und diese Änderungen gehen verloren. Trotzdem öffnen?")) return;
      await open(d, id, ctx, true);
    } catch (e) { alert(e.message); }
  },
  async adopt(d, ctx) { if (await open(d, d.id || null, ctx) !== false) P.dirty = !ctx?.back; },     // Vorlage aus der automatischen Erzeugung
  state: P,
};
