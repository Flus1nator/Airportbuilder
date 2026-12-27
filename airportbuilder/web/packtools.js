/* Reiter „Tools“: Pakete schalten, ordnen und zusammenführen, dazu der Deepdive in ein Paket oder mehrere zugleich. */
"use strict";

// packs: Liste wie in der scenery_packs.ini. was: Zustand davor. moves: Umstellungen in ihrer Reihenfolge. merge: Quellen.
// marks: ausgewählte Objekte im Deepdive, from: Anfang einer Auswahl mit Umschalt.
// D: geöffnete Pakete (packs) mit allen Objekten (items, it.p ist das Paket, it.id die Kennung darin), off (abgeschaltet), deleted (wird gelöscht),
//    moved (neue Lage), split (Gruppe -> null für alle oder Kennungen) und extra (Vorgemerktes in Paketen, die nicht geöffnet sind)
const PT = { packs: [], was: new Map(), moves: [], merge: [], D: null, marks: new Set(), from: null, change: "", made: "", moving: null, sel: null, layer: L.layerGroup(), pins: new Map(), open: new Set(), nodes: new Map(), levels: ["region", "group", "kind"], chosen: false, loaded: false };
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
  $("#pt-dive-pick").innerHTML = '<option value="">Paket wählen …</option>' + PT.packs.filter((p) => ptDives(p) && p.folder).map((p) => `<option value="${esc(p.folder)}"${PT.D?.packs.length === 1 && PT.D.folder === p.folder ? " selected" : ""}>${esc(p.name)}</option>`).join("");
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
  const d = await withBusy("Pakete werden zusammengeführt …", () => api("/api/packs_merge", { sources: PT.merge, target, name: $("#pt-name").value.trim() }), true);
  if (!d) return;
  PT.merge = []; $("#pt-name").value = "";
  if (target === "set") { await lmLoad(); await loadLibrary(); }
  await ptOffer(d, target === "set" ? "Die Landmarken sind für dein Set vorbereitet. Die Quellen werden dabei ausgeschaltet, nicht gelöscht." : "Das neue Paket ist fertig. Die Quellen werden dabei ausgeschaltet, nicht gelöscht.");
});
$("#pt-overlays").addEventListener("click", async () => {
  const d = await withBusy("Overlays werden zusammengelegt …", () => api("/api/packs_overlays", {}), true);
  if (d) await ptOffer(d, "Alle eigenen Overlays kommen in „yAirportbuilder_Overlays“, samt Straßen und Leitungen. Die übrigen Ordner werden ausgeschaltet.");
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
const ptArea = () => { const b = map.getBounds(); return [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()]; };
// source: ein Paket oder eine Liste. area: nur dieser Kartenausschnitt [Süd, West, Nord, Ost]
async function ptOpen(source, keep, area) {
  const sources = [].concat(source), one = sources.length === 1;
  const got = await withBusy(one ? "Paket wird geöffnet …" : "Pakete werden geöffnet …", async () => {
    const packs = [], big = [], notes = [];
    let empty = "";
    for (const s of sources) {
      try {
        const d = await api("/api/packs_open", { source: s, area });
        if (d.packs) return d;
        if (d.empty) empty = d.empty; else if (d.big) big.push(d.big); else packs.push({ ...d, source: s });
      } catch (e) {
        if (one || e instanceof Stopped) throw e;
        notes.push(e.message);
      }
    }
    if (!packs.length && !big.length) throw new Error(notes[0] || (one && empty) || "Im Kartenausschnitt stehen keine Objekte aus diesen Paketen.");
    return { open: packs, big, notes };
  }, true);
  if (!got) return false;
  if (got.packs) {                                             // mehrere Pakete in einem Ordner oder ZIP
    const pick = ask("Welches Paket öffnen?", `<p>Darin stecken mehrere Pakete.</p><label>Paket <select id="pt-which">${got.packs.map((p) => `<option value="${esc(p.folder)}">${esc(p.name)}</option>`).join("")}</select></label>`,
      [["", "Abbrechen"], ["go", "Öffnen", "primary"]]);
    if (await pick !== "go") return false;
    return ptOpen($("#pt-which").value, keep, area);
  }
  if (got.big.length) {
    const v = await ask("Nur den Kartenausschnitt öffnen?", `<p>${esc(got.big.join(" "))}</p><p>Öffne deshalb nur, was auf der Karte gerade zu sehen ist. Schiebe und zoome die Karte vorher an die gewünschte Stelle.</p>`,
      [["", "Abbrechen"], ["go", "Kartenausschnitt öffnen", "primary"]]);
    return v === "go" && ptOpen(source, keep, ptArea());
  }
  if (!keep && ptDiveCount() && !confirm(`Die Bearbeitung von „${PT.D.title}“ ist noch nicht übernommen. Trotzdem ein anderes Paket öffnen?`)) return false;
  const packs = got.open, items = [], groups = new Map(), single = packs.length === 1;
  packs.forEach((p, n) => {
    for (const x of p.items) items.push(Object.assign(x, { id: x.key, key: single ? x.key : `${n}|${x.key}`, p }));
    for (const g of p.groups) groups.set(g.id, g);
    delete p.items;
  });
  PT.D = { ...packs[0], title: single ? packs[0].title : `${packs.length} Pakete`, packs, items, groups: [...groups.values()], notes: [...packs.flatMap((p) => p.notes.map((t) => (single ? t : `${p.title}: ${t}`))), ...got.notes],
    source: single ? sources[0] : packs.map((p) => p.source), area, own: single && packs[0].own, byKey: new Map(items.map((x) => [x.key, x])), off: new Set(items.filter((x) => !x.on).map((x) => x.key)),
    deleted: new Set(), moved: new Map(), split: new Map(), extra: new Map(), bad: null, pairs: {}, around: !!(keep && PT.D?.around) };
  PT.sel = null; PT.marks.clear(); PT.from = null; ptMoving(null);
  if (!PT.chosen) PT.levels = single ? ["region", "group", "kind"] : ["region", "area", "pack", "group", "kind"];
  PT.open = new Set(items.length > 200 ? [] : items.flatMap(ptPath));
  $("#pt-dive-path").value = single ? packs[0].folder : "";
  goArea("tools"); go("pt-dive"); ptDraw();
  if (!area) ptFit();
  return true;
}
$("#pt-many").addEventListener("click", async () => {
  if (!PT.loaded) await ptLoad();
  const open = new Set(PT.D?.packs.map((p) => p.folder)), list = PT.packs.filter((p) => ptDives(p) && p.folder);
  const answer = ask("Mehrere Pakete öffnen", `<div class="pt-split">${list.map((p) => `<label class="check"><input type="checkbox" class="pt-one" value="${esc(p.folder)}"${open.has(p.folder) ? " checked" : ""}> ${esc(p.name)}</label>`).join("")}</div>
    <label class="check"><input type="checkbox" id="pt-many-area"> nur den Kartenausschnitt</label>`, [["", "Abbrechen"], ["go", "Öffnen", "primary"]]);
  if (await answer !== "go") return;
  const want = $$(".pt-one:checked").map((x) => x.value);
  if (want.length) ptOpen(want, false, $("#pt-many-area").checked ? ptArea() : undefined);
});
// Alles, was auf der Karte zu sehen ist, aus allen eingeschalteten Paketen
async function ptAround() {
  const area = ptArea(), d = await withBusy("Pakete im Kartenausschnitt werden gesucht …", () => api("/api/packs_around", { area }), true);
  if (!d) return;
  if (!d.packs.length) return void alert("Im Kartenausschnitt steht kein eingeschaltetes Paket mit Objekten.");
  if (await ptOpen(d.packs.map((p) => p.folder), false, area)) PT.D.around = true;
}
$("#pt-around").addEventListener("click", ptAround);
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
  const d = PT.D, extra = [...d.extra.values()].reduce((n, x) => n + x.off.size + x.deleted.size, 0);
  return d.items.filter((x) => x.on === d.off.has(x.key) && !d.deleted.has(x.key)).length + d.moved.size + d.split.size + d.deleted.size + extra;
}
const ptEdit = (it) => !it.p.locked && (it.p.own || it.p.installed);
// Baum: Die Ebenen wählt der Nutzer. Ein Objekt ohne Wert auf einer Ebene (etwa ohne Gruppe) rutscht eine höher.
const PT_LEVELS = { region: "Region", area: "Bereich", pack: "Paket", group: "Gruppe", kind: "Art" };
const PT_FEW = 8;                                              // so wenige Objekte brauchen von selbst keine Ebene „Art“
function ptValue(level, it) {
  return level === "region" ? it.tile : level === "area" ? it.p.area : level === "pack" ? it.p.title : level === "group" ? ptGroupOf(it) : it.kind;
}
const ptNode = (level, value) => (level === "region" ? `t${value}` : level === "group" ? value : `${level}:${value}`);
function ptPath(it) {                                          // Kennungen aller Zeilen über einem Objekt
  let id = "";
  return PT.levels.map((l) => [l, ptValue(l, it)]).filter(([, v]) => v).map(([l, v]) => (id += (id ? "/" : "") + ptNode(l, v)));
}
// Kinder einer Zeile: { nodes: [{ id, level, value, items }], items } (items: Objekte direkt darunter)
function ptSplitUp(its, deep, id) {
  const level = PT.levels[deep];
  if (!level) return { nodes: [], items: its };
  if (level === "kind" && !PT.chosen && its.length <= PT_FEW) return ptSplitUp(its, deep + 1, id);
  const by = new Map(), rest = [];
  for (const it of its) { const v = ptValue(level, it); if (v) (by.get(v) || by.set(v, []).get(v)).push(it); else rest.push(it); }
  const nodes = [...by].map(([value, items]) => ({ id: (id ? id + "/" : "") + ptNode(level, value), level, value, items, deep }));
  if (level !== "group") nodes.sort((a, b) => a.value.localeCompare(b.value));
  if (!rest.length) return { nodes, items: [] };
  const more = ptSplitUp(rest, deep + 1, id);
  return { nodes: [...nodes, ...more.nodes], items: more.items };
}
function ptOrder(its = PT.D.items, deep = 0) {                  // Reihenfolge der Objekte in der Liste
  const t = ptSplitUp(its, deep, "");
  return [...t.nodes.flatMap((n) => ptOrder(n.items, n.deep + 1)), ...t.items];
}
const ptGroupName = (id) => PT.D.groups.find((g) => g.id === id)?.name || "Gruppe";
const ptLabel = (n) => (n.level === "region" ? `Region ${n.value}` : n.level === "group" ? ptGroupName(n.value) : n.value);
function ptDrawLevels() {
  $("#pt-levels").innerHTML = Object.keys(PT_LEVELS).map((_, n) => `<select data-level="${n}" aria-label="Ebene ${n + 1}" title="Ebene ${n + 1} der Liste. „–“ lässt sie weg.">` +
    `<option value="">–</option>${Object.entries(PT_LEVELS).map(([k, t]) => `<option value="${k}"${PT.levels[n] === k ? " selected" : ""}>${t}</option>`).join("")}</select>`).join("");
}
$("#pt-levels").addEventListener("change", (e) => {
  const n = Number(e.target.dataset.level), next = [...PT.levels];
  next[n] = e.target.value;
  PT.levels = next.filter((x, i, a) => x && (i === n || x !== e.target.value) && (i === n || a.indexOf(x) === i));      // jede Ebene nur einmal, die neue Wahl gilt
  PT.chosen = true; PT.sel = null;
  PT.open = new Set(PT.D.items.length > 200 ? [] : PT.D.items.flatMap(ptPath));
  ptDrawDive();
});
function ptRow(cls, id, label, its, more) {
  PT.nodes.set(id, its);
  const on = its.filter((x) => !PT.D.off.has(x.key)).length, open = PT.open.has(id);
  return `<li class="${cls}${PT.sel === id ? " sel" : ""}" data-node="${esc(id)}"><input type="checkbox" aria-label="${esc(label)}"${on ? " checked" : ""}${its.some(ptEdit) ? "" : " disabled"} data-part="${on && on < its.length ? 1 : ""}">
    <button type="button" class="lm-go grow" aria-expanded="${open}">${open ? "▾" : "▸"} ${more}${esc(label)}</button><span class="pill ${on ? "rt-new" : "rt-old"}">${on ? its.length : "aus"}</span></li>`;
}
function ptLeaf(it, deep) {
  const on = !PT.D.off.has(it.key), bad = PT.D.bad?.[it.key];
  const [cls, text] = PT.D.deleted.has(it.key) ? ["rt-bad", "wird gelöscht"] : !on ? ["rt-old", "aus"] : bad ? [/fehlt|defekt/.test(bad) ? "rt-bad" : "ch-back", bad] : PT.D.moved.has(it.key) ? ["ch-ready", "verschoben"] : PT.D.bad ? ["rt-new", "ok"] : ["rt-new", "an"];
  return `<li class="pt-l${deep}${PT.sel === it.key ? " sel" : ""}${PT.marks.has(it.key) ? " marked" : ""}" aria-selected="${PT.marks.has(it.key)}" data-key="${esc(it.key)}"><input type="checkbox" aria-label="${esc(it.name)}"${on ? " checked" : ""}${ptEdit(it) ? "" : " disabled"}>
    <button type="button" class="lm-go grow">${esc(it.name)}</button><span class="pill ${cls}">${esc(text)}</span></li>`;
}
const PT_MAX = 1500;                                           // mehr Zeilen auf einmal machen die Liste zäh
function ptDrawDive() {
  const d = PT.D;
  $("#pt-view").classList.toggle("hidden", !d || !inArea("tools"));
  PT.layer.clearLayers(); PT.pins.clear();
  if (!d) return;
  const rows = [];
  PT.nodes = new Map();
  const walk = (its, deep, id, at) => {
    const t = ptSplitUp(its, deep, id);
    for (const n of t.nodes) {
      rows.push(ptRow(`pt-l${at}`, n.id, ptLabel(n), n.items, n.level === "group" ? "Gruppe: " : ""));
      if (PT.open.has(n.id)) walk(n.items, n.deep + 1, n.id, at + 1);
    }
    for (const x of t.items) rows.push(ptLeaf(x, at));
  };
  walk(d.items, 0, "", 0);
  ptDrawLevels();
  $("#pt-title").textContent = `Deepdive: ${d.title}`;
  $("#pt-tree").innerHTML = rows.slice(0, PT_MAX).join("") + (rows.length > PT_MAX ? `<li class="muted small">${rows.length - PT_MAX} weitere Zeilen. Klappe eine Region zu, um sie zu sehen.</li>` : "");
  $$("#pt-tree [data-part='1']").forEach((x) => { x.indeterminate = true; });
  $("#pt-notes").innerHTML = [d.locked, d.packs.length === 1 && !d.own && !d.installed ? "Dieses Paket liegt nicht in „Custom Scenery“ und lässt sich nur ansehen. Mit Schritt 3 kommt es nach X-Plane." : "", ...d.notes, ...(d.checkNotes || [])].filter(Boolean).map((t) => `<p>${esc(t)}</p>`).join("");
  $("#pt-update").disabled = d.packs.length > 1 || d.own || !d.installed || !!d.locked;
  $("#pt-repair").classList.toggle("hidden", !d.bad || !Object.keys(d.bad).length);
  $("#pt-pairs").classList.toggle("hidden", !Object.keys(d.pairs).length);
  $("#pt-again").classList.toggle("hidden", !d.area);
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
    const order = ptOrder().map((x) => x.key);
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
  const n = PT.marks.size, its = [...PT.marks].map(ptItem), edit = its.some(ptEdit);
  $("#pt-marks").classList.toggle("hidden", !n);
  $("#pt-marks-count").textContent = `${n} ausgewählt`;
  for (const b of $$("#pt-marks [data-marks]")) {
    const what = b.dataset.marks;
    b.disabled = ["on", "off", "delete"].includes(what) && !edit;
    if (what === "single") b.classList.toggle("hidden", !its.some((x) => ptGroupOf(x) && (x.p.own || ptGroupOf(x).startsWith("d:"))));
  }
}
$("#pt-marks").addEventListener("click", async (e) => {
  const what = e.target.dataset.marks, keys = [...PT.marks], d = PT.D;
  if (!what) return;
  if (what === "on" || what === "off") keys.filter((k) => ptEdit(ptItem(k))).forEach((k) => { d.deleted.delete(k); d.off[what === "on" ? "delete" : "add"](k); });
  if (what === "delete") return ptDelete(keys);
  if (what === "view") return ptView3d(keys);
  if (what === "group") return ptCollect(keys);
  if (what === "single") {
    const by = new Map(), loose = keys.filter((k) => ptGroupOf(ptItem(k)).startsWith("d:"));
    if (loose.length) { if (await withBusy("Gruppe wird geändert …", () => api("/api/packs_ungroup", { parts: ptParts(loose) }))) loose.forEach((k) => { ptItem(k).group = ""; }); }
    for (const k of keys.filter((k) => ptItem(k).p.own)) { const g = ptGroupOf(ptItem(k)); if (g) by.set(g, [...(by.get(g) || []), k]); }
    for (const [g, ks] of by) ptSingle(g, ks);
  }
  if (what === "extract") return ptExtract(keys);
  if (what === "none") PT.marks.clear();
  ptDraw();
});
// Auswahl nach Paketen: [{ source, keys }]
function ptParts(keys) {
  const by = new Map();
  for (const it of keys.map(ptItem)) by.set(it.p, [...(by.get(it.p) || []), it.id]);
  return [...by].map(([p, ids]) => ({ source: p.source, keys: ids }));
}
function ptDelete(keys) {
  const d = PT.D, its = keys.map(ptItem).filter(ptEdit), on = its.some((x) => !d.deleted.has(x.key));
  its.forEach((x) => d.deleted[on ? "add" : "delete"](x.key));
  map.closePopup(); ptDraw();
}
const ptThing = (it) => ({ ...it, ...ptAt(it), id: it.id, name: it.name, path: it.path, source: it.p.source, own: it.p.own, title: it.p.title });
async function ptView3d(keys) {
  const its = keys.map(ptItem);
  if (its.some((x) => x.p.own)) await lmLoad();
  window.AB_packs3d.show(its.map(ptThing));
}
async function ptCollect(keys) {
  const its = keys.map(ptItem), parts = ptParts(keys);
  if (ptDiveCount()) return void ask("Zuerst übernehmen", "<p>Hier ist noch etwas vorgemerkt. Bitte zuerst übernehmen oder die Pakete neu öffnen.</p>", [["ok", "Schließen", "primary"]]);
  const own = its.some((x) => x.p.own);
  const answer = ask("Gruppe bilden", `<p>${keys.length} Objekt${keys.length === 1 ? "" : "e"} aus ${parts.length === 1 ? "einem Paket" : `${parts.length} Paketen`}.</p><label>Name der Gruppe <input id="pt-group-name" type="text" maxlength="60" list="pt-group-names" value=""></label>
    <datalist id="pt-group-names">${PT.D.groups.map((g) => `<option value="${esc(g.name)}">`).join("")}</datalist>
    <label class="check"><input type="radio" name="pt-into" value="gruppe"${own ? " disabled" : " checked"}> nur im Deepdive gruppieren, X-Plane bleibt unverändert</label>
    <label class="check"><input type="radio" name="pt-into" value="set"${own ? " checked" : ""}> in mein Landmarken-Set übernehmen</label>
    <label class="check"><input type="radio" name="pt-into" value="neu"${own ? " disabled" : ""}> in ein neues Paket mit diesem Namen übernehmen</label>
    <p class="muted small">Beim Übernehmen gehen die Objekte in ihren bisherigen Paketen aus. Das lässt sich unter „Änderungen“ zurücknehmen.</p>`, [["", "Abbrechen"], ["go", "Gruppe bilden", "primary"]]);
  if (await answer !== "go") return;
  const name = $("#pt-group-name").value.trim(), target = $$("[name=pt-into]").find((x) => x.checked)?.value;
  const r = await withBusy("Gruppe wird gebildet …", () => api("/api/packs_collect", { parts, name, target }), true);
  if (!r) return;
  const D = PT.D;
  if (target !== "gruppe") {
    const id = r.change.id, home = target === "set" ? PT.packs.find((p) => p.kind === "set")?.folder : "";
    if (await ptOffer(r, `Die Gruppe „${name}“ ist vorbereitet.`) && target === "set") { await lmLoad(); await loadLibrary(); }
    await ptOpen(own || !home ? D.source : [...new Set([].concat(D.source, home))], true, D.area);
    PT.change = id; PT.made = ptKey();
    return ptDraw();
  }
  if (!D.groups.some((g) => g.id === r.group)) D.groups.push({ id: r.group, name: r.name });
  its.forEach((x) => { x.group = r.group; });
  PT.marks.clear();
  its.forEach((x) => ptPath(x).slice(0, -1).forEach((i) => PT.open.add(i)));
  ptDraw();
}
async function ptExtract(keys) {
  const d = PT.D;
  if (ptParts(keys).length > 1) return ptCollect(keys);         // aus mehreren Paketen: als Gruppe in ein neues
  if (ptDiveCount()) return void ask("Zuerst übernehmen", "<p>In diesem Paket ist noch etwas vorgemerkt. Bitte zuerst übernehmen oder das Paket neu öffnen.</p>", [["ok", "Schließen", "primary"]]);
  const name = keys.length === 1 ? ptItem(keys[0]).name : `${d.title} Auswahl`;
  const v = await ask(keys.length === 1 ? "1 Objekt extrahieren" : `${keys.length} Objekte extrahieren`, `<p>Die Auswahl kommt mit ihren Modellen und Texturen in ein eigenes Paket.${d.own || d.installed ? ` In „${esc(d.title)}“ wird sie ausgeschaltet, nicht gelöscht.` : ""}</p>
    <label>Name des neuen Pakets <input id="pt-extract-name" type="text" maxlength="60" value="${esc(name)}"></label>`, [["", "Abbrechen"], ["go", "Extrahieren", "primary"]]);
  if (v !== "go") return;
  const r = await withBusy("Paket wird angelegt …", () => api("/api/packs_extract", { source: ptItem(keys[0]).p.source, keys: keys.map((k) => ptItem(k).id), name: $("#pt-extract-name").value.trim() }));
  if (!r) return;
  const id = r.change.id;
  if (await ptOffer(r, "Das neue Paket ist vorbereitet.") && d.own) lmLoad();
  await ptOpen(d.source, true, d.area);
  PT.change = id; PT.made = ptKey(); ptDraw();
}
function ptSelect(key) {
  const it = ptItem(key);
  PT.sel = key;
  if (it) ptPath(it).forEach((id) => PT.open.add(id));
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
  single: "Löst diese Landmarke aus ihrer Gruppe. Sie bleibt im Set.", del: "Merkt das Objekt zum Löschen vor. Es verschwindet aus dem Paket, unter „Änderungen“ lässt es sich zurückholen.",
  pair: "Zeigt dieses Objekt und sein Gegenstück in zwei 3D-Fenstern nebeneinander.", toggle: "Merkt das Objekt zum Ein- oder Ausschalten vor. Gelöscht wird nichts.",
  move: "Danach auf der Karte die neue Stelle anklicken.", home: "Setzt das Objekt wieder an seine Stelle zurück." };
function ptPopup(it) {
  const p = ptAt(it), d = PT.D, edit = ptEdit(it), off = d.off.has(it.key);
  const b = (what, text) => `<button type="button" class="btn tiny" data-do="${what}" title="${PT_TIPS[what]}">${text}</button>`;
  const html = `<div class="ap-pop pt-pop" data-key="${esc(it.key)}"><b>${esc(it.name)}</b><div class="pills">${edit ? b("edit", it.p.own ? "Bearbeiten" : "Textur ändern oder ersetzen") : ""}${b("view", "In 3D ansehen")}${d.pairs[it.key] ? b("pair", "Vergleichen") : ""}${edit ? b("del", d.deleted.has(it.key) ? "Nicht löschen" : "Löschen") : ""}${edit && it.p.own && ptGroupOf(it) ? b("single", "Herauslösen") : ""}${edit ? b("toggle", off ? "Einschalten" : "Ausschalten") + b("move", "Verschieben") : ""}</div>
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
  if (what === "del") return ptDelete([it.key]);
  if (what === "pair") return ptCompare(it.key);
  if (what === "move") { map.closePopup(); return ptMoving(it.key); }
  if (what === "single") { map.closePopup(); return ptSingle(it.group, [it.key]); }
  if (what === "home") {
    if (d.moved.has(it.key)) d.moved.delete(it.key); else d.moved.set(it.key, it.home);
    map.closePopup();
    return ptDraw();
  }
  if (what === "view") return it.p.own ? (await lmLoad(), window.AB_landmark3d(it.id)) : window.AB_landmark3d(it.id, { title: it.name, source: it.p.source });
  if (what !== "edit") return;
  if (it.p.own) { await lmLoad(); map.closePopup(); LM.sel = it.id; goArea("landmarks"); go("lm-view"); lmDraw(); return lmEdit(it.id); }
  const ok = await ask("In dein Landmarken-Set übernehmen?", `<p>Textur und Modell änderst du an einer Kopie: „${esc(it.name)}“ kommt in den Reiter „Landmarken“ und wird hier zum Ausschalten vorgemerkt. Das Paket „${esc(it.p.title)}“ behält seine Dateien.</p>`,
    [["", "Abbrechen"], ["go", "Übernehmen", "primary"]]);
  if (ok !== "go") return;
  const r = await withBusy("Modell wird übernommen …", () => api("/api/packs_take", { source: it.p.source, key: it.id }));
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
const ptUnder = (node) => PT.nodes.get(node) || [];
$("#pt-tree").addEventListener("change", (e) => {
  const li = e.target.closest("li"), its = li.dataset.node ? ptUnder(li.dataset.node) : [ptItem(li.dataset.key)];
  its.filter(ptEdit).forEach((x) => PT.D.off[e.target.checked ? "delete" : "add"](x.key));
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
  const D = PT.D, rules = $$("#pt-rules input:checked").map((x) => x.value);
  const found = await withBusy("Pakete werden geprüft …", async () => {
    const out = { items: {}, pairs: {}, notes: [] };
    for (const p of D.packs) {
      const d = await api("/api/packs_check", { source: p.source, rules, area: D.area }), key = (id) => (D.packs.length === 1 ? id : `${D.packs.indexOf(p)}|${id}`);
      for (const [k, v] of Object.entries(d.items)) if (D.byKey.has(key(k))) out.items[key(k)] = v;
      for (const [k, v] of Object.entries(d.pairs)) if (D.byKey.has(key(k))) out.pairs[key(k)] = v;
      out.notes.push(...d.notes);
    }
    return out;
  }, true);
  if (!found || PT.D !== D) return;
  D.bad = found.items; D.pairs = found.pairs;
  const n = Object.keys(found.items).length;
  D.checkNotes = [n ? `${n} von ${D.items.length} Einträgen sind auffällig.` : "Alles in Ordnung.", ...found.notes];
  if (n <= 200) for (const it of D.items) if (found.items[it.key]) ptPath(it).forEach((id) => PT.open.add(id));
  ptDrawDive();
});
// ---- Vergleichen: ein Objekt und sein Gegenstück, das auch in einem nicht geöffneten Paket stehen kann
function ptPartner(key) {
  const g = PT.D.pairs[key], it = PT.D.items.find((x) => x.id === g.key && x.p.folder === g.source);
  return it ? { ...ptThing(it), at: it } : { ...g, id: g.key };
}
function ptCompare(key) {
  const d = PT.D, all = Object.keys(d.pairs).filter((k) => !ptTwin(k, d) || k === key), a = ptItem(key), b = ptPartner(key), g = d.pairs[key];
  const extra = () => d.extra.get(g.source) || d.extra.set(g.source, { off: new Set(), deleted: new Set() }).get(g.source);
  const has = (side, what) => { const x = side === "a" ? a : b.at; return x ? d[what === "delete" ? "deleted" : "off"].has(x.key) : !!d.extra.get(g.source)?.[what === "delete" ? "deleted" : "off"].has(b.id); };
  map.closePopup();
  window.AB_packs3d.compare(ptThing(a), b, {
    count: all.length, info: [g.label, `${num1(g.m)} m auseinander`, all.length > 1 && `${all.indexOf(key) + 1} von ${all.length}`].filter(Boolean).join(" · "),
    step: (n) => ptCompare(all[(all.indexOf(key) + n + all.length) % all.length]),
    state: (side) => { const what = has(side, "delete") ? "delete" : has(side, "off") ? "off" : ""; return { what, text: { delete: "wird gelöscht", off: "wird ausgeschaltet", "": "bleibt" }[what], edit: side === "a" ? ptEdit(a) : b.at ? ptEdit(b.at) : true }; },
    act(what, side) {
      const x = side === "a" ? a : b.at, sets = x ? d : extra(), k = x ? x.key : b.id, on = !has(side, what);
      sets.off.delete(k); sets.deleted.delete(k);
      if (on) sets[what === "delete" ? "deleted" : "off"].add(k);
      if (!sets.off.size && !sets.deleted.size && !x) d.extra.delete(g.source);
      window.AB_packs3d.marks(); ptDraw();
    },
  });
}
// Doppelte stehen zweimal in den Funden: Jedes Paar soll beim Durchblättern nur einmal kommen
function ptTwin(key, d) {
  const g = d.pairs[key], it = d.items.find((x) => x.id === g.key && x.p.folder === g.source);
  return !!(it && d.pairs[it.key] && d.pairs[it.key].key === ptItem(key).id && it.key < key);
}
$("#pt-pairs").addEventListener("click", () => ptCompare(Object.keys(PT.D.pairs).find((k) => !ptTwin(k, PT.D))));
$("#pt-again").addEventListener("click", () => (PT.D.around ? ptAround() : ptOpen(PT.D.source, false, ptArea())));
// ---- Reparieren: je Paket eine Änderung
$("#pt-repair").addEventListener("click", async () => {
  const D = PT.D;
  if (ptDiveCount()) return void ask("Zuerst übernehmen", "<p>Hier ist noch etwas vorgemerkt. Bitte zuerst übernehmen oder das Paket neu öffnen.</p>", [["ok", "Schließen", "primary"]]);
  const by = (re) => D.items.filter((x) => ptEdit(x) && !D.off.has(x.key) && re.test(D.bad[x.key] || "")), twice = [], gone = new Set();
  for (const x of by(/^doppelt$/)) {                            // von jedem Paar bleibt eines stehen
    const other = ptPartner(x.key).at;
    if (other && !gone.has(other.key)) { gone.add(x.key); twice.push(x); }
  }
  const sorts = [["broken", "fehlende oder defekte Modelle ausschalten", by(/^Modell/)], ["textures", "fehlende Texturen im Paket suchen und ergänzen", by(/^Textur/).filter((x) => !x.p.own)],
    ["twice", "doppelte Objekte ausschalten, eines bleibt stehen", twice], ["across", "Objekte ausschalten, die auch in einem anderen Paket stehen", by(/^in mehreren/)],
    ["order", "Paket über die Orthos einordnen", by(/^unter Orthos/)]].filter(([, , its]) => its.length);
  if (!sorts.length) return void ask("Reparieren", "<p>Für diese Funde gibt es keine automatische Reparatur. Mit „Vergleichen“ entscheidest du selbst, welches Objekt bleibt.</p>", [["ok", "Schließen", "primary"]]);
  const answer = ask("Reparieren", `<p>Was soll repariert werden? Danach entscheidest du, ob es importiert wird.</p>${sorts.map(([k, t, its]) => `<label class="check"><input type="checkbox" class="pt-fix" value="${k}"${k === "across" ? "" : " checked"}> ${its.length} × ${t}</label>`).join("")}`,
    [["", "Abbrechen"], ["go", "Reparieren", "primary"]]);
  if (await answer !== "go") return;
  const want = new Set($$(".pt-fix:checked").map((x) => x.value)), chosen = sorts.filter(([k]) => want.has(k));
  let last = "";
  for (const p of D.packs) {
    const mine = chosen.map(([k, , its]) => [k, its.filter((x) => x.p === p).map((x) => x.id)]).filter(([, ids]) => ids.length);
    if (!mine.length) continue;
    const off = mine.filter(([k]) => ["broken", "twice", "across"].includes(k)).flatMap(([, ids]) => ids), has = (k) => mine.some(([x]) => x === k);
    const r = await withBusy(`${p.title} wird repariert …`, () => api("/api/packs_repair", { source: p.source, off, textures: has("textures"), order: has("order") }), true);
    if (r) { last = r.change.id; await ptOffer(r, `Die Reparatur von „${p.title}“ ist vorbereitet.`); }
  }
  if (!last) return;
  await ptOpen(D.source, true, D.area);
  PT.change = last; PT.made = ptKey(); ptDraw();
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
  if (await ptOffer(r, "Die neue Fassung ist vorbereitet. Schalter und Verschiebungen bleiben erhalten.")) await ptOpen(d.source, true, d.area);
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
  const D = PT.D, ids = (its) => its.map((x) => x.id);
  const packs = D.packs.map((p) => {
    const its = D.items.filter((x) => x.p === p), changed = its.filter((x) => !D.deleted.has(x.key) && x.on === D.off.has(x.key));
    return { source: p.source, on: ids(changed.filter((x) => !x.on)), off: ids(changed.filter((x) => x.on)), deleted: ids(its.filter((x) => D.deleted.has(x.key))),
      moved: Object.fromEntries(its.filter((x) => D.moved.has(x.key)).map((x) => [x.id, D.moved.get(x.key)])),
      split: p.own ? [...D.split].map(([group, take]) => ({ group, take: take && take.map((k) => ptItem(k).id) })) : [] };
  }).filter((b) => b.on.length + b.off.length + b.deleted.length + b.split.length + Object.keys(b.moved).length);
  for (const [source, x] of D.extra) packs.push({ source, on: [], off: [...x.off], deleted: [...x.deleted] });
  const d = await withBusy("Pakete werden vorbereitet …", () => api("/api/packs_apply", { packs }), true);
  if (!d) return;
  const id = d.change.id;
  if (await ptOffer(d, `Die Bearbeitung von „${D.title}“ ist vorbereitet.`)) lmLoad();
  await ptOpen(D.source, true, D.area);                         // zeigt, was jetzt wirklich in X-Plane steht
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
const ptKey = () => (ptCount() || PT.merge.length || PT.D || PT.change ? JSON.stringify([ptListWish(), PT.merge, PT.D && [PT.D.source, [...PT.D.off], [...PT.D.moved], [...PT.D.split], [...PT.D.deleted], [...PT.D.extra].map(([k, x]) => [k, [...x.off], [...x.deleted]])]]) : "");
registerArea("tools", {
  ready: () => ptCount() > 0 || PT.merge.length > 0 || !!PT.D,
  key: ptKey,
  phase: () => (PT.change && PT.made === ptKey() ? changePhase(PT.change) : ptCount() || PT.merge.length || PT.D ? "offen" : "leer"),
  dump: () => ({ list: ptListWish(), merge: PT.merge, neu: $("#pt-to-new").checked, name: $("#pt-name").value, change: PT.made === ptKey() ? PT.change : "", step: NAV.step.tools,
    dive: PT.D && { source: PT.D.source, off: [...PT.D.off], moved: [...PT.D.moved], split: [...PT.D.split], area: PT.D.area, deleted: [...PT.D.deleted], extra: [...PT.D.extra].map(([k, x]) => [k, [...x.off], [...x.deleted]]) },
    levels: PT.chosen ? PT.levels : null }),
  async load(d) {
    PT.merge = d?.merge || []; PT.change = ""; PT.made = "";
    $("#pt-to-set").checked = !d?.neu; $("#pt-to-new").checked = !!d?.neu; $("#pt-name").value = d?.name || "";
    $("#si-list").innerHTML = ""; $("#si-fix").classList.add("hidden");
    ptClose();
    resetSteps("tools");
    if (d || PT.loaded) await ptLoad();
    for (const p of PT.packs) if (d?.list.on.includes(p.key)) p.on = true; else if (d?.list.off.includes(p.key)) p.on = false;
    for (const m of d?.list.moves || []) ptMove(m.key, m.before);
    PT.chosen = !!d?.levels; if (d?.levels) PT.levels = d.levels;
    if (d?.dive && await ptOpen(d.dive.source, true, d.dive.area)) {
      const has = (k) => PT.D.byKey.has(k);                     // das Paket kann inzwischen anders aussehen
      Object.assign(PT.D, { off: new Set(d.dive.off.filter(has)), moved: new Map(d.dive.moved.filter(([k]) => has(k))), split: new Map(d.dive.split),
        deleted: new Set((d.dive.deleted || []).filter(has)), extra: new Map((d.dive.extra || []).map(([k, off, del]) => [k, { off: new Set(off), deleted: new Set(del) }])) });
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
