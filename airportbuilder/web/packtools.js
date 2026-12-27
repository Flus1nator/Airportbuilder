/* Reiter „Tools“: Pakete schalten, ordnen und zusammenführen, dazu der Deepdive in ein einzelnes Paket. */
"use strict";

// packs: Liste wie in der scenery_packs.ini. was: Zustand davor. moves: Umstellungen in ihrer Reihenfolge. merge: Quellen.
// marks: ausgewählte Objekte im Deepdive, from: Anfang einer Auswahl mit Umschalt.
// D: geöffnetes Paket mit off (abgeschaltet), moved (neue Lage) und split (Gruppe -> null für alle oder Kennungen)
const PT = { packs: [], was: new Map(), moves: [], merge: [], D: null, marks: new Set(), from: null, change: "", made: "", moving: null, sel: null, layer: L.layerGroup(), pins: new Map(), open: new Set(), loaded: false };
const PT_KIND = { set: "dein Set", overlay: "", airport: "Flughafen", library: "Bibliothek", mesh: "Orthos oder Gelände", leer: "ohne Objekte", fehlt: "Ordner fehlt" };
const ptDives = (p) => p.kind === "set" || p.kind === "overlay" || p.kind === "airport" && !p.fixed;

// ------------------------------------------------------------------ 1. Szenerien prüfen
const SI_KIND = { reihenfolge: "Reihenfolge", doppelt: "doppelt", fehlt: "Ordner fehlt", neu: "neu", verdeckt: "verdeckt" };
async function checkScenery() {
  const d = await withBusy("Szenerien werden geprüft …", () => api("/api/scenery/check", {}));
  if (!d) return;
  const fix = d.problems.filter((p) => p.fix);
  $("#si-info").textContent = d.problems.length ? `${d.count} Pakete geprüft, ${d.problems.length} Auffälligkeit${d.problems.length === 1 ? "" : "en"}. Angekreuzte werden korrigiert.` : `${d.count} Pakete geprüft, alles in Ordnung.`;
  $("#si-list").innerHTML = d.problems.map((p, i) => `<li class="si-row">${p.fix ? `<input type="checkbox" id="si-${i}" data-key="${esc(`${p.kind}|${p.pack}`)}"${p.away ? "" : " checked"}>` : '<span class="ch-gap"></span>'}
    <label for="si-${i}"><b>${esc(p.pack)}</b><span class="small">${esc(p.text[0].toUpperCase() + p.text.slice(1))}${/[.!]$/.test(p.text) ? "" : "."}</span>${p.fix ? `<span class="muted small">${esc(p.fix)}</span>` : ""}</label>
    <span class="pill ${p.kind === "verdeckt" ? "rt-old" : "ch-back"}">${SI_KIND[p.kind]}</span></li>`).join("");
  $("#si-fix").classList.toggle("hidden", !fix.length);
}
$("#si-check").addEventListener("click", checkScenery);
$("#si-fix").addEventListener("click", async () => {
  const skip = $$("#si-list input:not(:checked)").map((x) => x.dataset.key);
  try { await api("/api/scenery/fix", { skip }); } catch (e) { alert(e.message); return; }
  logLine("scenery_packs.ini korrigiert, die vorige Fassung liegt als .bak daneben.");
  await checkScenery();
});

// ------------------------------------------------------------------ 2. Pakete ein- und ausschalten
async function ptLoad(quiet) {
  let d;
  try { d = await api("/api/packs", {}); } catch (e) { $("#pt-list-info").textContent = e.message; return; }
  if (quiet === true && ptListCount()) return;                  // inzwischen etwas angekreuzt: das bleibt
  PT.packs = d.packs; PT.was = new Map(d.packs.map((p) => [p.key, p.on])); PT.moves = []; PT.loaded = true;
  ptDraw();
}
const ptChanged = () => PT.packs.filter((p) => p.on !== PT.was.get(p.key));
function ptListWish() {
  const c = ptChanged();
  return { on: c.filter((p) => p.on).map((p) => p.key), off: c.filter((p) => !p.on).map((p) => p.key), moves: PT.moves };
}
const ptListCount = () => ptChanged().length + new Set(PT.moves.map((m) => m.key)).size;
function ptMove(key, before) {
  const from = PT.packs.findIndex((p) => p.key === key);
  if (from < 0 || key === before) return;
  const [p] = PT.packs.splice(from, 1), to = before ? PT.packs.findIndex((x) => x.key === before) : PT.packs.length;
  PT.packs.splice(to, 0, p);
  if (to !== from) PT.moves.push({ key, before: before || "" });
  ptDraw();
}
function ptDrawList() {
  const want = $("#pt-filter").value.trim().toLowerCase();
  $("#pt-list").innerHTML = PT.packs.filter((p) => p.name.toLowerCase().includes(want)).map((p) => {
    const changed = p.on !== PT.was.get(p.key) || PT.moves.some((m) => m.key === p.key);
    return `<li data-key="${esc(p.key)}" draggable="true" class="${changed ? "pt-changed" : ""}">
      <input type="checkbox" aria-label="${esc(p.name)}"${p.on ? " checked" : ""}${p.fixed ? " disabled" : ""}>
      <div class="lm-text">${ptDives(p) ? `<button type="button" class="lm-go" data-pt="dive" title="Im Deepdive öffnen">${esc(p.name)}</button>` : `<span>${esc(p.name)}</span>`}
        <div class="muted small">${[PT_KIND[p.kind], !p.listed && "noch nicht in der Liste"].filter(Boolean).join(" · ")}</div></div>
      <button type="button" class="btn tiny" data-pt="up" title="Weiter nach oben: Das Paket gewinnt gegen die darunter" aria-label="${esc(p.name)} nach oben">↑</button><button type="button" class="btn tiny" data-pt="down" title="Weiter nach unten" aria-label="${esc(p.name)} nach unten">↓</button>
      <span class="pill ${p.on ? "rt-new" : "rt-old"}">${p.on ? "an" : "aus"}</span></li>`;
  }).join("");
  $("#pt-list-info").textContent = PT.packs.length ? "Weiter oben gewinnt. Ziehen oder die Pfeile ändern die Reihenfolge." : "Noch keine scenery_packs.ini gefunden.";
  $("#pt-list-reset").classList.toggle("hidden", !ptListCount());
}
$("#pt-filter").addEventListener("input", ptDrawList);
$("#pt-list-reset").addEventListener("click", () => ptLoad());
$("#pt-list").addEventListener("change", (e) => {
  PT.packs.find((p) => p.key === e.target.closest("li").dataset.key).on = e.target.checked;
  ptDraw();
});
$("#pt-list").addEventListener("click", (e) => {
  const what = e.target.dataset.pt, key = e.target.closest("li")?.dataset.key, n = PT.packs.findIndex((p) => p.key === key);
  if (what === "dive") return ptOpen(PT.packs[n].folder);
  if (what === "up" && n > 0) ptMove(key, PT.packs[n - 1].key);
  if (what === "down" && n < PT.packs.length - 1) ptMove(key, PT.packs[n + 2]?.key || "");
  if (what) $(`#pt-list li[data-key="${CSS.escape(key)}"] [data-pt="${what}"]`)?.focus();
});
$("#pt-list").addEventListener("dragstart", (e) => { const li = e.target.closest?.("li"); if (li) { PT.drag = li.dataset.key; e.dataTransfer.effectAllowed = "move"; } });
$("#pt-list").addEventListener("dragover", (e) => { if (PT.drag) e.preventDefault(); });
$("#pt-list").addEventListener("dragend", () => { PT.drag = null; });
$("#pt-list").addEventListener("drop", (e) => {
  const li = e.target.closest("li"), key = PT.drag;
  PT.drag = null;
  if (!li || !key) return;
  e.preventDefault();
  const box = li.getBoundingClientRect(), n = PT.packs.findIndex((p) => p.key === li.dataset.key);
  ptMove(key, e.clientY < box.top + box.height / 2 ? li.dataset.key : PT.packs[n + 1]?.key || "");
});

// ------------------------------------------------------------------ 3. Pakete zusammenführen
function ptDrawMerge() {
  const have = new Set(PT.merge);
  $("#pt-merge-pick").innerHTML = '<option value="">Paket aus X-Plane wählen …</option>' + PT.packs.filter((p) => p.kind === "overlay" && !have.has(p.folder)).map((p) => `<option value="${esc(p.folder)}">${esc(p.name)}</option>`).join("");
  $("#pt-dive-pick").innerHTML = '<option value="">Paket wählen …</option>' + PT.packs.filter((p) => ptDives(p) && p.folder).map((p) => `<option value="${esc(p.folder)}"${PT.D?.folder === p.folder ? " selected" : ""}>${esc(p.name)}</option>`).join("");
  $("#pt-sources").innerHTML = PT.merge.map((s, i) => `<li><div class="lm-text">${esc(s.replace(/[\\/]+$/, "").split(/[\\/]/).pop())}<div class="muted small">${esc(s)}</div></div><button type="button" class="btn tiny" data-i="${i}" title="Aus der Auswahl nehmen, das Paket selbst bleibt" aria-label="Quelle entfernen">✕</button></li>`).join("");
  const neu = $("#pt-to-new").checked;
  $("#pt-name").classList.toggle("hidden", !neu);
  $("#pt-merge").disabled = PT.merge.length < (neu ? 2 : 1) || (neu && !$("#pt-name").value.trim());
}
function ptAddSource(path) {
  if (path && !PT.merge.includes(path)) PT.merge.push(path);
  $("#pt-source").value = "";
  ptDraw();
}
$("#pt-merge-pick").addEventListener("change", (e) => ptAddSource(e.target.value));
$("#pt-source-add").addEventListener("click", () => ptAddSource($("#pt-source").value.trim()));
$("#pt-source").addEventListener("keydown", (e) => { if (e.key === "Enter") ptAddSource(e.target.value.trim()); });
$("#pt-source").addEventListener("ab-picked", (e) => ptAddSource(e.target.value));
lmZip("#pt-source-zip", "#pt-source-file", "#pt-source", () => ptAddSource($("#pt-source").value));
$("#pt-sources").addEventListener("click", (e) => { if (e.target.dataset.i) { PT.merge.splice(Number(e.target.dataset.i), 1); ptDraw(); } });
for (const id of ["pt-to-set", "pt-to-new"]) $("#" + id).addEventListener("change", ptDraw);
$("#pt-name").addEventListener("input", ptDrawMerge);
$("#pt-merge").addEventListener("click", async () => {
  const target = $("#pt-to-new").checked ? "neu" : "set";
  const d = await withBusy("Pakete werden zusammengeführt …", () => api("/api/packs_merge", { sources: PT.merge, target, name: $("#pt-name").value.trim() }));
  if (!d) return;
  PT.merge = []; $("#pt-name").value = "";
  if (target === "set") { await lmLoad(); await loadLibrary(); }
  await ptOffer(d, target === "set" ? "Die Landmarken sind für dein Set vorbereitet. Die Quellen werden dabei ausgeschaltet, nicht gelöscht." : "Das neue Paket ist fertig. Die Quellen werden dabei ausgeschaltet, nicht gelöscht.");
});
async function ptOffer(d, text) {
  PT.change = d.change.id; PT.made = ptKey();
  const ok = await offerImport(d.change, text, d.notes);
  await ptLoad();
  PT.made = ptKey();
  ptDraw();
  return ok;
}

// ------------------------------------------------------------------ 4. Deepdive
const ptItem = (key) => PT.D?.byKey.get(key);
const ptAt = (it) => PT.D.moved.get(it.key) || it;
function ptGroupOf(it) {
  if (!it.group || !PT.D.split.has(it.group)) return it.group;
  const take = PT.D.split.get(it.group);
  return take === null || take.includes(it.key) ? "" : it.group;
}
async function ptOpen(source, keep) {
  const d = await withBusy("Paket wird geöffnet …", () => api("/api/packs_open", { source }));
  if (!d) return false;
  if (d.packs) {                                               // mehrere Pakete in einem Ordner oder ZIP
    const pick = ask("Welches Paket öffnen?", `<p>Darin stecken mehrere Pakete.</p><label>Paket <select id="pt-which">${d.packs.map((p) => `<option value="${esc(p.folder)}">${esc(p.name)}</option>`).join("")}</select></label>`,
      [["", "Abbrechen"], ["go", "Öffnen", "primary"]]);
    if (await pick !== "go") return false;
    return ptOpen($("#pt-which").value, keep);
  }
  if (!keep && ptDiveCount() && !confirm(`Die Bearbeitung von „${PT.D.title}“ ist noch nicht übernommen. Trotzdem ein anderes Paket öffnen?`)) return false;
  PT.D = { ...d, source, byKey: new Map(d.items.map((x) => [x.key, x])), off: new Set(d.items.filter((x) => !x.on).map((x) => x.key)), moved: new Map(), split: new Map(), bad: null };
  PT.sel = null; PT.marks.clear(); PT.from = null; ptMoving(null);
  PT.open = new Set(d.items.length > 200 ? [] : d.items.flatMap((x) => [`t${x.tile}`, `t${x.tile}/${x.group}`]));
  $("#pt-dive-path").value = d.folder;
  goArea("tools"); go("pt-dive"); ptDraw(); ptFit();
  return true;
}
const ptOpenPath = () => { const p = $("#pt-dive-path").value.trim(); if (p) ptOpen(p); else $("#pt-dive-path").focus(); };
$("#pt-dive-open").addEventListener("click", ptOpenPath);
$("#pt-dive-path").addEventListener("keydown", (e) => { if (e.key === "Enter") ptOpenPath(); });
$("#pt-dive-path").addEventListener("ab-picked", ptOpenPath);
$("#pt-dive-pick").addEventListener("change", async (e) => { if (e.target.value && !await ptOpen(e.target.value)) ptDraw(); });
lmZip("#pt-dive-zip", "#pt-dive-file", "#pt-dive-path", ptOpenPath);
function ptClose() { PT.D = null; PT.sel = null; PT.marks.clear(); ptMoving(null); map.closePopup(); ptDraw(); }
$("#pt-dive-close").addEventListener("click", () => { if (!ptDiveCount() || confirm("Die Bearbeitung ist noch nicht übernommen. Paket trotzdem schließen?")) ptClose(); });
function ptFit() {
  const its = PT.D.items;
  if (its.length) map.fitBounds(L.latLngBounds(its.map((x) => [x.lat, x.lon])), { paddingTopLeft: [$("#pt-view").offsetWidth + 40, 40], paddingBottomRight: [40, 40], maxZoom: 15, animate: false });
}
function ptDiveCount() {
  if (!PT.D) return 0;
  return PT.D.items.filter((x) => x.on === PT.D.off.has(x.key)).length + PT.D.moved.size + PT.D.split.size;
}
// Baum: Region > Gruppe > Landmarke. Der Haken einer Ebene gilt für alles darunter.
function ptTree() {
  const tiles = new Map();
  for (const it of PT.D.items) {
    const t = tiles.get(it.tile) || tiles.set(it.tile, { groups: new Map(), items: [], all: [] }).get(it.tile), g = ptGroupOf(it);
    t.all.push(it);
    if (g) (t.groups.get(g) || t.groups.set(g, []).get(g)).push(it); else t.items.push(it);
  }
  return [...tiles].sort(([a], [b]) => a.localeCompare(b));
}
function ptRow(cls, id, label, its, more) {
  const on = its.filter((x) => !PT.D.off.has(x.key)).length, open = PT.open.has(id);
  return `<li class="${cls}${PT.sel === id ? " sel" : ""}" data-node="${esc(id)}"><input type="checkbox" aria-label="${esc(label)}"${on ? " checked" : ""}${PT.D.locked || !PT.D.installed && !PT.D.own ? " disabled" : ""} data-part="${on && on < its.length ? 1 : ""}">
    <button type="button" class="lm-go grow" aria-expanded="${open}">${open ? "▾" : "▸"} ${more}${esc(label)}</button><span class="pill ${on ? "rt-new" : "rt-old"}">${on ? its.length : "aus"}</span></li>`;
}
function ptLeaf(it, deep) {
  const on = !PT.D.off.has(it.key), bad = PT.D.bad?.[it.key];
  const [cls, text] = !on ? ["rt-old", "aus"] : bad ? [bad.endsWith("fehlt") ? "rt-bad" : "ch-back", bad] : PT.D.moved.has(it.key) ? ["ch-ready", "verschoben"] : PT.D.bad ? ["rt-new", "ok"] : ["rt-new", "an"];
  return `<li class="pt-l${deep}${PT.sel === it.key ? " sel" : ""}${PT.marks.has(it.key) ? " marked" : ""}" aria-selected="${PT.marks.has(it.key)}" data-key="${esc(it.key)}"><input type="checkbox" aria-label="${esc(it.name)}"${on ? " checked" : ""}${PT.D.locked || !PT.D.installed && !PT.D.own ? " disabled" : ""}>
    <button type="button" class="lm-go grow">${esc(it.name)}</button><span class="pill ${cls}">${esc(text)}</span></li>`;
}
const PT_MAX = 1500;                                           // mehr Zeilen auf einmal machen die Liste zäh
function ptDrawDive() {
  const d = PT.D;
  $("#pt-view").classList.toggle("hidden", !d || !inArea("tools"));
  PT.layer.clearLayers(); PT.pins.clear();
  if (!d) return;
  const group = (id) => d.groups.find((g) => g.id === id)?.name || "Gruppe", rows = [];
  for (const [tile, t] of ptTree()) {
    rows.push(ptRow("pt-l0", `t${tile}`, `Region ${tile}`, t.all, ""));
    if (!PT.open.has(`t${tile}`)) continue;
    for (const [g, its] of t.groups) {
      rows.push(ptRow("pt-l1", `t${tile}/${g}`, group(g), its, "Gruppe: "));
      if (PT.open.has(`t${tile}/${g}`)) rows.push(...its.map((x) => ptLeaf(x, 2)));
    }
    rows.push(...t.items.map((x) => ptLeaf(x, 1)));
  }
  $("#pt-title").textContent = `Deepdive: ${d.title}`;
  $("#pt-tree").innerHTML = rows.slice(0, PT_MAX).join("") + (rows.length > PT_MAX ? `<li class="muted small">${rows.length - PT_MAX} weitere Zeilen. Klappe eine Region zu, um sie zu sehen.</li>` : "");
  $$("#pt-tree [data-part='1']").forEach((x) => { x.indeterminate = true; });
  $("#pt-notes").innerHTML = [d.locked, !d.own && !d.installed ? "Dieses Paket liegt nicht in „Custom Scenery“ und lässt sich nur ansehen. Mit Schritt 3 kommt es nach X-Plane." : "", ...d.notes, ...(d.checkNotes || [])].filter(Boolean).map((t) => `<p>${esc(t)}</p>`).join("");
  $("#pt-update").disabled = d.own || !d.installed || !!d.locked;
  ptDrawMarks();
  for (const it of d.items.slice(0, 5000)) {
    const p = ptAt(it), on = !d.off.has(it.key), bad = d.bad?.[it.key], sel = PT.sel === it.key || PT.marks.has(it.key);
    const pin = L.circleMarker([p.lat, p.lon], { radius: sel ? 9 : 6, weight: sel ? 4 : 2, color: "#ffffff", fillColor: PT.marks.has(it.key) ? "#ffd43b" : !on ? "#6b7280" : bad ? "#f08c00" : "#4c9aff", fillOpacity: 1, pmIgnore: true });
    pin.bindTooltip(esc(it.name));
    pin.on("click", (e) => { L.DomEvent.stop(e); if (PT.moving) return; if (!ptMark(it.key, e.originalEvent)) ptSelect(it.key); });
    pin.addTo(PT.layer); PT.pins.set(it.key, pin);
  }
}
// ---- Mehrfachauswahl: Strg schaltet einzeln um, Umschalt wählt bis hierher. Liefert true, wenn der Klick zur Auswahl gehörte
function ptMark(key, e, all) {
  if (!e || !(e.ctrlKey || e.metaKey || e.shiftKey)) { if (PT.marks.size) { PT.marks.clear(); ptDrawDive(); } PT.from = key; return false; }
  const its = all || [key];
  if (e.shiftKey) {
    const order = ptTree().flatMap(([, t]) => [...[...t.groups.values()].flat(), ...t.items]).map((x) => x.key);
    const a = order.indexOf(PT.from ?? order[0]), b = order.indexOf(its[its.length - 1]), c = order.indexOf(its[0]);
    order.slice(Math.max(0, Math.min(a, b, c)), Math.max(a, b, c) + 1).forEach((k) => PT.marks.add(k));
  } else {
    if (!PT.marks.size && PT.from && ptItem(PT.sel) && PT.sel === PT.from) PT.marks.add(PT.from);      // der zuerst angeklickte zählt mit
    const on = its.some((k) => !PT.marks.has(k));
    its.forEach((k) => PT.marks[on ? "add" : "delete"](k));
    PT.from = key;
  }
  map.closePopup();
  ptDrawDive();
  return true;
}
function ptDrawMarks() {
  const n = PT.marks.size, d = PT.D, edit = !d.locked && (d.own || d.installed);
  $("#pt-marks").classList.toggle("hidden", !n);
  $("#pt-marks-count").textContent = `${n} ausgewählt`;
  for (const b of $$("#pt-marks [data-marks]")) {
    const what = b.dataset.marks;
    b.disabled = (what === "on" || what === "off") && !edit;
    if (what === "single") b.classList.toggle("hidden", !d.own || ![...PT.marks].some((k) => ptGroupOf(ptItem(k))));
  }
}
$("#pt-marks").addEventListener("click", async (e) => {
  const what = e.target.dataset.marks, keys = [...PT.marks], d = PT.D;
  if (!what) return;
  if (what === "on" || what === "off") keys.forEach((k) => d.off[what === "on" ? "delete" : "add"](k));
  if (what === "single") {
    const by = new Map();
    for (const k of keys) { const g = ptGroupOf(ptItem(k)); if (g) by.set(g, [...(by.get(g) || []), k]); }
    for (const [g, ks] of by) ptSingle(g, ks);
  }
  if (what === "extract") return ptExtract(keys);
  if (what === "none") PT.marks.clear();
  ptDraw();
});
async function ptExtract(keys) {
  const d = PT.D;
  if (ptDiveCount()) return void ask("Zuerst übernehmen", "<p>In diesem Paket ist noch etwas vorgemerkt. Bitte zuerst übernehmen oder das Paket neu öffnen.</p>", [["ok", "Schließen", "primary"]]);
  const name = keys.length === 1 ? ptItem(keys[0]).name : `${d.title} Auswahl`;
  const v = await ask(keys.length === 1 ? "1 Objekt extrahieren" : `${keys.length} Objekte extrahieren`, `<p>Die Auswahl kommt mit ihren Modellen und Texturen in ein eigenes Paket.${d.own || d.installed ? ` In „${esc(d.title)}“ wird sie ausgeschaltet, nicht gelöscht.` : ""}</p>
    <label>Name des neuen Pakets <input id="pt-extract-name" type="text" maxlength="60" value="${esc(name)}"></label>`, [["", "Abbrechen"], ["go", "Extrahieren", "primary"]]);
  if (v !== "go") return;
  const r = await withBusy("Paket wird angelegt …", () => api("/api/packs_extract", { source: d.source, keys, name: $("#pt-extract-name").value.trim() }));
  if (!r) return;
  const id = r.change.id;
  if (await ptOffer(r, "Das neue Paket ist vorbereitet.") && d.own) lmLoad();
  await ptOpen(d.source, true);
  PT.change = id; PT.made = ptKey(); ptDraw();
}
function ptSelect(key) {
  const it = ptItem(key);
  PT.sel = key;
  if (it) { PT.open.add(`t${it.tile}`); PT.open.add(`t${it.tile}/${ptGroupOf(it)}`); }
  ptDrawDive();
  $(`#pt-tree li[data-key="${CSS.escape(key)}"]`)?.scrollIntoView({ block: "nearest" });
  ptPopup(it);
}
// Stelle in die Mitte des freien Teils der Karte, links liegt der Deepdive. Ohne Bewegung: Ihr Ende würde einen schnellen Klick auf den nächsten Eintrag überschreiben
function ptCentre(p) {
  const zoom = Math.max(map.getZoom(), 14), at = map.project([p.lat, p.lon], zoom).subtract([$("#pt-view").offsetWidth / 2, 0]);
  map.setView(map.unproject(at, zoom), zoom, { animate: false });
}
const PT_TIPS = { edit: "Öffnet das Modell zum Bearbeiten. Fremde Pakete behalten ihre Dateien, geändert wird eine Kopie.", view: "Zeigt das Objekt an seiner Stelle in 3D.",
  single: "Löst diese Landmarke aus ihrer Gruppe. Sie bleibt im Set.", toggle: "Merkt das Objekt zum Ein- oder Ausschalten vor. Gelöscht wird nichts.",
  move: "Danach auf der Karte die neue Stelle anklicken.", home: "Setzt das Objekt wieder an seine Stelle zurück." };
function ptPopup(it) {
  const p = ptAt(it), d = PT.D, edit = !d.locked && (d.own || d.installed), off = d.off.has(it.key);
  const b = (what, text) => `<button type="button" class="btn tiny" data-do="${what}" title="${PT_TIPS[what]}">${text}</button>`;
  const html = `<div class="ap-pop pt-pop" data-key="${esc(it.key)}"><b>${esc(it.name)}</b><div class="pills">${edit ? b("edit", d.own ? "Bearbeiten" : "Textur ändern oder ersetzen") : ""}${b("view", "In 3D ansehen")}${edit && d.own && ptGroupOf(it) ? b("single", "Herauslösen") : ""}${edit ? b("toggle", off ? "Einschalten" : "Ausschalten") + b("move", "Verschieben") : ""}</div>
    ${edit ? `<label class="small">Kurs in Grad <input type="number" class="pt-heading" min="0" max="360" step="1" value="${Math.round(p.heading * 10) / 10}"></label>` : ""}
    ${edit && (d.moved.has(it.key) || it.home) ? b("home", d.moved.has(it.key) ? "Verschiebung verwerfen" : "An die ursprüngliche Stelle") : ""}</div>`;
  L.popup({ autoPanPaddingTopLeft: [$("#pt-view").offsetWidth + 20, 20] }).setLatLng([p.lat, p.lon]).setContent(html).openOn(map);
}
$("#map").addEventListener("click", (e) => {
  const what = e.target.dataset?.do, box = e.target.closest?.(".pt-pop"), it = box && ptItem(box.dataset.key);
  if (it && what) ptDo(what, it);
});
$("#map").addEventListener("change", (e) => {
  if (!e.target.classList.contains("pt-heading") || e.target.value === "") return;
  const it = ptItem(e.target.closest(".pt-pop").dataset.key), p = ptAt(it);
  PT.D.moved.set(it.key, { lat: p.lat, lon: p.lon, heading: ((Number(e.target.value) % 360) + 360) % 360 });
  ptDraw();
});
async function ptDo(what, it) {
  const d = PT.D;
  if (what === "toggle") { d.off[d.off.has(it.key) ? "delete" : "add"](it.key); map.closePopup(); return ptDraw(); }
  if (what === "move") { map.closePopup(); return ptMoving(it.key); }
  if (what === "single") { map.closePopup(); return ptSingle(it.group, [it.key]); }
  if (what === "home") {
    if (d.moved.has(it.key)) d.moved.delete(it.key); else d.moved.set(it.key, it.home);
    map.closePopup();
    return ptDraw();
  }
  if (what === "view") return d.own ? (await lmLoad(), window.AB_landmark3d(it.key)) : window.AB_landmark3d(it.key, { title: it.name, source: d.source });
  if (what !== "edit") return;
  if (d.own) { await lmLoad(); map.closePopup(); LM.sel = it.key; goArea("landmarks"); go("lm-view"); lmDraw(); return lmEdit(it.key); }
  const ok = await ask("In dein Landmarken-Set übernehmen?", `<p>Textur und Modell änderst du an einer Kopie: „${esc(it.name)}“ kommt in den Reiter „Landmarken“ und wird hier zum Ausschalten vorgemerkt. Das Paket „${esc(d.title)}“ behält seine Dateien.</p>`,
    [["", "Abbrechen"], ["go", "Übernehmen", "primary"]]);
  if (ok !== "go") return;
  const r = await withBusy("Modell wird übernommen …", () => api("/api/packs_take", { source: d.source, key: it.key }));
  if (!r) return;
  d.off.add(it.key); map.closePopup(); ptDraw();
  lmGot(r); await loadLibrary();
  LM.sel = r.added[0];
  goArea("landmarks"); go("lm-view"); lmDraw(); lmShow(LM.sel);
}
function ptMoving(key) {
  if (PT.moving === key) return;
  PT.moving = key;
  hint(key ? "Auf der Karte die neue Stelle anklicken, Esc bricht ab" : "");
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && PT.moving) ptMoving(null); });
map.on("click", (e) => {
  const it = PT.moving && inArea("tools") && ptItem(PT.moving);
  if (!it) return;
  ptMoving(null);
  PT.D.moved.set(it.key, { lat: e.latlng.lat, lon: e.latlng.lng, heading: ptAt(it).heading });
  ptDraw();
});
// Klick auf eine Zeile oder ihren Haken
function ptUnder(node) {
  const [tile, group] = node.slice(1).split("/");
  return PT.D.items.filter((x) => x.tile === tile && (group === undefined || ptGroupOf(x) === group));
}
$("#pt-tree").addEventListener("change", (e) => {
  const li = e.target.closest("li"), its = li.dataset.node ? ptUnder(li.dataset.node) : [ptItem(li.dataset.key)];
  its.forEach((x) => PT.D.off[e.target.checked ? "delete" : "add"](x.key));
  ptDraw();
});
$("#pt-tree").addEventListener("click", (e) => {
  if (!e.target.closest(".lm-go")) return;
  const li = e.target.closest("li"), node = li.dataset.node;
  if (ptMark(node ? ptUnder(node)[0].key : li.dataset.key, e, node && ptUnder(node).map((x) => x.key))) return;
  if (!node) { const p = ptAt(ptItem(li.dataset.key)); ptCentre(p); return ptSelect(li.dataset.key); }
  PT.sel = node; PT.open[PT.open.has(node) ? "delete" : "add"](node);
  ptDrawDive();
});
$("#pt-check").addEventListener("click", async () => {
  const d = await withBusy("Modelle, Texturen und Stellen werden geprüft …", () => api("/api/packs_check", { source: PT.D.source }));
  if (!d) return;
  PT.D.bad = d.items;
  const n = Object.keys(d.items).length;
  PT.D.checkNotes = [n ? `${n} von ${PT.D.items.length} Einträgen sind auffällig.` : "Alles in Ordnung.", ...d.notes];
  for (const it of PT.D.items) if (d.items[it.key]) { PT.open.add(`t${it.tile}`); PT.open.add(`t${it.tile}/${ptGroupOf(it)}`); }
  ptDrawDive();
});
function ptSingle(group, keys) {
  const members = PT.D.items.filter((x) => x.group === group).map((x) => x.key), had = PT.D.split.get(group);
  const take = keys === null || had === null ? null : [...new Set([...(had || []), ...keys])];
  // Eine Gruppe aus einer Landmarke gibt es nicht
  PT.D.split.set(group, take === null || members.length - take.length < 2 ? null : take);
  ptDraw();
}
$("#pt-split").addEventListener("click", async () => {
  const d = PT.D, open = d.groups.filter((g) => d.items.some((x) => ptGroupOf(x) === g.id));
  if (!d.own) {                                                // sagen, woran es liegt, statt den Knopf zu sperren
    const mine = PT.packs.find((p) => p.kind === "set" && p.folder);
    const v = await ask("Gruppe aufteilen", `<p>Aufteilen lassen sich nur Gruppen in deinem eigenen Landmarken-Set in X-Plane. „${esc(d.title)}“ ist ${d.installed ? "ein anderes Paket" : "eine Kopie außerhalb von X-Plane"}.</p>`,
      mine ? [["", "Schließen"], ["set", "Mein Set öffnen", "primary"]] : [["", "Schließen", "primary"]]);
    return void (v === "set" && ptOpen(mine.folder));
  }
  if (!open.length) return void ask("Gruppe aufteilen", `<p>${d.groups.length ? "Alle Gruppen sind schon aufgelöst." : "In deinem Set gibt es noch keine Gruppe. Gruppen entstehen im Reiter „Landmarken“ beim Importieren „als Gruppe“."}</p>`, [["ok", "Schließen", "primary"]]);
  const at = PT.sel?.includes("/") ? PT.sel.split("/")[1] : ptItem(PT.sel) ? ptGroupOf(ptItem(PT.sel)) : "";
  const list = (id) => d.items.filter((x) => ptGroupOf(x) === id).map((x) => `<label class="check"><input type="checkbox" class="pt-one" value="${esc(x.key)}"> ${esc(x.name)}</label>`).join("");
  const first = open.find((g) => g.id === at) || open[0];
  const answer = ask("Gruppe aufteilen", `<label>Gruppe <select id="pt-split-group">${open.map((g) => `<option value="${esc(g.id)}"${g === first ? " selected" : ""}>${esc(g.name)}</option>`).join("")}</select></label>
    <p>Löse alle heraus, oder nur die angekreuzten. Der Rest bleibt eine Gruppe.</p><div id="pt-split-list" class="pt-split">${list(first.id)}</div>`,
    [["", "Abbrechen"], ["some", "Angekreuzte herauslösen"], ["all", "Alle einzeln", "primary"]]);
  $("#pt-split-group").addEventListener("change", (e) => { $("#pt-split-list").innerHTML = list(e.target.value); });
  const v = await answer, group = $("#pt-split-group").value, some = $$(".pt-one:checked").map((x) => x.value);
  if (v === "all") ptSingle(group, null);
  if (v === "some" && some.length) ptSingle(group, some);
});
$("#pt-update").addEventListener("click", () => {
  if ($("#pt-newer-box").classList.toggle("hidden") === false) $("#pt-newer").focus();
});
async function ptUpdate() {
  const newer = $("#pt-newer").value.trim(), d = PT.D;
  if (!newer) return $("#pt-newer").focus();
  if (ptDiveCount()) return alert("Bitte die vorgemerkten Änderungen zuerst übernehmen.");
  const r = await withBusy("Neue Fassung wird vorbereitet …", () => api("/api/packs_update", { source: d.source, newer }));
  if (!r) return;
  $("#pt-newer").value = ""; $("#pt-newer-box").classList.add("hidden");
  if (await ptOffer(r, "Die neue Fassung ist vorbereitet. Schalter und Verschiebungen bleiben erhalten.")) await ptOpen(d.source, true);
}
$("#pt-newer-go").addEventListener("click", ptUpdate);
$("#pt-newer").addEventListener("ab-picked", ptUpdate);
lmZip("#pt-newer-zip", "#pt-newer-file", "#pt-newer", ptUpdate);

// ------------------------------------------------------------------ Übernehmen
const ptCount = () => ptListCount() + ptDiveCount();
$("#pt-apply").addEventListener("click", async () => {
  if (ptListCount()) {
    const d = await withBusy("Liste wird vorbereitet …", () => api("/api/packs_list", ptListWish()));
    if (!d) return;
    await ptOffer(d, "Die Änderung an der scenery_packs.ini ist vorbereitet.");
  }
  if (!ptDiveCount()) return;
  const D = PT.D;
  const d = await withBusy("Paket wird vorbereitet …", () => api("/api/packs_apply", { source: D.source, off: [...D.off], moved: Object.fromEntries(D.moved),
    split: [...D.split].map(([group, take]) => ({ group, take })) }));
  if (!d) return;
  const id = d.change.id;
  if (await ptOffer(d, `Die Bearbeitung von „${D.title}“ ist vorbereitet.`)) lmLoad();
  await ptOpen(D.source, true);                                 // zeigt, was jetzt wirklich in X-Plane steht
  PT.change = id; PT.made = ptKey(); ptDraw();
});
function ptDraw() {
  const n = ptCount(), on = PT.packs.filter((p) => p.on).length;
  ptDrawList(); ptDrawMerge(); ptDrawDive();
  $("#pt-count").textContent = n === 1 ? "1 Änderung vorgemerkt" : `${n} Änderungen vorgemerkt`;
  $("#pt-apply").disabled = !n;
  stepInfo("pt-list", PT.packs.length ? `${on} von ${PT.packs.length} eingeschaltet` : "scenery_packs.ini", ptListCount() ? false : undefined);
  stepInfo("pt-merge", PT.merge.length ? `${PT.merge.length} ausgewählt` : "ZIP oder Ordner");
  stepInfo("pt-dive", PT.D ? PT.D.title : "Paket öffnen und einzeln bearbeiten", PT.D ? undefined : false);
}

// ------------------------------------------------------------------ Reiter und Zwischenstand
const ptKey = () => (ptCount() || PT.merge.length || PT.D || PT.change ? JSON.stringify([ptListWish(), PT.merge, PT.D && [PT.D.source, [...PT.D.off], [...PT.D.moved], [...PT.D.split]]]) : "");
registerArea("tools", {
  ready: () => ptCount() > 0 || PT.merge.length > 0 || !!PT.D,
  key: ptKey,
  phase: () => (PT.change && PT.made === ptKey() ? changePhase(PT.change) : ptCount() || PT.merge.length || PT.D ? "offen" : "leer"),
  dump: () => ({ list: ptListWish(), merge: PT.merge, neu: $("#pt-to-new").checked, name: $("#pt-name").value, change: PT.made === ptKey() ? PT.change : "", step: NAV.step.tools,
    dive: PT.D && { source: PT.D.source, off: [...PT.D.off], moved: [...PT.D.moved], split: [...PT.D.split] } }),
  async load(d) {
    PT.merge = d?.merge || []; PT.change = ""; PT.made = "";
    $("#pt-to-set").checked = !d?.neu; $("#pt-to-new").checked = !!d?.neu; $("#pt-name").value = d?.name || "";
    $("#si-list").innerHTML = ""; $("#si-fix").classList.add("hidden");
    ptClose();
    resetSteps("tools");
    if (d || PT.loaded) await ptLoad();
    for (const p of PT.packs) if (d?.list.on.includes(p.key)) p.on = true; else if (d?.list.off.includes(p.key)) p.on = false;
    for (const m of d?.list.moves || []) ptMove(m.key, m.before);
    if (d?.dive && await ptOpen(d.dive.source, true)) {
      const has = (k) => PT.D.byKey.has(k);                     // das Paket kann inzwischen anders aussehen
      Object.assign(PT.D, { off: new Set(d.dive.off.filter(has)), moved: new Map(d.dive.moved.filter(([k]) => has(k))), split: new Map(d.dive.split) });
    }
    NAV.step.tools = d?.step || "pt-check";
    ptDraw(); navDraw();
    if (d?.change) { PT.change = d.change; PT.made = ptKey(); }
  },
});
let ptWas = false;
window.addEventListener("ab-nav", () => {
  const on = inArea("tools");
  if (on && !ptWas) { PT.layer.addTo(map); if (!PT.loaded || !ptListCount()) ptLoad(true); }
  if (!on && ptWas) { PT.layer.remove(); ptMoving(null); map.closePopup(); }
  ptWas = on;
  $("#pt-view").classList.toggle("hidden", !on || !PT.D);
});
// Nach dem Rückgängigmachen unter „Änderungen“ stimmt die Ansicht nicht mehr
window.addEventListener("ab-changes", () => { if (PT.D && !ptDiveCount() && !inArea("tools")) ptClose(); });
