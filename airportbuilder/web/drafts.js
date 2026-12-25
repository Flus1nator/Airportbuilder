/* Geänderte Gebäude eines Flughafens: erst merken, im letzten Schritt zusammen in Bibliothek und X-Plane übernehmen. */
"use strict";

window.AB_drafts = (() => {
  const off = new Set();
  const itemOf = (b) => { const id = /^airportbuilder_own|^eigene|\//.test(b?.obj || "") ? b.obj.split("/")[1] : null; return id ? LIB.items.find((i) => i.id === id) : null; };
  const buildingOf = (t) => (t?.building ? findB(t.building) : null);
  const backText = (from3d) => (from3d ? "Zurück zur 3D-Vorschau" : "Zurück zum Flughafen");

  // Gespeichertes Modell an die Stelle des bisherigen Gebäudes setzen
  async function saved(target, item, recipe, from3d) {
    const b = buildingOf(target), own = b && itemOf(b);
    try {
      let id = b?.id;
      if (from3d) rpRemember();
      if (b && own?.photo) {                                      // schon eigenes Modell: Lage behalten, außer es steht an seinem Standort
        let [lon, lat] = ringCenter(b.ring), h = currentHeading(b);
        const s = item.site;
        if (s && s.icao === S.project.icao && Math.hypot((s.lon - lon) * metersPerDeg(lat)[0], (s.lat - lat) * metersPerDeg(lat)[1]) < 15) { lon = s.lon; lat = s.lat; h = s.heading; }
        Object.assign(b, { ring: placeLocal(item.ring, lon, lat, h), heading: h, height_m: item.height_m, obj: item.obj, name: item.name, offset: null });
        drawBuildings(); setDirty();
      } else {
        const d = b ? await api("/api/photo_place", { project: S.project, id: item.id, replaces: recipe?.replaces?.length ? recipe.replaces : [b.id] })
          : await api("/api/replace", { project: S.project, target, library: item.id });
        applyReplacement(d); id = d.building.id;
      }
      logLine(`„${item.name}“ gemerkt. In Bibliothek und X-Plane kommt es im Schritt „Speichern und importieren“.`);
      if (from3d) await window.AB3D.reload(S.project, id); else selectBuilding(id, true);
      drawApSet();
    } catch (e) { alert(e.message); }
  }
  async function change(target, from3d) {
    const own = itemOf(buildingOf(target)), ctx = { back: backText(from3d), draft: true, onSave: (item, recipe) => saved(target, item, recipe, from3d) };
    if (own?.photo) return window.AB_photo.edit(own.id, ctx);
    const d = await withBusy("Gebäude wird geöffnet …", () => api("/api/photo_start", { project: S.project, ...(target.building ? { building: target.building } : { target }) }));
    if (!d) return;
    if (!d.recipe.name) d.recipe.name = `${S.categories[d.recipe.category] || "Gebäude"} ${S.project.icao}`;
    logLine("Der Baukasten beginnt mit Grundriss, Höhe und Dach des Gebäudes. Das bisherige Modell bleibt, bis du die Änderung übernimmst.");
    window.AB_photo.adopt(d, ctx);
  }
  function photos(target, from3d) {
    window.AB_auto.start({ ...(target.building ? { building: target.building } : { target }), from3d, back: backText(from3d), onSave: null });
  }
  return { item: itemOf, saved, change, photos, off };
})();

// Letzter Schritt: alles Gemerkte auf einmal
function apDrafts() {
  const seen = new Map();
  for (const b of S.project?.buildings || []) { const it = !b.excluded && window.AB_drafts.item(b); if (it?.draft) seen.set(it.id, it); }
  return [...seen.values()];
}
function drawApSet() {
  const list = apDrafts(), off = window.AB_drafts.off;
  $("#ap-set").innerHTML = !S.project ? '<p class="muted small">Zuerst einen Flughafen öffnen.</p>' : list.length
    ? `<ul class="list lm-list">${list.map((i) => `<li data-id="${esc(i.id)}"><label class="check grow"><input type="checkbox"${off.has(i.id) ? "" : " checked"}> ${esc(i.name)}</label><span class="pill noted">gemerkt</span></li>`).join("")}</ul>
      <p class="muted small">Abgewählte Gebäude bleiben am Flughafen, kommen aber nicht in die Bibliothek.</p>` : '<p class="muted small">Keine gemerkten Gebäude. Der Flughafen selbst lässt sich trotzdem übernehmen.</p>';
  $("#ap-commit").disabled = !S.project || !($("#ap-to-lib").checked || $("#ap-to-xp").checked);
  stepInfo("ap-import", list.length ? `${list.length} Gebäude gemerkt` : S.project ? "Bereit" : "Noch nichts gemerkt");
}
$("#ap-set").addEventListener("change", (e) => window.AB_drafts.off[e.target.checked ? "delete" : "add"](e.target.closest("li").dataset.id));
for (const id of ["ap-to-lib", "ap-to-xp"]) $("#" + id).addEventListener("change", drawApSet);
$("#ap-commit").addEventListener("click", async () => {
  const ids = apDrafts().map((i) => i.id).filter((i) => !window.AB_drafts.off.has(i)), lib = $("#ap-to-lib").checked;
  try { await api("/api/save", { project: S.project }); setDirty(false); } catch (e) { return alert(e.message); }
  if (lib && ids.length) {
    try { const d = await api("/api/library_keep", { ids }); logLine(`${d.kept.length} Gebäude in die Bibliothek übernommen`); } catch (e) { return alert(e.message); }
    await loadLibrary(); renderBuildingList(); drawApSet();
  }
  if ($("#ap-to-xp").checked) {
    if (!await buildAirport()) return;
    await importAirport();
  }
  stepInfo("ap-import", "Übernommen", true);
});
$("#be-change").addEventListener("click", () => { if (findB(S.selected)) window.AB_drafts.change({ building: S.selected }); });
