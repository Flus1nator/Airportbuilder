/* Gebäude aus Fotos: Baukörper anlegen, Fotoausschnitte auf die Flächen legen, in der Bibliothek speichern.
   Gerechnet wird im Programm selbst (photomodel.py, phototex.py), hier entstehen Vorlage und Ansicht. */
import * as THREE from "./vendor/three/three.module.min.js";
import { OrbitControls } from "./vendor/three/OrbitControls.js";
import { geometry } from "./viewer.js";

const MATS = { putz: "Putz", farbe: "Glatte Farbe", trapez: "Trapezblech", well: "Wellblech / Welleternit", ziegel: "Ziegelmauerwerk",
  beton: "Beton", holz: "Holzbretter", glas: "Glas", pappe: "Dachpappe", dachziegel: "Dachziegel" };
const ITEMS = { photo: "Fotoausschnitt", window: "Fenster", gate: "Tor", door: "Tür", text: "Schrift", area: "Farbfläche" };
const BASE = { wall: ["putz", "#e6e3dc"], roof: ["pappe", "#55585c"], edge: ["farbe", "#4a4d52"], soffit: ["farbe", "#c9c7c0"], rail: ["farbe", "#3a3d42"] };
const CORNERS = ["unten links", "unten rechts", "oben rechts", "oben links"];
const P = { recipe: null, id: null, scene: null, body: null, face: null, item: -1, undo: [], redo: [], dirty: false, no: 0, timer: 0,
  neighbors: [], photo: null, images: new Map(), view: null, pane: "photo", drag: null, fview: null, tex: new Map() };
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
  buttons(); refreshSoon();
}
function history(from, to) {
  if (!P[from].length) return;
  P[to].push(JSON.stringify(P.recipe));
  P.recipe = JSON.parse(P[from].pop());
  P.dirty = true;
  if (!curBody()) { P.body = P.recipe.bodies[0]?.id; P.face = null; }
  if (!curItem()) P.item = -1;
  renderPanels(); buttons(); refresh();
}
function buttons() {
  el("undo").disabled = !P.undo.length; el("redo").disabled = !P.redo.length;
  el("place").textContent = siteHere() ? "Speichern und am Standort einsetzen" : "Speichern und einsetzen";
  el("place").classList.toggle("hidden", !S.project);
}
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
function addBody(kind) {
  const a = curBody(), id = newId(), box = a ? P.scene?.faces.filter((f) => f.key.startsWith(a.id + "/")) : [];
  let top = 0, right = 0;
  for (const f of box || []) for (let i = 0; i < f.pos.length; i += 3) { top = Math.max(top, f.pos[i + 1]); right = Math.max(right, f.pos[i]); }

  const on = { x: a?.x || 0, y: a?.y || 0, z: round(top) }, flat = { type: "flat", h: 1.5, dir: 0, over: 0.2, thick: 0.2 };
  const b = {
    box: { name: "Quader", shape: "box", l: 8, w: 8, h: 4, x: round(right + 4), y: a?.y || 0, z: 0, roof: flat },
    round: { name: "Rundbau", shape: "round", w: 7, l: 12, h: 6, x: round(right + 3.5), y: a?.y || 0, z: 0, roof: flat },
    cab: { name: "Kanzel", shape: "ngon", n: 8, d: 5, h: 2.8, top: 1.2, ...on, roof: { ...flat, over: 0.15 },
      faces: Object.fromEntries([0, 1, 2, 3, 4, 5, 6, 7].map((i) => [`w${i}`, i ? { same: `${id}/w0` }
        : { mat: "farbe", color: "#2f3a35", items: [{ type: "window", rect: [0.12, 0.7, 2.25, 1.7], cols: 1, rows: 1, color: "#2f3a35", color2: "#26343a", frame: 0.05 }] }])) },
    deck: { name: "Umlauf", shape: "ngon", n: 8, d: 7, h: 0.15, ...on, roof: { ...flat, over: 0, thick: 0.05 }, rail: { h: 1, out: -0.05 },
      faces: { w0: { mat: "farbe", color: "#4a4d52" } } },
    tube: { name: "Zylinder", shape: "ngon", n: 24, d: 6, h: 8, x: round(right + 3), y: a?.y || 0, z: 0, roof: flat },
    mast: { name: "Mast", shape: "ngon", n: 6, d: 0.08, h: 4, ...on, roof: { ...flat, over: 0, thick: 0.01 }, faces: { w0: { mat: "farbe", color: "#c8ccd0" } } },
  }[kind];
  change(() => { P.recipe.bodies.push({ faces: {}, ...b, id, rot: b.rot ?? 0 }); P.body = id; P.face = null; P.item = -1; });
}
function renderBodies() {
  el("bodies").replaceChildren(...P.recipe.bodies.map((b) => make("li", { className: b.id === P.body ? "selected" : "", on: { click: () => selectFace(b.id, null) } },
    make("span", { className: "grow", textContent: b.name || b.id }),
    button(b.hidden ? "◌" : "●", (e) => { e.stopPropagation(); change(() => { b.hidden = !b.hidden; }); }, "btn tiny", b.hidden ? "Einblenden (wird sonst nicht gebaut)" : "Ausblenden und nicht bauen"))));
  const b = curBody(), box = el("body");
  if (!b) { box.replaceChildren(); return; }
  const id = b.id, set = (k) => (v) => { bodyOf(id)[k] = v; }, roof = b.roof ||= { type: "flat", h: 1.5, dir: 0, over: 0.3, thick: 0.2 };
  const setR = (k) => (v) => { bodyOf(id).roof[k] = k === "dir" ? Number(v) : v; };
  const size = { box: () => [field("Breite vorne (m)", b.l, set("l"), { min: 0.05 }), field("Tiefe (m)", b.w, set("w"), { min: 0.05 })],
    round: () => [field("Breite (m)", b.w, set("w"), { min: 0.1 }), field("Tiefe gesamt (m)", b.l, set("l"), { min: 0.1 })],
    ngon: () => [field("Durchmesser (m)", b.d, set("d"), { min: 0.02 }), field("Ecken", b.n, set("n"), { min: 3, max: 48, step: 1 })],
    poly: () => [make("div", { className: "muted small", textContent: `Grundriss von der Karte, ${b.pts?.length} Ecken` })] }[b.shape]();
  const slope = ["shed", "gable", "arch"].includes(roof.type);
  const dirs = roof.type === "shed" ? { 0: "steigt nach hinten", 90: "steigt nach rechts", 180: "steigt nach vorne", 270: "steigt nach links" }
    : { 0: "First quer (links–rechts)", 90: "First längs (vorne–hinten)" };
  fill(box,
    field("Name", b.name || "", set("name"), { text: true }),
    grid(...size, field("Höhe (m)", b.h, set("h"), { min: 0.01 }), field("Unterkante (m)", b.z || 0, set("z"), { min: -50 }),
      field("Lage rechts (m)", b.x || 0, set("x")), field("Lage hinten (m)", b.y || 0, set("y")),
      field("Drehung (°)", b.rot || 0, set("rot"), { step: 1, min: -360, max: 360 }),
      b.shape === "round" ? null : field("Oben breiter (Faktor)", b.top ?? 1, set("top"), { step: 0.05, min: 0.02, max: 10, title: "1 = senkrechte Wände, 1,2 = nach außen geneigte Kanzel" })),
    make("div", { className: "pb-head", textContent: "Dach" }),
    grid(field("Form", roof.type, setR("type"), { options: { flat: "Flach", shed: "Pultdach", gable: "Satteldach", arch: "Tonnendach", none: "Kein Dach" } }),
      slope ? field("Dachhöhe (m)", roof.h, setR("h"), { min: 0 }) : null,
      slope ? field("Richtung", String(roof.type === "shed" ? roof.dir : roof.dir % 180), setR("dir"), { options: dirs }) : null,
      roof.type === "none" ? null : field("Überstand (m)", roof.over, setR("over"), { min: 0, max: 10 }),
      roof.type === "none" ? null : field("Dicke (m)", roof.thick, setR("thick"), { min: 0, max: 5, step: 0.05 })),
    field("Geländer auf dem Dach", !!b.rail, (v) => { bodyOf(id).rail = v ? { h: 1, out: -0.1 } : null; }, { check: true }),
    b.rail ? grid(field("Geländerhöhe (m)", b.rail.h, (v) => { bodyOf(id).rail.h = v; }, { min: 0.2, max: 5 }),
      field("Nach außen (m)", b.rail.out, (v) => { bodyOf(id).rail.out = v; }, { min: -20, max: 10 })) : null,
    make("div", { className: "row wrap" },
      button("Verdoppeln", () => change(() => {
        const c = structuredClone(bodyOf(id)); c.id = newId(); c.name = `${c.name || "Baukörper"} (Kopie)`; c.x = round((c.x || 0) + 2);
        for (const s of Object.values(c.faces || {})) if (s.same?.startsWith(id + "/")) s.same = c.id + s.same.slice(id.length);
        P.recipe.bodies.push(c); P.body = c.id; P.face = null; P.item = -1;
      })),
      button("Löschen", () => {
        if (P.recipe.bodies.length < 2) return alert("Mindestens ein Baukörper muss bleiben.");
        change(() => { P.recipe.bodies = P.recipe.bodies.filter((x) => x.id !== id); P.body = P.recipe.bodies[0].id; P.face = null; P.item = -1; });
      }, "btn tiny danger")));
  const near = P.neighbors.filter((n) => !P.recipe.replaces?.includes(n.id));
  el("near").classList.toggle("hidden", !near.length);
  el("near-list").replaceChildren(...near.map((n) => make("li", {}, make("span", { className: "grow small", textContent: n.label }),
    button("＋", () => change(() => {
      const nb = { ...structuredClone(n.body), id: newId() };
      P.recipe.bodies.push(nb); P.recipe.replaces = [...(P.recipe.replaces || []), n.id]; P.body = nb.id; P.face = null; P.item = -1;
    }), "btn tiny", "Als Baukörper übernehmen; das Gebäude der Karte wird beim Einsetzen weggelassen"))));
}

// ------------------------------------------------------------------ Rechte Seite: Fläche
function selectFace(body, key, item = -1) {
  P.body = body; P.face = key;
  const items = key ? spec(key).items || [] : [];
  P.item = item >= 0 ? item : items.length ? 0 : -1;
  const it = curItem();
  if (it) { P.pane = it.type === "photo" ? "photo" : "face"; if (it.photo) showPhoto(it.photo); }
  renderPanels(); highlight(); drawPane();
}
function renderFace() {
  const box = el("face"), f = curFace(), key = P.face;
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
  if (last) { showPhoto(last); P.pane = "photo"; }
  renderPhotos(); buttons(); drawPane();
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
for (const b of document.querySelectorAll("[data-pb-split]")) b.addEventListener("click", () => {
  el("mid").dataset.split = b.dataset.pbSplit;
  document.querySelectorAll("[data-pb-split]").forEach((x) => x.classList.toggle("active", x === b));
  resize();
});

// ------------------------------------------------------------------ 3D-Ansicht
function init3D() {
  G.renderer = new THREE.WebGLRenderer({ antialias: true });
  G.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  G.renderer.toneMapping = THREE.ACESFilmicToneMapping;
  G.renderer.shadowMap.enabled = true;
  el("3d").appendChild(G.renderer.domElement);
  G.scene = new THREE.Scene(); G.scene.background = new THREE.Color("#9fb7cf");
  G.camera = new THREE.PerspectiveCamera(40, 1, 0.1, 3000);
  G.controls = new OrbitControls(G.camera, G.renderer.domElement);
  G.controls.maxPolarAngle = Math.PI * 0.52;
  G.scene.add(new THREE.HemisphereLight("#dfe9f5", "#7d8378", 1.5));
  const sun = new THREE.DirectionalLight("#fff4e0", 2.1);
  sun.position.set(-40, 70, 55); sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -0.0006; sun.shadow.normalBias = 0.05;
  Object.assign(sun.shadow.camera, { left: -60, right: 60, top: 60, bottom: -60, near: 1, far: 260 });
  G.scene.add(sun);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(2000, 2000), new THREE.MeshStandardMaterial({ color: "#77796f", roughness: 1 }));
  floor.rotation.x = -Math.PI / 2; floor.position.y = -0.03; floor.receiveShadow = true;
  const lines = new THREE.GridHelper(100, 20, "#5d6058", "#6a6d64"); lines.position.y = -0.01;
  G.model = new THREE.Group();
  G.scene.add(floor, lines, G.model);
  const c = document.createElement("canvas"); c.width = 512; c.height = 128;
  const g = c.getContext("2d"); g.font = "bold 90px sans-serif"; g.fillStyle = "#fff"; g.textAlign = "center"; g.fillText("VORNE", 256, 95);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  G.front = new THREE.Mesh(new THREE.PlaneGeometry(6, 1.5), new THREE.MeshBasicMaterial({ map: t, transparent: true, opacity: 0.8 }));
  G.front.rotation.x = -Math.PI / 2; G.scene.add(G.front);
  let down = null;
  const dom = G.renderer.domElement;
  dom.addEventListener("pointerdown", (e) => { down = [e.clientX, e.clientY]; });
  dom.addEventListener("pointerup", (e) => {
    if (!down || e.button || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4) return;
    const r = dom.getBoundingClientRect(), ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, 1 - ((e.clientY - r.top) / r.height) * 2), G.camera);
    const hit = ray.intersectObjects(G.model.children)[0];
    if (hit) selectFace(hit.object.userData.key.split("/")[0], hit.object.userData.key);
  });
}
function loop() { G.raf = requestAnimationFrame(loop); G.controls.update(); G.renderer.render(G.scene, G.camera); }
function resize() {
  if (el("root").classList.contains("hidden") || !G.renderer) return;
  const w = el("3d").clientWidth, h = el("3d").clientHeight;
  if (w && h) { G.renderer.setSize(w, h); G.camera.aspect = w / h; G.camera.updateProjectionMatrix(); }
  P.view = null; drawPane();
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
async function refresh(frame = false) {
  clearTimeout(P.timer);
  const no = ++P.no;
  el("status").textContent = "Wird berechnet …";
  let sc;
  try { sc = await api("/api/photo_scene", { recipe: P.recipe }); }
  catch (e) { if (no === P.no) el("status").textContent = e.message; return; }
  if (no !== P.no || !P.recipe) return;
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
  if (frame === true) {
    const r = Math.max(w, d, h, 4);
    G.controls.target.set(cx, h * 0.4, -cy);
    G.camera.position.set(cx + r * 0.55, h * 0.4 + r * 0.6, -cy + r * 1.35);
  }
  highlight(); renderFace(); drawPane();
  el("status").textContent = [`${num(w, 1)} × ${num(d, 1)} m, ${num(h, 1)} m hoch`, ...sc.problems].join(" · ");
}

// ------------------------------------------------------------------ Öffnen, Schließen, Speichern
async function open(d, id = null) {
  if (!G.renderer) init3D();
  Object.assign(P, { recipe: d.recipe, id, neighbors: d.neighbors || [], scene: null, body: d.recipe.bodies[0].id, face: null, item: -1, undo: [], redo: [],
    dirty: false, photo: null, view: null, pane: "photo", corner: null });
  P.recipe.photos ||= [];
  el("name").value = P.recipe.name || "";
  el("category").innerHTML = Object.entries(S.categories).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
  el("category").value = P.recipe.category || "generic";
  el("quality").value = P.recipe.quality === "2048" ? "2048" : "4096";
  const top = document.querySelector(".topbar"), foot = document.querySelector(".logbar"), root = el("root");
  root.style.top = top.offsetHeight + "px"; root.style.bottom = foot.offsetHeight + "px";
  root.classList.remove("hidden");
  if (P.recipe.photos[0]) showPhoto(P.recipe.photos[0].id);
  renderPanels(); buttons(); resize();
  if (!G.raf) loop();
  await refresh(true);
}
function close() {
  if (P.dirty && !confirm("Nicht gespeicherte Änderungen am Gebäude verwerfen?")) return;
  el("root").classList.add("hidden");
  cancelAnimationFrame(G.raf); G.raf = 0; P.no++; P.dirty = false;
}
async function save() {
  P.recipe.name = el("name").value.trim();
  if (!P.recipe.name) { el("name").focus(); alert("Bitte oben einen Namen eingeben."); return null; }
  busy(true, "Modell und Texturen werden geschrieben …");
  try {
    const d = await api("/api/photo_save", { recipe: P.recipe, id: P.id });
    P.id = d.item.id; P.dirty = false;
    await loadLibrary();
    if (S.project) {                          // schon eingesetzte Exemplare auf die neue Größe bringen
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
    logLine(`„${d.item.name}“ in der eigenen Bibliothek gespeichert (${d.triangles} Dreiecke, Textur ${d.texture.join(" × ")}).${low}`);
    el("status").textContent = "Gespeichert." + low;
    return d.item;
  } catch (e) { alert(e.message); return null; }
  finally { busy(false); }
}
async function place() {
  const item = await save();
  if (!item) return;
  if (siteHere()) {
    try {
      const d = await api("/api/photo_place", { project: S.project, id: item.id, replaces: P.recipe.replaces });
      applyReplacement(d); close(); selectBuilding(d.building.id, true);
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
el("save").addEventListener("click", save);
el("place").addEventListener("click", place);
el("close").addEventListener("click", close);
el("file").addEventListener("change", (e) => { const f = [...e.target.files]; e.target.value = ""; if (f.length) addFiles(f); });
el("root").addEventListener("dragover", (e) => e.preventDefault());
el("root").addEventListener("drop", (e) => { e.preventDefault(); const f = [...e.dataTransfer.files]; if (f.length) addFiles(f); });
for (const b of document.querySelectorAll("[data-pb-add]")) b.addEventListener("click", () => addBody(b.dataset.pbAdd));
document.addEventListener("keydown", (e) => {
  if (el("root").classList.contains("hidden") || !$("#texedit").classList.contains("hidden") || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
  const k = e.key.toLowerCase(), it = curItem(), d = { arrowleft: [-1, 0], arrowright: [1, 0], arrowup: [0, -1], arrowdown: [0, 1] }[k];
  if ((e.ctrlKey || e.metaKey) && k === "z") { e.preventDefault(); history("undo", "redo"); }
  else if ((e.ctrlKey || e.metaKey) && k === "y") { e.preventDefault(); history("redo", "undo"); }
  else if (d && P.pane === "photo" && it?.type === "photo" && !it.raw && P.corner !== null) {
    e.preventDefault();
    const n = e.shiftKey ? 10 : 1;
    change(() => { const q = curItem().quad[P.corner]; q[0] += d[0] * n; q[1] += d[1] * n; }, false); renderItem(); drawPane();
  }
});
window.addEventListener("beforeunload", (e) => { if (P.dirty) { e.preventDefault(); e.returnValue = ""; } });

window.AB_photo = {
  async start(building) {
    try { await open(await api("/api/photo_start", building ? { project: S.project, building } : {})); if (building) P.dirty = true; }
    catch (e) { alert(e.message); }
  },
  async edit(id) {
    try {
      const d = await api("/api/photo_open", { id });
      if (d.retouched && !confirm("Die fertige Textur dieses Gebäudes wurde im Textur-Editor verändert. Beim Speichern hier entsteht sie neu und diese Änderungen gehen verloren. Trotzdem öffnen?")) return;
      await open(d, id);
    } catch (e) { alert(e.message); }
  },
  async adopt(d) { await open(d); P.dirty = true; },              // Vorlage aus der automatischen Erzeugung
  state: P,
};
