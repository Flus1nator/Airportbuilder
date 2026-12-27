/* Umgebung: eigene Baumflächen zeichnen und einstellen, Anflugschneisen auf der Karte, Umkreis für Bäume. */

const TR = { selected: null, info: { approaches: [], areas: {}, kinds: {}, library: [] }, layers: new Map(), no: 0, timer: 0 };

function treeCfg() {
  const t = S.project.trees = S.project.trees || {};
  t.areas = t.areas || []; t.radius_km = t.radius_km || 3;
  return t;
}
const treeArea = () => treeCfg().areas.find((a) => a.id === TR.selected);
const metres = (v) => Number(v).toLocaleString("de", { maximumFractionDigits: 1 });

window.AB_trees = {
  // ohne Wert: abfragen, mit Wert: setzen. Karte und 3D-Vorschau teilen sich den Umkreis
  radius(km) {
    if (km && km !== treeCfg().radius_km) { treeCfg().radius_km = km; setDirty(); drawTreeForm(); }
    return treeCfg().radius_km;
  },
  open() { TR.selected = null; drawTrees2D(); loadTreeInfo(); },
};

async function loadTreeInfo() {
  const no = ++TR.no;
  let d;
  try { d = await api("/api/tree_areas", { icao: S.project.icao, trees: treeCfg() }); } catch (e) { return logLine("Baumflächen: " + e.message); }
  if (no !== TR.no || !S.project) return;
  TR.info = d;
  drawTrees2D();
}
function treesChanged(redraw = true) {
  setDirty();
  if (redraw) drawTrees2D();
  clearTimeout(TR.timer);
  TR.timer = setTimeout(() => S.project && loadTreeInfo(), 250);
}

function treeText(a) {
  const ha = TR.info.areas[a.id]?.ha, size = ha === undefined ? "" : `${metres(ha)} ha, `;
  if (a.kind === "none") return size + "kein Bewuchs";
  return `${size}${a.kind === "library" ? a.library.split("/").pop() || "Waldart wählen" : TR.info.kinds[a.kind] || ""}, höchstens ${metres(a.max_h)} m`;
}

const inSurroundings = () => NAV.area === "airport" && NAV.step.airport === "surroundings";
function drawTrees2D() {
  treeGroup.clearLayers(); TR.layers.clear();
  if (!S.project) return;
  const active = inSurroundings();
  if (active) for (const s of TR.info.approaches) {
    L.polygon(s.ring.map(([x, y]) => [y, x]), { color: "#ffb52e", weight: 1.5, fillColor: "#ffb52e", fillOpacity: .18, interactive: false, pmIgnore: true }).addTo(treeGroup);
  }
  for (const a of treeCfg().areas) {
    const none = a.kind === "none", sel = active && a.id === TR.selected;
    const l = L.polygon(a.ring.map(([x, y]) => [y, x]), { color: none ? "#e8e8e8" : "#6ee797", weight: sel ? 3 : 1.5, dashArray: none ? "6 5" : null, fillColor: none ? "#888" : "#3fae62", fillOpacity: .25, interactive: active }).addTo(treeGroup);
    l.bindTooltip(`${esc(a.name)}: ${esc(treeText(a))}`, { sticky: true });
    if (active) l.on("click", (e) => { L.DomEvent.stop(e); selectTree(a.id); });
    TR.layers.set(a.id, l);
    if (sel) {
      l.pm.enable({ allowSelfIntersection: false, draggable: true });
      l.on("pm:edit pm:dragend pm:vertexremoved", () => {
        const ring = l.getLatLngs()[0];
        if (ring.length < 3) return;
        a.ring = ring.map((p) => [p.lng, p.lat]);
        treesChanged(false);
      });
    }
  }
  drawTreeForm();
}
function selectTree(id) { TR.selected = id; drawTrees2D(); }

function drawTreeForm() {
  const cfg = treeCfg(), a = treeArea(), n = cfg.areas.length;
  $("#tr-list").innerHTML = cfg.areas.map((x) => `<li data-id="${esc(x.id)}" class="${x.id === TR.selected ? "selected" : ""}"><span class="sw" style="background:${x.kind === "none" ? "#999" : "#6ee797"}"></span>
    <span class="grow">${esc(x.name)}<br><span class="muted small">${esc(treeText(x))}</span></span><button class="btn tiny danger" data-act="del" title="Fläche entfernen, X-Plane setzt dort wieder seine eigenen Bäume">Entfernen</button></li>`).join("");
  $("#tr-radius").value = String(cfg.radius_km); $("#tr-trim").checked = !!cfg.trim;
  stepInfo("surroundings", [n && `${n} ${n === 1 ? "Baumfläche" : "Baumflächen"}`, cfg.trim && "Anflug frei", $("#opt-overlays").checked && "Mit Overlays für die Kachel"].filter(Boolean).join(", ") || "Optional", !!(n || cfg.trim || $("#opt-overlays").checked));
  $("#tr-edit").classList.toggle("hidden", !a);
  if (!a) return;
  const set = (id, v) => { if (document.activeElement !== $(id)) $(id).value = v; };
  $("#tr-kind").innerHTML = Object.entries({ ...TR.info.kinds, none: "Kein Bewuchs", library: "Aus der Bibliothek …" }).map(([k, t]) => `<option value="${k}">${esc(t)}</option>`).join("");
  $("#tr-kind").value = a.kind;
  $("#tr-lib").innerHTML = `<option value="">Bitte wählen</option>` + TR.info.library.map((v) => `<option>${esc(v)}</option>`).join("");
  $("#tr-lib").value = a.library || "";
  set("#tr-name", a.name); set("#tr-height", a.max_h); $("#tr-density").value = a.density;
  $("#tr-density-text").textContent = `Dichte: ${a.density} %`;
  $("#tr-lib-row").classList.toggle("hidden", a.kind !== "library");
  $("#tr-growth").classList.toggle("hidden", a.kind === "none");
  const limit = TR.info.areas[a.id]?.limit, max = Math.floor((limit ?? 0) * 2) / 2;
  $("#tr-hint").classList.toggle("hidden", limit === undefined || limit === null || a.max_h <= limit && a.max_h === max);
  if (limit === undefined || limit === null) return;
  $("#tr-hint").classList.toggle("over", a.max_h > limit);
  $("#tr-hint-text").textContent = max < 1 ? "Hier beginnt die Anflugfläche fast am Boden. Am besten „Kein Bewuchs“ wählen." : `Hier sind höchstens ${metres(max)} m möglich, ohne in die Anflugfläche zu ragen.`;
  $("#tr-set").textContent = max < 1 ? "Kein Bewuchs" : `${metres(max)} m setzen`;
  $("#tr-set").dataset.max = max;
}

$("#tr-draw").addEventListener("click", () => {
  if (!S.project) return alert("Bitte zuerst einen Airport öffnen.");
  stopEditing();
  S.drawFor = (pts) => {
    const ring = (Array.isArray(pts[0]) ? pts[0] : pts).map((p) => [p.lng, p.lat]), areas = treeCfg().areas;
    if (ring.length < 3) return;
    let n = areas.length + 1;
    while (areas.some((a) => a.name === `Fläche ${n}`)) n++;
    areas.push({ id: `t${Date.now()}`, name: `Fläche ${n}`, ring, kind: "leaf", library: "", density: 60, max_h: 15 });
    TR.selected = areas.at(-1).id;
    treesChanged();
  };
  map.pm.enableDraw("Polygon", { snappable: false, finishOn: "dblclick", templineStyle: { color: "#6ee797" }, hintlineStyle: { color: "#6ee797", dashArray: "5 5" } });
  hint("Ecken der Fläche anklicken, mit Doppelklick oder Klick auf den ersten Punkt abschließen. Esc bricht ab.");
});
$("#tr-list").addEventListener("click", (e) => {
  const li = e.target.closest("li");
  if (!li) return;
  if (e.target.dataset.act === "del") {
    treeCfg().areas = treeCfg().areas.filter((a) => a.id !== li.dataset.id);
    if (TR.selected === li.dataset.id) TR.selected = null;
    return treesChanged();
  }
  selectTree(li.dataset.id === TR.selected ? null : li.dataset.id);
  const l = TR.layers.get(li.dataset.id);
  if (TR.selected && l) map.fitBounds(l.getBounds(), { padding: [60, 60], maxZoom: 17, animate: false });
});
function treeInput(id, type, apply) {
  $(id).addEventListener(type, (e) => {
    const a = S.project && treeArea();
    if (a && apply(a, e.target.value) !== false) treesChanged();
  });
}
treeInput("#tr-name", "change", (a, v) => { a.name = v.trim() || a.name; });
treeInput("#tr-kind", "change", (a, v) => { a.kind = v; });
treeInput("#tr-lib", "change", (a, v) => { a.library = v; });
treeInput("#tr-density", "input", (a, v) => { a.density = Number(v); });
treeInput("#tr-height", "input", (a, v) => { const h = Number(v); if (!(h >= 1 && h <= 60)) return false; a.max_h = h; });
$("#tr-set").addEventListener("click", () => {
  const a = treeArea(), max = Number($("#tr-set").dataset.max);
  if (max < 1) a.kind = "none"; else a.max_h = max;
  treesChanged();
});
$("#tr-radius").addEventListener("change", (e) => S.project && AB_trees.radius(Number(e.target.value)));
$("#tr-trim").addEventListener("change", (e) => { if (S.project) { treeCfg().trim = e.target.checked; treesChanged(); } });
window.addEventListener("ab-nav", () => { if (S.project && TR.shown !== inSurroundings()) { TR.shown = inSurroundings(); drawTrees2D(); } });
