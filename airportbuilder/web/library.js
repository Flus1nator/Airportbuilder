/* Gebäude kopieren, drehen und einsetzen; eigene Bibliothek. */
"use strict";

const LIB = { items: [], clip: null };       // clip = {copy: Vorlage, heading}

function ringCenter(ring) {                  // Flächenschwerpunkt wie im Backend
  const [x0, y0] = ring[0];
  let a = 0, cx = 0, cy = 0;
  ring.forEach(([x1, y1], i) => {
    const [x2, y2] = ring[(i + 1) % ring.length];
    const k = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0);
    a += k; cx += (x1 - x0 + x2 - x0) * k; cy += (y1 - y0 + y2 - y0) * k;
  });
  return Math.abs(a) < 1e-18 ? ring[0] : [x0 + cx / (3 * a), y0 + cy / (3 * a)];
}
// Meter bei Kurs 0 -> Karte, im Uhrzeigersinn gedreht
function placeLocal(pts, lon, lat, heading) {
  const h = heading * Math.PI / 180, c = Math.cos(h), s = Math.sin(h), [mx, my] = metersPerDeg(lat);
  return pts.map(([x, y]) => [lon + (x * c + y * s) / mx, lat + (-x * s + y * c) / my]);
}
function toLocal(ring) {
  const [lon, lat] = ringCenter(ring), [mx, my] = metersPerDeg(lat);
  return ring.map(([x, y]) => [(x - lon) * mx, (y - lat) * my]);
}

// ------------------------------------------------------------------ Einsetzen per Klick
// S.ghost = {pts: Meter bei Kurs 0, heading, body: Auftrag für /api/place, name}
function startPlacing(g) {
  if (!S.project) return alert("Bitte zuerst einen Airport öffnen.");
  stopPlacing(); selectBuilding(null); map.pm.disableDraw(); S.placing = null; S.placingImport = null;
  g.layer = L.polygon([], { color: "#fff", weight: 2, dashArray: "4 4", fillColor: "#4f9dff", fillOpacity: 0.35, interactive: false }).addTo(map);
  S.ghost = g;
  map.boxZoom.disable();                       // sonst fängt der Kartenzoom Umschalt+Klick ab
  moveGhost(g.at || map.getCenter());
  hint(`„${g.name}“: Klick setzt das Gebäude, R dreht (Umschalt+R zurück), Umschalt+Klick setzt mehrere. Esc bricht ab.`);
}
function moveGhost(ll) {
  const g = S.ghost;
  if (!g) return;
  g.at = ll;
  g.layer.setLatLngs(ringToLatLngs(placeLocal(g.pts, ll.lng, ll.lat, g.heading)));
}
function stopPlacing() {
  if (!S.ghost) return;
  S.ghost.layer.remove(); S.ghost = null; map.boxZoom.enable(); hint("");
}
function addNewBuilding(b) {
  while (findB(b.id)) b.id += "x";
  S.project.buildings.push(b); addBuildingLayer(b); renderBuildingList(); setDirty();
}
async function dropGhost(ll, more) {
  const g = S.ghost;
  if (!more) stopPlacing();
  try {
    const d = await api("/api/place", { ...g.body, lon: ll.lng, lat: ll.lat, heading: g.heading });
    addNewBuilding(d.building);
    if (!more) selectBuilding(d.building.id);
  } catch (e) { alert(e.message); }
}
map.on("mousemove", (e) => moveGhost(e.latlng));

$("#btn-place").addEventListener("click", async () => {
  if (!S.project) return alert("Bitte zuerst einen Airport öffnen.");
  const category = $("#draw-category").value, subtype = $("#draw-subtype").value, c = map.getCenter();
  try {
    // einmal probehalber setzen: liefert die Größe des Modells
    const d = await api("/api/place", { category, subtype, lon: c.lng, lat: c.lat, heading: 0 });
    startPlacing({ pts: toLocal(d.building.ring), heading: 0, body: { category, subtype }, name: typeLabel(d.building) });
  } catch (e) { alert(e.message); }
});

// ------------------------------------------------------------------ Kopieren
async function copyTarget(target, place) {
  try {
    const d = await api("/api/copy", { project: S.project, target });
    LIB.clip = d;
    $("#btn-paste").classList.remove("hidden");
    if (d.saved) { logLine(`„${d.label}“ stammt aus einem Paket und liegt für die Kopie jetzt auch in der eigenen Bibliothek.`); loadLibrary(); }
    if (place) pasteClip();
    else logLine(`„${d.label}“ kopiert. Strg+V setzt die Kopie ein, auch an einem anderen Airport.`);
  } catch (e) { alert(e.message); }
}
function pasteClip() {
  const c = LIB.clip;
  if (c) startPlacing({ pts: c.copy.ring, heading: c.heading, body: { copy: c.copy }, name: c.label, at: S.mouse });
}
map.on("mousemove", (e) => { S.mouse = e.latlng; });
$("#be-copy").addEventListener("click", () => S.selected && copyTarget({ building: S.selected }, true));
$("#btn-paste").addEventListener("click", pasteClip);
document.addEventListener("keydown", (e) => {
  if (airportAway() || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || !$("#viewer").classList.contains("hidden")
    || !$("#texedit").classList.contains("hidden")) return;
  const key = e.key.toLowerCase();
  if (e.ctrlKey || e.metaKey) {
    if (key === "c" && S.selected && !String(getSelection())) { e.preventDefault(); copyTarget({ building: S.selected }, false); }
    if (key === "v" && LIB.clip && S.project) { e.preventDefault(); pasteClip(); }
  } else if (key === "r" && S.ghost) {
    S.ghost.heading = (S.ghost.heading + (e.shiftKey ? 345 : 15)) % 360;
    moveGhost(S.ghost.at);
  }
});

// ------------------------------------------------------------------ Ausrichtung
function currentHeading(b) { return b.heading ?? S.xp?.[b.id]?.heading ?? 0; }
function showHeading() {
  const b = S.project && findB(S.selected);
  if (b && document.activeElement !== $("#be-heading")) $("#be-heading").value = Math.round(currentHeading(b) * 10) / 10;
}
function turnTo(value) {
  const b = findB(S.selected);
  if (!b || !Number.isFinite(value)) return;
  stopEditing();
  const to = ((value % 360) + 360) % 360, [lon, lat] = ringCenter(b.ring);
  b.ring = placeLocal(toLocal(b.ring), lon, lat, to - currentHeading(b));
  b.heading = Math.round(to * 10) / 10;
  S.bLayers.get(b.id).setLatLngs(ringToLatLngs(b.ring));
  $("#be-heading").value = b.heading;
  setDirty();
}
$("#be-heading").addEventListener("change", (e) => turnTo(parseFloat(e.target.value)));
$$("[data-turn]").forEach((x) => x.addEventListener("click", () => turnTo(currentHeading(findB(S.selected)) + Number(x.dataset.turn))));

// ------------------------------------------------------------------ Eigene Bibliothek
const libName = (path) => LIB.items.find((i) => i.id === path.split("/")[1])?.name || path.split("/").pop();

async function loadLibrary() {
  try {
    const d = await api("/api/library", {});
    LIB.items = d.items;
    $("#lib-dir").textContent = d.dir;
  } catch (e) { logLine("Bibliothek: " + e.message); }
  renderLibrary();
}
const seen = new IntersectionObserver((entries) => {      // Bilder erst berechnen, wenn die Karte sichtbar ist
  for (const en of entries) {
    if (!en.isIntersecting) continue;
    seen.unobserve(en.target);
    const it = LIB.items.find((i) => i.id === en.target.dataset.thumb);
    if (!it || !window.AB3D) continue;
    window.AB3D.thumb({ library: it.id }, it.obj || it.facade).then((src) => {
      if (src) { en.target.style.backgroundImage = `url(${src})`; en.target.textContent = ""; }
      else en.target.textContent = "Keine Vorschau";
    });
  }
});
function renderLibrary() {
  const q = $("#lib-filter").value.trim().toLowerCase();
  const all = LIB.items.filter((i) => !i.draft), kinds = [["", "Alle"], ["building", "Gebäude"], ["landmark", "Landmarken"]], is = (i, k) => !k || (k === "landmark") === !!i.landmark;
  $("#lib-kinds").innerHTML = kinds.map(([k, t]) => `<button type="button" class="chip${(LIB.kind || "") === k ? " on" : ""}" data-kind="${k}" aria-pressed="${(LIB.kind || "") === k}">${t} (${all.filter((i) => is(i, k)).length})</button>`).join("");
  const items = all.filter((i) => is(i, LIB.kind)).filter((i) => !q || `${i.name} ${i.type_text} ${i.origin || ""}`.toLowerCase().includes(q));
  $("#lib-count").textContent = `${all.length} Einträge`;
  $("#lib-list").innerHTML = items.map((i) => `<li data-id="${esc(i.id)}">
    <div class="thumb" data-thumb="${esc(i.id)}">Vorschau …</div>
    <div class="body"><div class="name">${esc(i.name)}</div>
      <div class="muted small">${i.landmark ? "Landmarke" : esc(i.type_text)} · ${esc(i.size_text)}</div>
      ${i.origin ? `<div class="muted small">Aus: ${esc(i.origin)}</div>` : ""}
      <div class="row wrap"><button class="btn tiny primary" data-act="place">Einsetzen</button>
        ${i.photo ? '<button class="btn tiny" data-act="photo">Im Baukasten ändern</button>' : ""}
        <button class="btn tiny" data-act="texture">Textur bearbeiten</button>
        <button class="btn tiny" data-act="export" title="Als ZIP in den Download-Ordner legen">Als ZIP</button>
        <button class="btn tiny" data-act="rename">Umbenennen</button>
        <button class="btn tiny danger" data-act="delete">Löschen</button></div></div></li>`).join("")
    || `<li class="body muted small" style="padding:10px">${all.length ? "Kein Treffer." : "Noch nichts gespeichert."}</li>`;
  $$("#lib-list [data-thumb]").forEach((el) => seen.observe(el));
}
$("#lib-filter").addEventListener("input", renderLibrary);
$("#lib-kinds").addEventListener("click", (e) => { if (e.target.dataset.kind !== undefined) { LIB.kind = e.target.dataset.kind; renderLibrary(); } });
$("#lib-list").addEventListener("click", async (ev) => {
  const act = ev.target.dataset.act, it = LIB.items.find((i) => i.id === ev.target.closest("li")?.dataset.id);
  if (!act || !it) return;
  try {
    if (act === "place") return startPlacing({ pts: it.ring, heading: 0, body: { library: it.id }, name: it.name });
    if (act === "texture") return window.AB_texture({ library: it.id });
    if (act === "photo") return window.AB_photo.edit(it.id, { back: "Zurück zur Bibliothek" });
    if (act === "export") { const d = await api("/api/library_export", { id: it.id }); logLine(`„${it.name}“ gespeichert: ${d.path}`); alert(`Gespeichert unter\n${d.path}`); return; }
    if (act === "rename") {
      const name = prompt("Neuer Name", it.name);
      if (!name?.trim()) return;
      await api("/api/library_update", { id: it.id, name });
    }
    if (act === "delete") {
      const used = (S.project?.buildings || []).filter((b) => (b.obj || b.facade || "").split("/")[1] === it.id).length;
      if (!confirm(`„${it.name}“ aus der eigenen Bibliothek löschen?`
        + (used ? ` ${used} Gebäude in diesem Projekt verwenden es.` : "")
        + (it.copied ? " Projekte, die es verwenden, bekommen dann automatisch ein anderes Modell." : ""))) return;
      await api("/api/library_delete", { id: it.id });
      scheduleXpPreview();
    }
    await loadLibrary();
  } catch (e) { alert(e.message); }
});

$("#lib-photo").addEventListener("click", () => window.AB_auto?.start({ back: "Zurück zur Bibliothek" }));
$("#be-photo").addEventListener("click", () => {
  if (findB(S.selected)) window.AB_drafts.photos({ building: S.selected });
});
$("#lib-import").addEventListener("click", () => $("#lib-file").click());
$("#lib-file").addEventListener("change", (e) => {
  const f = e.target.files[0], r = new FileReader();
  e.target.value = "";
  if (!f) return;
  r.onerror = () => alert("Die Datei lässt sich nicht lesen.");
  r.onload = async () => {
    const d = await withBusy("Gebäude wird aufgenommen …", () => api("/api/library_import", { data: r.result }));
    if (d) { logLine(`„${d.item.name}“ in die eigene Bibliothek aufgenommen.`); await loadLibrary(); }
  };
  r.readAsDataURL(f);
});

window.AB_store = async (target) => {
  const b = target.building && findB(target.building);
  const name = prompt("Name in der eigenen Bibliothek", b ? b.name || typeLabel(b) : "");
  if (name === null) return;
  try {
    const d = await api("/api/library_add", { project: S.project, target, name });
    logLine(`„${d.item.name}“ in der eigenen Bibliothek gespeichert.`);
    await loadLibrary();
    hintBriefly(`„${d.item.name}“ liegt jetzt in der Bibliothek.`);
  } catch (e) { alert(e.message); }
};
window.AB_copy = (target) => { window.AB3D.close(); copyTarget(target, true); };
$("#be-store").addEventListener("click", () => S.selected && window.AB_store({ building: S.selected }));
$("#be-texture").addEventListener("click", () => S.selected && window.AB_texture({ building: S.selected }));

// ------------------------------------------------------------------ Ordner in den Einstellungen
async function saveLibraryDir() {
  const dir = $("#set-library").value.trim();
  if (dir === (S.settings.library_dir || "")) return true;
  try {
    let d = await api("/api/library_dir", { dir });
    if (d.ask) {
      const copy = confirm(`${d.ask} vorhandene Einträge in den neuen Bibliotheksordner kopieren?\n\n${d.dir}\n\nDer bisherige Ordner bleibt in jedem Fall erhalten.`);
      d = await api("/api/library_dir", { dir, copy });
    }
    S.settings = d.settings;
    $("#set-library").value = d.settings.library_dir || "";
    if (d.copied) logLine(`${d.copied} Einträge in den neuen Bibliotheksordner kopiert.`);
    await loadLibrary(); scheduleXpPreview();
    return true;
  } catch (e) { $("#set-status").textContent = "✗ " + e.message; return false; }
}
$$(".browse").forEach((btn) => btn.addEventListener("click", async () => {
  const input = $("#" + btn.dataset.for);
  try {
    const d = await api("/api/pick_folder", { start: input.value || input.placeholder });
    if (d.path) { input.value = d.path; input.dispatchEvent(new Event("ab-picked")); }
  } catch (e) { alert(e.message); }
}));
$$("[data-ext]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); openExternal(a.dataset.ext); }));
