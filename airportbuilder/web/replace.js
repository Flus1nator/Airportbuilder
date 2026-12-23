/* 3D-Vorschau: angeklicktes Gebäude durch eines aus der Bibliothek ersetzen, drehen und verschieben. */
"use strict";

const RP = { sel: null, undo: [], timer: 0, no: 0, models: [] };      // sel = {data, target} aus viewer.js
const RP_MAX = 60;                                                    // Modelle je Liste mit Vorschaubild

function rpRemember() {
  RP.undo.push(JSON.stringify({ buildings: S.project.buildings, choices: S.project.base.choices || {}, imports: S.project.imports || [] }));
  if (RP.undo.length > 30) RP.undo.shift();
  $("#v-undo").classList.remove("hidden");
}
function rpRedraw() {
  if (S.selected && !findB(S.selected)) selectBuilding(null);
  drawBuildings(); drawImports(); renderImports(); setDirty();
}
$("#v-undo").addEventListener("click", () => {
  const last = RP.undo.pop();
  if (!last) return;
  const d = JSON.parse(last);
  S.project.buildings = d.buildings; S.project.base.choices = d.choices; S.project.imports = d.imports;
  $("#v-undo").classList.toggle("hidden", !RP.undo.length);
  rpRedraw();
  window.AB3D.reload(S.project, null);
});
window.AB_forgetUndo = () => { RP.undo = []; $("#v-undo").classList.add("hidden"); };

const rpBuilding = () => RP.sel?.target?.building && findB(RP.sel.target.building);

// viewer.js meldet jede neue Auswahl
window.AB_onSelect = (sel) => {
  RP.sel = sel;
  const b = rpBuilding();
  $("#v-info-replace").classList.toggle("hidden", !sel?.target);
  $("#v-info-photo").classList.toggle("hidden", !sel?.target);
  $("#v-info-back").classList.toggle("hidden", !b?.instead?.length);
  $("#v-info-place").classList.toggle("hidden", !b);
  if (!$("#v-pick").classList.contains("hidden")) rpShowTarget();
};

// ------------------------------------------------------------------ Auswahlliste
function rpShowTarget() {
  $("#v-pick-target").textContent = RP.sel?.target ? `Ersetzt wird: ${RP.sel.data.label}` : "Bitte zuerst ein Gebäude in der 3D-Ansicht anklicken.";
  $$("#v-pick-list [data-use]").forEach((x) => { x.disabled = !RP.sel?.target; });
}
const rpSeen = new IntersectionObserver((entries) => {
  for (const en of entries) {
    if (!en.isIntersecting) continue;
    rpSeen.unobserve(en.target);
    const el = en.target, lib = LIB.items.find((i) => i.id === el.dataset.lib);
    const job = lib ? window.AB3D.thumb({ library: lib.id }, lib.obj || lib.facade)
      : window.AB3D.thumb({ path: el.dataset.path, height_m: Number(el.dataset.h) || 8 });
    job.then((src) => {
      if (src) { el.style.backgroundImage = `url(${src})`; el.textContent = ""; } else el.textContent = "Keine Vorschau";
    }).catch(() => { el.textContent = "Keine Vorschau"; });
  }
});
async function rpList() {
  const own = $("#v-pick-source").value === "own", q = $("#v-pick-filter").value.trim().toLowerCase(), no = ++RP.no;
  $("#v-pick-type").classList.toggle("hidden", own);
  let html, total;
  if (own) {
    const items = LIB.items.filter((i) => !q || `${i.name} ${i.type_text} ${i.origin || ""}`.toLowerCase().includes(q));
    total = items.length;
    html = items.map((i) => `<li><div class="thumb" data-lib="${esc(i.id)}">Vorschau …</div><div class="body">
      <div class="name">${esc(i.name)}</div><div class="muted small">${esc(i.type_text)} · ${esc(i.size_text)}</div>
      <button class="btn tiny primary" data-use="${esc(i.id)}">Hier einsetzen</button></div></li>`).join("");
    if (!html) html = `<li class="body muted small">${LIB.items.length ? "Kein Treffer." : "Deine Bibliothek ist noch leer. Speichere ein Gebäude mit „In Bibliothek speichern“ oder baue eines mit „Gebäude aus Fotos“."}</li>`;
  } else {
    const category = $("#v-pick-category").value, subtype = $("#v-pick-subtype").value;
    $("#v-pick-list").innerHTML = "<li class='body muted small'>Modelle werden gesucht …</li>";
    let d;
    try { d = await api("/api/facades", { category, subtype }); } catch (e) { d = { suggested: [] }; logLine("Modelle: " + e.message); }
    if (no !== RP.no) return;
    const list = d.suggested.filter((p) => !q || p.toLowerCase().includes(q)), h = S.subtypes[category]?.[subtype]?.height || S.heights[category] || 8;
    total = list.length;
    html = list.slice(0, RP_MAX).map((p) => `<li><div class="thumb" data-path="${esc(p)}" data-h="${h}">Vorschau …</div><div class="body">
      <div class="name small" title="${esc(p)}">${esc(shortPath(p).split("/").slice(-2).join("/"))}</div>
      <div class="muted small">${/\.fac$/i.test(p) ? "passt sich dem Grundriss an" : "feste Größe"}</div>
      <button class="btn tiny primary" data-use-path="${esc(p)}" data-use="">Hier einsetzen</button></div></li>`).join("")
      || "<li class='body muted small'>Kein Modell gefunden.</li>";
  }
  $("#v-pick-count").textContent = own || total <= RP_MAX ? `${total} Gebäude` : `${RP_MAX} von ${total}, bitte filtern`;
  $("#v-pick-list").innerHTML = html;
  $$("#v-pick-list .thumb").forEach((x) => rpSeen.observe(x));
  rpShowTarget();
}
function rpOpen() {
  if (!$("#v-pick-category").options.length) {
    $("#v-pick-category").innerHTML = Object.entries(S.categories).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
    $("#v-pick-category").value = "hangar"; fillSubtypes($("#v-pick-subtype"), "hangar", "");
  }
  if (!LIB.items.length) $("#v-pick-source").value = "xplane";
  const b = rpBuilding();
  if (b) { $("#v-pick-category").value = b.category; fillSubtypes($("#v-pick-subtype"), b.category, b.subtype); }
  $("#v-pick").classList.remove("hidden");
  rpList();
}
$("#v-info-replace").addEventListener("click", rpOpen);
$("#v-info-photo").addEventListener("click", () => {
  const b = rpBuilding(), own = b && LIB.items.find((i) => i.photo && i.id === (b.obj || "").split("/")[1]);
  if (own && confirm("Dieses Gebäude ist schon aus Fotos entstanden. Im Editor weiterbearbeiten?\nMit „Abbrechen“ wird es neu erzeugt.")) return window.AB_photo.edit(own.id);
  window.AB_auto.start({ target: RP.sel.target, from3d: true });
});
$("#v-pick-close").addEventListener("click", () => $("#v-pick").classList.add("hidden"));
$("#v-pick-source").addEventListener("change", rpList);
$("#v-pick-filter").addEventListener("input", () => { clearTimeout(RP.timer); RP.timer = setTimeout(rpList, 250); });
$("#v-pick-category").addEventListener("change", (e) => { fillSubtypes($("#v-pick-subtype"), e.target.value, ""); rpList(); });
$("#v-pick-subtype").addEventListener("change", rpList);

// ------------------------------------------------------------------ Austausch
function dropBuilding(id) {
  const b = findB(id);
  if (!b) return;
  if (S.selected === id) selectBuilding(null);
  S.project.buildings = S.project.buildings.filter((x) => x !== b);
}
// Antwort von /api/replace oder /api/photo_place auf das Projekt anwenden
function applyReplacement(d) {
  for (const id of d.remove || []) dropBuilding(id);
  for (const id of d.exclude || []) { const o = findB(id); if (o) o.excluded = true; }
  S.project.base.choices = { ...(S.project.base.choices || {}), ...(d.choices || {}) };
  if (d.import) impEdit(impEntry(d.import.id), `o:${d.import.index}`, true).state = "replaced";
  dropBuilding(d.building.id);
  S.project.buildings.push(d.building);
  rpRedraw();
}
$("#v-pick-list").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("[data-use]"), target = RP.sel?.target;
  if (!btn || !target || RP.busy) return;
  const what = btn.dataset.usePath ? { model: btn.dataset.usePath, category: $("#v-pick-category").value, subtype: $("#v-pick-subtype").value }
    : { library: btn.dataset.use };
  RP.busy = true;
  try {
    const d = await api("/api/replace", { project: S.project, target, ...what, fit: $("#v-pick-fit").checked });
    rpRemember(); applyReplacement(d);
    await window.AB3D.reload(S.project, d.building.id);
  } catch (e) { alert(e.message); }
  finally { RP.busy = false; }
});
$("#v-info-back").addEventListener("click", () => {
  const b = rpBuilding();
  if (!b?.instead?.length) return;
  rpRemember();
  let show = null;
  for (const x of b.instead) {
    const [kind, ...rest] = x.split(":"), key = rest.join(":");
    if (kind === "building") { const o = findB(key); if (o) { o.excluded = false; show = show || o.id; } }
    if (kind === "base") { delete S.project.base.choices[key]; show = "base:" + key; }
    if (kind === "import") {
      const e = impEntry(rest[0]);
      if (e) { delete impEdit(e, `o:${rest[1]}`, true).state; show = `imp:${rest[0]}:o:${rest[1]}`; }
    }
  }
  dropBuilding(b.id); rpRedraw();
  window.AB3D.reload(S.project, show);
});

// ------------------------------------------------------------------ Drehen und Verschieben
function rpChange(fn) {
  const b = rpBuilding();
  if (!b) return;
  if (!RP.timer3d) rpRemember();                       // mehrere schnelle Klicks sind ein Schritt
  fn(b);
  S.bLayers.get(b.id)?.setLatLngs(ringToLatLngs(b.ring));
  $("#v-place-heading").textContent = `${Math.round(currentHeading(b))}°`;
  setDirty();
  clearTimeout(RP.timer3d);
  RP.timer3d = setTimeout(() => { RP.timer3d = 0; window.AB3D.reload(S.project, b.id); }, 350);
}
$$("[data-v-turn]").forEach((x) => x.addEventListener("click", () => rpChange((b) => {
  const d = Number(x.dataset.vTurn), [lon, lat] = ringCenter(b.ring), from = currentHeading(b);
  b.ring = placeLocal(toLocal(b.ring), lon, lat, d);
  b.heading = Math.round(((from + d) % 360 + 360) % 360 * 10) / 10;
})));
$$("[data-v-move]").forEach((x) => x.addEventListener("click", (ev) => rpChange((b) => {
  const [e, n] = x.dataset.vMove.split(",").map(Number), k = ev.shiftKey ? 5 : 0.5, [mx, my] = metersPerDeg(b.ring[0][1]);
  b.ring = b.ring.map(([lon, lat]) => [lon + e * k / mx, lat + n * k / my]);
})));
