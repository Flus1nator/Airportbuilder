/* Landmarken: Gruppen, übernommene Modelle und der Import fremder Szenerien. Ergänzt landmarks.js. */
"use strict";

// ------------------------------------------------------------------ Gruppen ansehen und bearbeiten
const lmKm = (m) => (m / 1000).toLocaleString("de-DE", { maximumFractionDigits: m < 10000 ? 1 : 0 });
function lmFit(g) {
  const its = g.members.map(lmItem).filter(Boolean);
  if (its.length) map.fitBounds(L.latLngBounds(its.map((x) => [x.lat, x.lon])).pad(0.3), { maxZoom: 16 });
}
// 3D-Vorschau einer Landmarke oder Gruppe. Eine Gruppe über 4 km wird vorher aufgeteilt.
async function lmView(id) {
  if (!id) return;
  const g = lmGroup(id);
  if (!g) return window.AB_landmark3d(id);
  let d;
  try { d = await api("/api/landmarks_group", { id }); } catch (x) { alert(x.message); return; }
  if (d.fits) return window.AB_landmark3d(id);
  const ok = await ask("Gruppe aufteilen?", `<p>Die Gruppe ist ${lmKm(d.span_m)} km lang. Für die Vorschau wird sie in einzelne Landmarken aufgeteilt.</p>`,
    [["", "Abbrechen"], ["go", "Aufteilen", "primary"]]);
  if (ok !== "go") return;
  try { lmGot(await api("/api/landmarks_group_split", { id })); LM.mode = null; }
  catch { LM.apart.add(id); }                                  // schon importiert: nur die Anzeige wird aufgeteilt, X-Plane bleibt
  LM.sel = g.members.find(lmMade) || g.members[0];
  lmDraw();
  window.AB_landmark3d(LM.sel);
}
async function lmEditGroup(id, from) {
  const g = lmGroup(id), back = () => { if (from === "3d") lmView(id); };
  let d;
  try { d = await withBusyRaw("Gruppe wird geöffnet …", () => api("/api/landmarks_group_recipe", { id })); }
  catch (x) {                                                 // zu viele Baukörper oder fremde Modelle: einzeln geht es
    LM.openGroup = id; go("lm-view"); lmDraw();
    await ask("Bitte einzeln bearbeiten", `<p>${esc(x.message)}</p><p>Die Landmarken der Gruppe stehen jetzt aufgeklappt in der Liste.</p>`, [["ok", "Schließen", "primary"]]);
    return;
  }
  window.AB_photo.adopt(d, { back: lmBack(from), draft: true, onBack: back,
    write: async (recipe) => {
      const r = await api("/api/landmarks_group_save", { id, recipe });
      lmGot(r); await loadLibrary();
      logLine(r.changed ? `Gruppe „${recipe.name}“ gemerkt, ${r.changed === 1 ? "1 Landmarke" : `${r.changed} Landmarken`} geändert.` : `An der Gruppe „${recipe.name}“ wurde nichts geändert.`);
      return { id: null, name: recipe.name };
    },
    onSave: () => { LM.sel = id; lmDraw(); back(); } });
}
// wie withBusy, gibt Fehler aber an den Aufrufer weiter
async function withBusyRaw(text, fn) {
  busy(true, text);
  try { return await fn(); } finally { busy(false); }
}

// ------------------------------------------------------------------ Schritt 5: einzeln oder als Gruppe
// Ohne eigene Wahl gilt, was in Schritt 4 zu sehen ist
function lmModeAuto() {
  const kept = lmKeep(), groups = new Set(kept.map((x) => lmGroupOf(x.id)?.id));
  if (!kept.length || (groups.size === 1 && groups.has(undefined))) return "single";
  return groups.size === 1 ? "group" : "keep";
}
const lmMode = () => LM.mode || lmModeAuto();
function lmGroupName() {
  const g = lmKeep().map((x) => lmGroupOf(x.id)).find(Boolean);
  if (g) return g.name;
  const cats = new Set(lmKeep().map((x) => lmCat(x).title));
  return cats.size === 1 ? [...cats][0] : "Landmarken";
}
function drawMode() {
  const mode = lmMode(), auto = lmModeAuto(), name = $("#lm-gname");
  $("#lm-mode-keep").classList.toggle("hidden", auto !== "keep" && mode !== "keep");
  $$("#lm-mode input").forEach((x) => { x.checked = x.value === mode; x.disabled = !LM.made.length; });
  name.classList.toggle("hidden", mode !== "group");
  if (!name.dataset.own) name.value = lmGroupName();
  $("#lm-set-3d").disabled = !lmKeep().length || (mode === "group" && lmKeep().length < 2);
}
$("#lm-mode").addEventListener("change", (e) => { LM.mode = e.target.value; lmDraw(); });
$("#lm-gname").addEventListener("input", (e) => { if (e.target.value.trim()) e.target.dataset.own = "1"; else delete e.target.dataset.own; });
function lmGroupWish() {
  const mode = lmMode();
  if (mode === "keep") return {};
  if (mode === "single") return { group: "" };
  const name = $("#lm-gname").value.trim() || lmGroupName(), old = lmKeep().map((x) => lmGroupOf(x.id)).find(Boolean);
  delete $("#lm-gname").dataset.own;
  return { group: name, group_id: old?.id };
}
$("#lm-set-3d").addEventListener("click", async () => {
  const kept = lmKeep();
  if (lmMode() !== "group") return lmView(kept.some((x) => x.id === LM.sel) ? LM.sel : lmGroupOf(kept[0].id)?.id || kept[0].id);
  const w = lmGroupWish();
  try { const d = await api("/api/landmarks_group", { name: w.group, id: w.group_id, ids: kept.map((x) => x.id) }); lmGot(d); LM.sel = d.group.id; } catch (x) { alert(x.message); return; }
  lmDraw();
  lmView(LM.sel);
});

// ------------------------------------------------------------------ ZIP aus dem Browser
async function lmUpload(f) {
  if (f.size > 4e8) { alert("Die ZIP-Datei ist größer als 400 MB. Bitte entpacken und den Ordnerpfad eintragen."); return null; }
  const d = await withBusy("ZIP wird gelesen …", async () => {
    const data = await new Promise((ok, bad) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => bad(new Error("Die Datei lässt sich nicht lesen.")); r.readAsDataURL(f); });
    return api("/api/xp_upload", { data });
  });
  return d?.path || null;
}
function lmZip(button, input, path, then) {
  $(button).addEventListener("click", () => $(input).click());
  $(input).addEventListener("change", async (e) => {
    const f = e.target.files[0];
    e.target.value = "";
    const p = f && await lmUpload(f);
    if (p) { $(path).value = p; then(); }
  });
}

// ------------------------------------------------------------------ Weitere Objekte für das Set
$("#lm-more").addEventListener("click", () => {
  const open = $("#lm-more-box").classList.toggle("hidden") === false;
  $("#lm-more").setAttribute("aria-expanded", open);
  if (open) $("#lm-more-path").focus();
});
async function lmAddMore() {
  const source = $("#lm-more-path").value.trim();
  if (!source) return $("#lm-more-path").focus();
  const g = lmMode() === "group" ? lmKeep().map((x) => lmGroupOf(x.id)).find(Boolean) : null;
  const d = await withBusy("Objekte werden übernommen …", () => api("/api/landmarks_add_objects", { source, group: g?.id || "" }));
  if (!d) return;
  if (lmMode() === "group") LM.mode = "group";                 // die neuen gehören mit in die Gruppe
  lmGot(d); await loadLibrary(); lmDraw();
  $("#lm-more-path").value = "";
  logLine(d.added.length === 1 ? "1 Objekt dazugenommen" : `${d.added.length} Objekte dazugenommen`);
}
$("#lm-more-add").addEventListener("click", lmAddMore);
lmZip("#lm-more-zip", "#lm-more-file", "#lm-more-path", lmAddMore);

// ------------------------------------------------------------------ Szenerie importieren
const LI = { source: "", items: [] };
function liOpen(on) {
  $("#li-card").classList.toggle("hidden", !on);
  $("#lm-import-scn").setAttribute("aria-expanded", on);
  if (on) $("#li-path").focus();
}
$("#lm-import-scn").addEventListener("click", () => liOpen($("#li-card").classList.contains("hidden")));
$("#li-close").addEventListener("click", () => liOpen(false));
async function liScan() {
  const source = $("#li-path").value.trim();
  if (!source) return $("#li-path").focus();
  $("#li-found").classList.add("hidden");
  const d = await withBusy("Szenerie wird gelesen. Bei MSFS und FSX werden Modelle und Texturen umgewandelt, das kann einige Minuten dauern …",
    () => api("/api/landmarks_import_scan", { source }));
  if (!d) return;
  Object.assign(LI, { source, items: d.items });
  $("#li-title").textContent = `${d.simulator}: ${d.title}`;
  const near = d.items.filter((x) => x.airport).length;
  $("#li-notes").innerHTML = [...d.notes, near ? `${near} ${near === 1 ? "Objekt steht" : "Objekte stehen"} an einem Flughafen und ${near === 1 ? "ist" : "sind"} nicht angekreuzt.` : "",
    d.items.length > 1000 ? `Gezeigt werden die ersten 1.000 von ${d.items.length.toLocaleString("de-DE")} Objekten. „Alle“ wählt auch die übrigen.` : ""].filter(Boolean).map((t) => `<p>${esc(t)}</p>`).join("");
  $("#li-list").innerHTML = d.items.slice(0, 1000).map((x) => `<li data-key="${esc(x.key)}"><input type="checkbox" aria-label="${esc(x.name)}"${x.tick ? " checked" : ""}>
    <div class="lm-text"><button type="button" class="lm-go" title="Auf der Karte zeigen">${esc(x.name)}</button><div class="muted small">${[x.airport && "am Flughafen", x.known && "schon übernommen, wird aktualisiert", x.path].filter(Boolean).map(esc).join(" · ")}</div></div></li>`).join("");
  LI.on = new Set(d.items.filter((x) => x.tick).map((x) => x.key));
  liCount();
  $("#li-found").classList.remove("hidden");
}
function liCount() {
  $("#li-take").disabled = !LI.on.size;
  $("#li-take").textContent = LI.on.size ? `Übernehmen (${LI.on.size})` : "Übernehmen";
}
$("#li-scan").addEventListener("click", liScan);
$("#li-path").addEventListener("keydown", (e) => { if (e.key === "Enter") liScan(); });
lmZip("#li-zip", "#li-file", "#li-path", liScan);
$("#li-list").addEventListener("change", (e) => { LI.on[e.target.checked ? "add" : "delete"](e.target.closest("li").dataset.key); liCount(); });
$("#li-list").addEventListener("click", (e) => {
  if (!e.target.closest(".lm-go")) return;
  const x = LI.items.find((i) => i.key === e.target.closest("li").dataset.key);
  map.setView([x.lat, x.lon], Math.max(map.getZoom(), 16));
});
for (const [id, on] of [["li-all", true], ["li-none", false]]) {
  $("#" + id).addEventListener("click", () => { LI.on = new Set(on ? LI.items.map((x) => x.key) : []); $$("#li-list input").forEach((x) => { x.checked = on; }); liCount(); });
}
$("#li-take").addEventListener("click", async () => {
  const d = await withBusy("Modelle und Texturen werden übernommen …", () => api("/api/landmarks_import_take", { source: LI.source, keys: [...LI.on] }));
  if (!d) return;
  lmGot(d); await loadLibrary();
  d.added.forEach((id) => LM.taken.add(id));
  LM.sel = d.added[0];
  liOpen(false);
  logLine(`${d.added.length} ${d.added.length === 1 ? "Objekt" : "Objekte"} übernommen. In X-Plane kommen sie mit dem Landmarkenset.`);
  go("lm-view"); lmDraw(); lmShow(LM.sel);
});

// ------------------------------------------------------------------ Übernommenes Modell: Lage, Kurs, Maßstab, Textur
function drawForeign() {
  const it = lmItem(LM.sel), on = !!it?.foreign;
  $("#lm-foreign").classList.toggle("hidden", !on);
  if (!on) return;
  $("#lm-f-heading").value = Math.round((it.heading || 0) * 10) / 10;
  $("#lm-f-scale").value = Math.round((it.scale || 1) * 100);
  $("#lm-f-scale").disabled = $("#lm-f-texture").disabled = !it.lib;
}
async function lmAdjust(id, body) {
  try { lmGot(await api("/api/landmarks_adjust", { id, ...body })); } catch (x) { alert(x.message); }
  lmDraw();
}
$("#lm-f-heading").addEventListener("change", (e) => e.target.value !== "" && lmAdjust(LM.sel, { heading: Number(e.target.value) }));
$("#lm-f-scale").addEventListener("change", (e) => Number(e.target.value) > 0 && lmAdjust(LM.sel, { scale: Number(e.target.value) / 100 }));
$("#lm-f-texture").addEventListener("click", () => window.AB_texture({ library: lmItem(LM.sel).lib }));
function lmMove(id) {
  if (LM.moving === id) return;
  LM.moving = id;
  $("#lm-f-move").textContent = id ? "Abbrechen" : "Auf der Karte verschieben";
  hint(id ? "Auf der Karte die neue Stelle anklicken" : "");
}
$("#lm-f-move").addEventListener("click", () => { if (LM.moving) return lmMove(null); lmShow(LM.sel); lmMove(LM.sel); });
map.on("click", (e) => {
  const id = LM.moving;
  if (!id) return;
  lmMove(null);
  lmAdjust(id, { lat: e.latlng.lat, lon: e.latlng.lng });
});
