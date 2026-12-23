/* Fertige X-Plane-Szenerie importieren: Inhalt anzeigen, auswählen, in Bibliothek und Projekt übernehmen. */
"use strict";

const XI = { source: "", rows: [], installed: false };

// true = X-Plane-Paket, die Auswahl ist offen (oder es gab einen Fehler); false = etwas anderes
window.AB_xpImport = async (source) => {
  $("#xi-card").classList.add("hidden");
  busy(true, "Szenerie wird gelesen …");
  let d;
  try { d = await api("/api/xp_scan", { source, icao: S.project.icao }); }
  catch (e) { alert(e.message); return true; }
  finally { busy(false); }
  if (!d.xplane) return false;
  Object.assign(XI, { source, rows: d.groups, installed: d.installed });
  $("#xi-title").textContent = `X-Plane-Szenerie „${d.title}“`;
  $("#xi-notes").innerHTML = [...d.notes, d.placed ? "" : "Ohne „Earth nav data“ sind keine Standorte bekannt. Die Modelle kommen nur in die Bibliothek.",
    d.groups.length ? "" : "Keine Gebäude oder Objekte gefunden."].filter(Boolean).map((t) => `<div>${esc(t)}</div>`).join("");
  $("#xi-list").innerHTML = d.groups.slice(0, 1000).map((g) => `<li><label class="check"><input type="checkbox" value="${esc(g.key)}"${g.tick ? " checked" : ""}${g.missing ? " disabled" : ""}>
    <span title="${esc(g.path)}">${esc(g.name)}${g.count > 1 ? ` (${g.count}×)` : ""}<br><span class="muted small">${[g.size, g.local ? "eigenes Modell" : "aus einer X-Plane-Library",
      g.missing && "Modelldatei fehlt", g.far && `${g.far.toLocaleString("de-DE")} km entfernt`].filter(Boolean).map(esc).join(" · ")}</span></span></label></li>`).join("");
  $("#xi-place").checked = d.placed; $("#xi-place").disabled = !d.placed;
  xiCount();
  $("#xi-card").classList.remove("hidden");
  $("#xi-card").scrollIntoView({ block: "nearest" });
  return true;
};
const xiKeys = () => $$("#xi-list input:checked").map((x) => x.value);
function xiCount() {
  const keys = new Set(xiKeys()), n = XI.rows.filter((g) => keys.has(g.key)).reduce((s, g) => s + Math.max(1, g.count), 0);
  $("#xi-count").textContent = `${keys.size} ${keys.size === 1 ? "Modell" : "Modelle"}, ${n} ${n === 1 ? "Stelle" : "Stellen"}`;
  $("#xi-go").disabled = !keys.size;
}
$("#xi-list").addEventListener("change", xiCount);
for (const [id, on] of [["xi-all", true], ["xi-none", false]]) {
  $("#" + id).addEventListener("click", () => { $$("#xi-list input:not(:disabled)").forEach((x) => { x.checked = on; }); xiCount(); });
}
$("#xi-cancel").addEventListener("click", () => $("#xi-card").classList.add("hidden"));
$("#xi-go").addEventListener("click", async () => {
  const place = $("#xi-place").checked;
  const d = await withBusy("Modelle und Texturen werden übernommen …",
    () => api("/api/xp_import", { source: XI.source, project: S.project, keys: xiKeys(), place }));
  if (!d) return;
  for (const id of d.exclude) { const o = findB(id); if (o) o.excluded = true; }
  S.project.buildings.push(...d.buildings);
  await loadLibrary();
  drawBuildings(); setDirty();
  $("#xi-card").classList.add("hidden");
  logLine(`Neu in der Bibliothek: ${d.new_items}, eingesetzt: ${d.buildings.length}`
    + (d.double ? `, schon vorhanden: ${d.double}` : "") + (d.exclude.length ? `, dafür weggelassene Gebäude der Karte: ${d.exclude.length}` : "") + ".");
  if (XI.installed && d.buildings.length) alert("Die Gebäude gehören jetzt zu deinem Airport-Projekt. Das Originalpaket liegt noch in „Custom Scenery“. Schalte es nach dem Bauen in X-Plane ab (scenery_packs.ini), sonst stehen die Gebäude doppelt.");
  if (d.buildings.length) selectBuilding(d.buildings[0].id, true);
});
$("#imp-zip").addEventListener("click", () => (S.project ? $("#imp-file").click() : alert("Bitte zuerst einen Airport öffnen.")));
$("#imp-file").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  e.target.value = "";
  if (!f) return;
  if (f.size > 4e8) return alert("Die ZIP-Datei ist größer als 400 MB. Bitte entpacken und den Ordnerpfad eintragen.");
  const d = await withBusy("ZIP wird gelesen …", async () => {
    const data = await new Promise((ok, bad) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => bad(new Error("Die Datei lässt sich nicht lesen.")); r.readAsDataURL(f); });
    return api("/api/xp_upload", { data });
  });
  if (!d) return;
  $("#imp-path").value = d.path;
  $("#btn-import").click();
});
