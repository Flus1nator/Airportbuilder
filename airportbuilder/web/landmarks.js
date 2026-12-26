/* Bereich „Landmarken“: Rahmen untersuchen, Funde auswählen, prüfen, erzeugen, ansehen und als Set übernehmen. */
"use strict";

// Unlesbares im Browserspeicher darf die Seite nicht anhalten.
// Eine vor 0.15 gespeicherte Auswahl kennt die drei neuen Kategorien nicht: Sie kommen einmal dazu, danach gilt die eigene Wahl.
function lmStoredCats() {
  let cats = null;
  try { cats = JSON.parse(localStorage.getItem("ab-lm-cats")); } catch { /* gilt wie nie gespeichert */ }
  const stored = Array.isArray(cats);
  if (!stored) cats = ["lock", "sights", "stadium", "industry", "harbour", "attraction", "church", "heliport"];
  try {
    if (!localStorage.getItem("ab-lm-cats-neu")) {
      if (stored) {
        cats = [...new Set([...cats, "attraction", "church", "heliport"])];
        localStorage.setItem("ab-lm-cats", JSON.stringify(cats));
      }
      localStorage.setItem("ab-lm-cats-neu", "1");
    }
  } catch { /* ohne Speicher gilt die Auswahl nur jetzt */ }
  return new Set(cats);
}

const LM = {
  cats: [],                                   // Kategorien mit Titel und Farbe kommen vom Server (lmCats)
  want: lmStoredCats(),
  items: [], on: new Set(), can: new Map(), build: new Set(), photos: new Map(), made: [], off: new Set(), sel: null, open: new Set(), built: [],
  layer: L.layerGroup(), pins: new Map(), picking: false, moving: null, title: "", groups: [], apart: new Set(), openGroup: null, mode: null, change: "", notes: [], scanned: false,
  taken: new Set(),                          // ohne Suche übernommen: von Claude oder aus einer Szenerie
  scen: new Map(), scenFor: null,            // fertige Szenerien je Fund; scenFor: wonach die Suchlinks suchen
};
const lmHere = () => inArea("landmarks");
const lmItem = (id) => LM.made.find((x) => x.id === id) || LM.items.find((x) => x.id === id) || LM.built.flatMap((b) => b.items).find((x) => x.id === id);
const lmCat = (it) => LM.cats.find((c) => c.id === (it.cat || "sights")) || { id: "sights", title: "Wahrzeichen", color: "#ffd45e" };
const lmNum = (v) => Number(v).toLocaleString("de-DE", { maximumFractionDigits: 1 });
// Gruppen: apart = in dieser Sitzung aufgeteilt gezeigt, weil sie für die Vorschau zu lang sind
const lmGroup = (id) => LM.groups.find((g) => g.id === id);
const lmGroupOf = (id) => LM.groups.find((g) => !LM.apart.has(g.id) && g.members.includes(id));
const lmMade = (id) => LM.made.some((x) => x.id === id);
const lmOrder = () => LM.cats.filter((c) => LM.items.some((x) => lmCat(x) === c));
const LM_STATE = { importiert: ["rt-new", "in X-Plane"], vorhanden: ["rt-old", "schon vorhanden"], einfach: ["rt-old", "einfache Form"], fehlt: ["ch-back", "fehlt"] };
const LM_MAX_KM = 650;

// ------------------------------------------------------------------ Rahmen: feste Größe, die Karte darunter bestimmt den Bereich
const lmFrame = L.DomUtil.create("div", "lm-frame hidden", map.getContainer());
lmFrame.innerHTML = "<span></span>";
function frameBox() {
  const c = map.getSize(), side = Math.round(Math.min(c.x, c.y) * 0.74), x = Math.round((c.x - side) / 2), y = Math.round((c.y - side) / 2);
  Object.assign(lmFrame.style, { left: `${x}px`, top: `${y}px`, width: `${side}px`, height: `${side}px` });
  const nw = map.containerPointToLatLng([x, y]), se = map.containerPointToLatLng([x + side, y + side]);
  const mid = (nw.lat + se.lat) / 2;
  return { bbox: [se.lat, nw.lng, nw.lat, se.lng], km: Math.max(map.distance([mid, nw.lng], [mid, se.lng]), map.distance(nw, [se.lat, nw.lng])) / 1000 };
}
function showFrame() {
  const on = (at("lm-area") || at("lm-pick") || at("tiles")) && !LM.picking;
  lmFrame.classList.toggle("hidden", !on);
  if (!on) return;
  const f = frameBox(), big = f.km > LM_MAX_KM, n = f.km < 10 ? lmNum(f.km) : Math.round(f.km), km = `${n} × ${n} km`;
  lmFrame.classList.toggle("big", big);
  lmFrame.firstChild.textContent = big ? "Bitte näher heranzoomen" : km;
  $("#lm-size").textContent = $("#rg-size").textContent = km;
  drawOrthoBar();
  const far = `Der Bereich ist zu groß, höchstens ${LM_MAX_KM} km. Bitte näher heranzoomen.`;
  $("#rg-where").textContent = big ? far : "Geprüft wird alles im Rahmen auf der Karte. Mit Zoom und Verschieben der Karte legst du ihn fest.";
  $("#lm-where").textContent = big ? far : f.km > 40 ? "Bei dieser Größe werden nur hohe oder bekannte Bauwerke gesucht. Näher heranzoomen bringt mehr Funde."
    : "Mit Zoom und Verschieben der Karte legst du den Rahmen fest.";
  $("#lm-scan").disabled = big || !LM.want.size;
}
map.on("move zoom resize", showFrame);

// ------------------------------------------------------------------ 1. Bereich untersuchen
function drawCats() {
  $("#lm-cats").innerHTML = LM.cats.map((c) => `<button type="button" class="chip${LM.want.has(c.id) ? " on" : ""}" data-cat="${c.id}" aria-pressed="${LM.want.has(c.id)}" style="--c:${c.color}">${c.title}</button>`).join("");
  $("#lm-filter-n").textContent = LM.cats.length ? `${LM.cats.filter((c) => LM.want.has(c.id)).length} von ${LM.cats.length}` : "";
}
let lmCatsAsked = null;
function lmCats() {
  lmCatsAsked ||= api("/api/landmarks", {}).then((d) => { LM.cats = d.cats; drawCats(); drawLegend(); }).catch((x) => { lmCatsAsked = null; console.warn(x.message); });
  return lmCatsAsked;
}
lmCats();
$("#lm-cats").addEventListener("click", (e) => {
  const c = e.target.dataset.cat;
  if (!c) return;
  if (!LM.want.delete(c)) LM.want.add(c);
  localStorage.setItem("ab-lm-cats", JSON.stringify([...LM.want]));
  drawCats(); showFrame();
});
function lmTake(d, title, change = "") {
  Object.assign(LM, { items: d.items, title, change: change || "", scanned: true, can: new Map(), build: new Set(), photos: new Map(), scen: new Map(), scenFor: null });
  LM.on = new Set();
  LM.open = new Set(lmOrder().slice(0, 1).map((c) => c.id));
  LM.notes = [d.note, d.more ? `${d.more} weniger auffällige Bauwerke sind nicht aufgeführt. Näher heranzoomen zeigt sie.` : ""].filter(Boolean);
}
async function lmScan(body, title, change = "") {
  await lmCats();
  const d = await withBusy("Karte und vorhandene Szenerie werden untersucht. Das kann eine Minute dauern …", () => api("/api/landmarks_scan", body));
  if (!d) return;
  lmTake(d, title, change);
  // entlang einer Route und für Kacheln ist alles vorgewählt, was noch fehlt; im Rahmen wählst du selbst
  if (body.route || change) d.items.forEach((x) => { if (["fehlt", "einfach"].includes(x.status)) LM.on.add(x.id); });
  if (!at("lm-pick")) go("lm-pick");
  lmDraw();
  if (!body.bbox && d.items.length) map.fitBounds(L.latLngBounds(d.items.map((x) => [x.lat, x.lon])).pad(0.1));
}
$("#lm-scan").addEventListener("click", () => lmScan({ bbox: frameBox().bbox, cats: [...LM.want] }, "Bereich auf der Karte"));

// ------------------------------------------------------------------ 2. Funde auswählen
function lmFacts(it) {
  if (it.cat === "lock") return `${it.chambers > 1 ? `${it.chambers} Kammern` : "1 Kammer"}, ${lmNum(it.size)} m lang`;
  if (it.cat === "heliport") return "Platte mit H und Windsack";
  if (it.cat === "church" || it.cat === "attraction") return `Grundriss rund ${lmNum(it.reach * 2)} m groß`;
  if (it.contains?.length) return `Gelände rund ${lmNum(it.reach * 2)} m groß, mit ${it.contains.length === 1 ? "einem weiteren Fund" : `${it.contains.length} weiteren Funden`} darauf`;
  if (it.reach && !it.height) return `Gelände rund ${lmNum(it.reach * 2)} m groß`;
  return `${it.group !== lmCat(it).title && it.group !== "Mallorca" ? `${esc(it.group)}, ` : ""}${it.estimated ? "ca. " : ""}${lmNum(it.height)} m hoch`;
}
function lmRow(it) {
  const st = lmMade(it.id) ? ["ch-ready", "erzeugt"] : it.status === "fehlt" ? null : LM_STATE[it.status];    // „fehlt“ ist in dieser Liste der Normalfall
  return `<li data-id="${esc(it.id)}"><input type="checkbox" class="lm-on" aria-label="${esc(it.name)}"${LM.on.has(it.id) ? " checked" : ""}${it.status === "importiert" ? ' title="Ankreuzen, um sie neu zu erzeugen und beim Import zu aktualisieren"' : ""}>
    <div class="lm-text"><button type="button" class="lm-go" title="Auf der Karte zeigen">${esc(it.name)}</button>
      <div class="muted small">${it.estimated && it.height ? `<label class="lm-h" title="Höhe nicht belegt. Hier lässt sie sich anpassen.">ca. <input type="number" min="5" max="400" step="0.5" value="${it.height}"> m, geschätzt</label>` : lmFacts(it)}</div>
      ${it.info && !["fehlt", "importiert"].includes(it.status) ? `<div class="small muted">${esc(it.info)}</div>` : ""}</div>
    ${st ? `<span class="pill ${st[0]}">${st[1]}</span>` : ""}
    ${it.custom ? '<button type="button" class="btn tiny lm-del" title="Aus der Liste entfernen" aria-label="Aus der Liste entfernen">✕</button>' : ""}</li>`;
}
function drawFinds() {
  $("#lm-notes").innerHTML = [...LM.notes.map(esc), !LM.items.length && "Hier wurde nichts gefunden. Verschiebe den Rahmen oder wähle ein Bauwerk selbst auf der Karte."].filter(Boolean).map((t) => `<p class="muted">${t}</p>`).join("");
  $("#lm-groups").innerHTML = lmOrder().map((c) => {
    const its = LM.items.filter((x) => lmCat(x) === c), on = its.filter((x) => LM.on.has(x.id)).length;
    return `<details class="lm-cat" data-cat="${c.id}"${LM.open.has(c.id) ? " open" : ""}><summary><input type="checkbox" data-group="${c.id}" aria-label="Alle: ${c.title}"${on && on === its.length ? " checked" : ""}>
      <i style="--c:${c.color}"></i><span class="grow">${c.title}</span><span class="muted small">${on} von ${its.length}</span></summary><ul class="list lm-list">${its.map(lmRow).join("")}</ul></details>`;
  }).join("");
  for (const box of $$("#lm-groups [data-group]")) {
    const its = LM.items.filter((x) => lmCat(x).id === box.dataset.group), on = its.filter((x) => LM.on.has(x.id)).length;
    box.indeterminate = on > 0 && on < its.length;
  }
  $("#lm-check").disabled = !LM.on.size;
  $("#lm-check").textContent = LM.on.size ? `Auswahl prüfen (${LM.on.size})` : "Auswahl prüfen";
}
$("#lm-groups").addEventListener("toggle", (e) => { const c = e.target.dataset.cat; if (c) LM.open[e.target.open ? "add" : "delete"](c); }, true);
$("#lm-groups").addEventListener("change", async (e) => {
  const t = e.target, id = t.closest("li")?.dataset.id;
  if (t.dataset.group) LM.items.forEach((x) => { if (lmCat(x).id === t.dataset.group) LM.on[t.checked ? "add" : "delete"](x.id); });
  else if (t.classList.contains("lm-on")) LM.on[t.checked ? "add" : "delete"](id);
  else if (t.type === "number") {
    try { Object.assign(LM.items.find((x) => x.id === id), (await api("/api/landmarks_height", { id, height: Number(t.value) })).item); } catch (x) { alert(x.message); }
  }
  lmDraw();
});
$("#lm-groups").addEventListener("click", async (e) => {
  const id = e.target.closest("li")?.dataset.id;
  if (!id) return;
  if (e.target.closest(".lm-go")) lmShow(id);
  else if (e.target.closest(".lm-del")) {
    await api("/api/landmarks_remove", { id }).catch((x) => alert(x.message));
    LM.items = LM.items.filter((x) => x.id !== id); LM.on.delete(id); lmDraw();
  }
});
function lmShow(id) { const it = lmItem(id); map.setView([it.lat, it.lon], Math.max(map.getZoom(), 16)); LM.pins.get(id)?.openTooltip(); }

// ------------------------------------------------------------------ 3. Prüfen, was sich bauen lässt
$("#lm-check").addEventListener("click", async () => {
  // in Portionen: Der Server prüft höchstens 80 je Anfrage
  const ids = [...LM.on];
  const d = await withBusy("Umrisse, Höhen und Fotos werden geprüft …", async () => {
    const items = [];
    for (let i = 0; i < ids.length; i += 80) items.push(...(await api("/api/landmarks_check", { ids: ids.slice(i, i + 80) })).items);
    return { items };
  });
  if (!d) return;
  LM.can = new Map(d.items.map((x) => [x.id, x]));
  LM.build = new Set(d.items.filter((x) => x.ok).map((x) => x.id));
  LM.photos = new Map(d.items.map((x) => [x.id, (x.photos || []).filter((p) => p.match).slice(0, 4).map((p) => p.id)]));
  LM.scen = new Map(); LM.scenFor = null;
  go("lm-check"); lmDraw();
  lmScenery(LM.can);
});
// läuft nebenher: Die Prüfung ist schon zu sehen, während der Shop noch antwortet
async function lmScenery(can) {
  const ids = [...can.keys()];
  for (let i = 0; i < ids.length && LM.can === can; i += 8) {
    const part = ids.slice(i, i + 8);
    let got = {};
    try { got = (await api("/api/landmarks_scenery", { ids: part })).items; } catch (x) { console.warn(x.message); }
    if (LM.can !== can) return;                                 // inzwischen neu geprüft oder neu gesucht
    part.forEach((id) => LM.scen.set(id, got[id] || { results: [], links: [], error: "Suche nach fertigen Szenerien nicht möglich" }));
    drawCan();
  }
}
function lmSceneryRow(id) {
  const s = LM.scen.get(id);
  if (!s) return '<div class="muted small lm-scn">fertige Szenerien werden gesucht …</div>';
  if (s.skipped) return '<div class="muted small lm-scn">ohne eigenen Namen nicht nach fertigen Szenerien gesucht</div>';
  if (s.error) return `<div class="muted small lm-scn">${esc(s.error)}</div>`;
  if (!s.results.length) return '<div class="muted small lm-scn">keine fertige Szenerie gefunden</div>';
  return `<div class="small lm-scn"><span class="pill rt-new">${s.results.length} gefunden</span> ${s.results.map((r) =>
    `<a href="#" data-url="${esc(r.url)}">${esc(r.source)}: ${esc(r.title)}${r.price ? ` (${esc(r.price)})` : ""}</a>`).join(" · ")}</div>`;
}
// eine Zeile Suchlinks für die Liste; sie gelten dem zuletzt angeklickten Fund
function lmSceneryLinks() {
  const id = LM.scen.get(LM.scenFor)?.links.length ? LM.scenFor : [...LM.scen].find(([, s]) => s.links.length && !s.skipped)?.[0] || [...LM.scen].find(([, s]) => s.links.length)?.[0];
  if (!id) return "";
  return `<p class="muted small lm-more-links">Weiter suchen nach „${esc(LM.can.get(id)?.name || lmItem(id)?.name || "")}“: ${LM.scen.get(id).links.map((l) =>
    `<a href="#" data-url="${esc(l.url)}">${esc(l.title)}</a>`).join(" · ")}</p>`;
}
function drawCan() {
  const all = [...LM.can.values()], row = (x) => {
    const n = (LM.photos.get(x.id) || []).length, it = lmItem(x.id);
    return `<li data-id="${esc(x.id)}"><input type="checkbox" class="lm-make" aria-label="${esc(x.name || x.id)}"${LM.build.has(x.id) ? " checked" : ""}${x.ok ? "" : " disabled"}>
      <div class="lm-text"><b>${esc(x.name || it?.name || "")}</b><div class="muted small">${esc(x.ok ? x.notes.join(". ") : x.error)}</div>
      ${x.ok ? `<button type="button" class="lm-pics">${n ? `${n} Foto${n > 1 ? "s" : ""} ausgewählt, ansehen` : x.photos.length ? `${x.photos.length} Fotos aus der Nähe ansehen` : "Fotos suchen"}</button>` : ""}
      ${lmSceneryRow(x.id)}</div></li>`;
  };
  const part = (title, text, its) => (its.length ? `<div class="card"><div class="card-title">${title}<span class="muted small">${its.length}</span></div><p class="muted small">${text}</p><ul class="list lm-list">${its.map(row).join("")}</ul></div>` : "");
  const fail = all.find((x) => x.photo_error);
  $("#lm-can").innerHTML = all.length ? (fail ? `<p class="small muted">${esc(fail.photo_error)}</p>` : "")
    + part("Mit Fotos", "Die Fotos geben die Wandfarben vor. Ganze Fassaden legst du danach mit „Aus Fotos bauen“ auf.", all.filter((x) => x.ok && x.match))
    + part("Ohne passende Fotos", "Aufgebaut aus Umrissen und Höhen der Karte.", all.filter((x) => x.ok && !x.match))
    + part("Lässt sich nicht bauen", "Du kannst das Bauwerk trotzdem im Baukasten selbst bauen.", all.filter((x) => !x.ok))
    + lmSceneryLinks()
    : '<p class="muted small">Die Prüfung sucht Umrisse, Höhen und freie Fotos zu jedem ausgewählten Fund.</p>';
  $("#lm-build").disabled = !LM.build.size;
  $("#lm-build").textContent = LM.build.size ? `Ausgewählte erzeugen lokal (${LM.build.size})` : "Ausgewählte erzeugen lokal";
  $("#lm-claude").disabled = !LM.build.size;                       // der Klick steht in claude_map.js
  $("#lm-claude").textContent = LM.build.size ? `Ausgewählte erzeugen Claude (${LM.build.size})` : "Ausgewählte erzeugen Claude";
}
$("#lm-can").addEventListener("change", (e) => {
  if (!e.target.classList.contains("lm-make")) return;
  LM.build[e.target.checked ? "add" : "delete"](e.target.closest("li").dataset.id); drawCan();
});
$("#lm-can").addEventListener("click", async (e) => {
  const link = e.target.closest("a[data-url]");
  if (link) { e.preventDefault(); api("/api/open_url", { url: link.dataset.url }).catch((x) => alert(x.message)); return; }
  const li = e.target.closest("li[data-id]");
  if (li && LM.scenFor !== li.dataset.id && !e.target.closest("input, button")) { LM.scenFor = li.dataset.id; drawCan(); return; }
  if (!e.target.classList.contains("lm-pics")) return;
  const id = e.target.closest("li").dataset.id, x = LM.can.get(id), it = lmItem(id);
  const got = await window.AB_pics.pick({ title: x.name, back: "Zurück zu den Landmarken", query: x.name, lat: it.lat, lon: it.lon, photos: x.photos, on: LM.photos.get(id), max: 4 });
  if (got) { LM.photos.set(id, got.ids); x.photos = got.photos; x.match = got.ids.length; lmDraw(); }
});
$("#lm-build").addEventListener("click", async () => {
  const d = await withBusy("Landmarken werden erzeugt …", () => api("/api/landmarks_make", { ids: [...LM.build], photos: Object.fromEntries(LM.photos) }));
  if (!d) return;
  lmGot(d); LM.off.clear();
  LM.sel = [...LM.build].find(lmMade) || LM.made[0]?.id;
  LM.on.clear(); LM.can.clear(); LM.build.clear();
  logLine(`${d.count} Landmarken erzeugt und gemerkt`);
  await loadLibrary();
  go("lm-view"); lmDraw();
  if (d.skipped.length) await ask("Nicht erzeugt", d.skipped.map((x) => `<p>${esc(x)}</p>`).join(""), [["ok", "Schließen", "primary"]]);
});

// ------------------------------------------------------------------ 4. Ansehen und verbessern
function drawMade() {
  const groups = LM.groups.filter((g) => !LM.apart.has(g.id) && g.members.some(lmMade));
  if (!lmMade(LM.sel) && !groups.some((g) => g.id === LM.sel)) LM.sel = groups.find((g) => LM.made[0] && g.members.includes(LM.made[0].id))?.id || LM.made[0]?.id || null;
  const row = (it, sub = "") => `<li data-id="${esc(it.id)}" class="${sub}${it.id === LM.sel ? "active" : ""}"><button type="button" class="lm-text lm-sel" aria-pressed="${it.id === LM.sel}">${esc(it.name)}
      <div class="muted small">${it.foreign ? esc(it.source || "Übernommen") : it.item ? "Eigenes Modell" : "Vorlage"}${it.height ? `, ${lmNum(it.height)} m hoch` : ""}${it.made_note ? `. ${esc(it.made_note)}` : ""}</div></button>
      ${it.draft ? '<span class="pill noted">gemerkt</span>' : ""}<button type="button" class="btn tiny lm-drop" title="Verwerfen" aria-label="${esc(it.name)} verwerfen">✕</button></li>`;
  const groupRow = (g) => {
    const its = LM.made.filter((x) => g.members.includes(x.id)), open = LM.openGroup === g.id;
    return `<li data-id="${esc(g.id)}" class="${g.id === LM.sel ? "active" : ""}"><button type="button" class="btn tiny lm-unfold" aria-expanded="${open}" aria-label="${esc(g.name)}: Landmarken zeigen">${open ? "▾" : "▸"}</button>
      <button type="button" class="lm-text lm-sel" aria-pressed="${g.id === LM.sel}">${esc(g.name)}<div class="muted small">Gruppe, ${g.members.length} Landmarken</div></button>
      ${its.some((x) => x.draft) ? '<span class="pill noted">gemerkt</span>' : ""}<button type="button" class="btn tiny lm-drop" title="Verwerfen" aria-label="${esc(g.name)} verwerfen">✕</button></li>${open ? its.map((x) => row(x, "lm-sub ")).join("") : ""}`;
  };
  $("#lm-made").innerHTML = groups.map(groupRow).join("") + LM.made.filter((x) => !groups.some((g) => g.members.includes(x.id))).map((x) => row(x)).join("")
    || '<li class="muted">Noch nichts erzeugt.</li>';
  for (const id of ["lm-3d", "lm-change", "lm-photos"]) $("#" + id).disabled = !LM.sel;
  if (lmGroup(LM.sel) || lmItem(LM.sel)?.foreign) $("#lm-photos").disabled = true;
  $("#lm-change").textContent = lmGroup(LM.sel) ? "Gruppe ändern" : lmItem(LM.sel)?.foreign ? "Durch eigenes Modell ersetzen" : "Landmarke ändern";
  drawForeign();
  $("#lm-clear").disabled = !LM.made.length;
}
$("#lm-clear").addEventListener("click", async () => {
  const n = LM.made.length, drafts = LM.made.filter((x) => x.draft).length;
  const lines = [n === 1 ? "1 erzeugte Landmarke wird aus dieser Liste entfernt." : `${n} erzeugte Landmarken werden aus dieser Liste entfernt.`,
    !drafts ? "" : drafts === 1 ? "1 davon hast du geändert, diese Änderung geht verloren." : `${drafts} davon hast du geändert, diese Änderungen gehen verloren.`,
    "In Bibliothek und X-Plane ändert sich nichts."].filter(Boolean);
  if (await ask("Liste leeren?", lines.map((t) => `<p>${t}</p>`).join(""), [["", "Abbrechen"], ["go", "Liste leeren", "primary"]]) !== "go") return;
  try {
    lmGot(await api("/api/landmarks_drop", { ids: LM.made.map((x) => x.id) }));
    LM.off.clear(); LM.taken.clear(); await loadLibrary();
    logLine(n === 1 ? "1 Landmarke aus der Liste entfernt." : `${n} Landmarken aus der Liste entfernt.`);
  } catch (x) { alert(x.message); }
  lmDraw();
});
$("#lm-made").addEventListener("click", async (e) => {
  const id = e.target.closest("li")?.dataset.id;
  if (!id) return;
  const g = lmGroup(id);
  if (e.target.closest(".lm-unfold")) LM.openGroup = LM.openGroup === id ? null : id;
  else if (e.target.closest(".lm-drop")) {
    const its = g ? LM.made.filter((x) => g.members.includes(x.id)) : [lmItem(id)];
    if (!confirm(`„${(g || its[0]).name}“${g ? ` mit ${its.length} Landmarken` : ""} verwerfen?${its.some((x) => x.draft) ? " Deine Änderungen daran gehen verloren." : ""}`)) return;
    try { lmGot(await api("/api/landmarks_drop", { ids: its.map((x) => x.id) })); await loadLibrary(); } catch (x) { alert(x.message); }
  } else if (g) { LM.sel = id; lmFit(g); } else { LM.sel = id; lmShow(id); }
  lmDraw();
});
const lmBack = (from) => (from === "3d" ? "Zurück zur 3D-Vorschau" : "Zurück zu den Landmarken");
async function lmSaved(id, item, from) {
  try { lmGot(await api("/api/landmarks_use", { id, item: item.id })); } catch (x) { alert(x.message); }
  LM.sel = id; lmDraw();
  logLine(`„${item.name}“ gemerkt. In Bibliothek und X-Plane kommt es mit dem Landmarkenset.`);
  if (from === "3d") window.AB_landmark3d(id);
}
async function lmEdit(id, from) {
  if (lmGroup(id)) return lmEditGroup(id, from);
  const d = await withBusy("Vorlage wird geöffnet …", () => api("/api/landmarks_recipe", { id }));
  if (!d) return;
  if (d.notes.length) logLine(d.notes.join(". "));
  window.AB_photo.adopt(d, { back: lmBack(from), draft: true, shadow: d.shadow, onBack: () => { if (from === "3d") window.AB_landmark3d(id); }, onSave: (item) => lmSaved(id, item, from) });
}
async function lmFromPhotos(id, from) {
  const d = await withBusy("Vorlage wird geöffnet …", () => api("/api/landmarks_recipe", { id }));
  if (!d) return;
  const it = lmItem(id);
  window.AB_auto.start({ landmark: id, data: d, lat: it.lat, lon: it.lon, back: lmBack(from), onBack: () => { if (from === "3d") window.AB_landmark3d(id); }, onSave: (item) => lmSaved(id, item, from) });
}
$("#lm-3d").addEventListener("click", () => lmView(LM.sel));
$("#lm-change").addEventListener("click", () => lmEdit(LM.sel));
$("#lm-photos").addEventListener("click", () => lmFromPhotos(LM.sel));

// ------------------------------------------------------------------ 5. Speichern und importieren
const lmKeep = () => LM.made.filter((x) => !LM.off.has(x.id));
function drawSet() {
  $("#lm-set").innerHTML = LM.made.length ? `<ul class="list lm-list">${LM.made.map((it) => `<li data-id="${esc(it.id)}"><label class="check grow"><input type="checkbox" class="lm-keep"${LM.off.has(it.id) ? "" : " checked"}> ${esc(it.name)}</label>
    ${it.draft ? '<span class="pill noted">gemerkt</span>' : ""}</li>`).join("")}</ul>` : '<p class="muted small">Noch nichts erzeugt. Untersuche zuerst einen Bereich und wähle Funde aus.</p>';
  drawMode();
  $("#lm-commit").disabled = !lmKeep().length || (lmMode() === "group" && lmKeep().length < 2) || !($("#lm-to-lib").checked || $("#lm-to-xp").checked);
}
$("#lm-set").addEventListener("change", (e) => { LM.off[e.target.checked ? "delete" : "add"](e.target.closest("li").dataset.id); lmDraw(); });
for (const id of ["lm-to-lib", "lm-to-xp"]) $("#" + id).addEventListener("change", drawSet);
$("#lm-commit").addEventListener("click", async () => {
  const ids = lmKeep().map((x) => x.id), lib = $("#lm-to-lib").checked, xp = $("#lm-to-xp").checked;
  const d = await withBusy("Landmarkenset wird geschrieben …", () => api("/api/landmarks_commit", { ids, lib, xp, change: LM.change, ...lmGroupWish() }));
  if (!d) return;
  LM.mode = null; lmGot(d);
  await loadLibrary(); refreshChanges(); lmDraw();
  if (lib) logLine(`${d.count} Landmarken in der Bibliothek, Kategorie Landmarken`);
  if (d.change && !await lmImport(d.change, ids)) return;
  if (d.change) LM.done = { id: d.change, key: lmKey() };          // „Import abgeschlossen“, solange sich nichts ändert
  $("#lm-note").textContent = [lib && "In der Bibliothek gespeichert.", xp && "In X-Plane importiert, zu sehen nach dem nächsten Start von X-Plane."].filter(Boolean).join(" ");
  stepInfo("lm-import", `${d.count} Landmarken übernommen`, true);
});
async function lmImport(change, ids) {
  if (!await followTask(() => api("/api/landmarks_import", { change, ids }), "Landmarken werden importiert …")) return false;
  LM.items.forEach((x) => { if (ids.includes(x.id)) Object.assign(x, { status: "importiert", info: "Schon in X-Plane importiert." }); });
  logLine(`${ids.length} Landmarken importiert. X-Plane zeigt sie nach dem nächsten Start.`);
  await lmLoad();
  return true;
}

// Antwort des Servers übernehmen
function lmGot(d) {
  if (d.made) LM.made = d.made;
  if (d.built) LM.built = d.built;
  if (d.groups) LM.groups = d.groups;
}

// ------------------------------------------------------------------ Zeichnen
function lmDraw() {
  drawFinds(); drawCan(); drawMade(); drawSet(); drawPins(); drawOrthoBar();
  stepInfo("lm-area", LM.scanned ? `${LM.title}: ${LM.items.length} Funde` : "Rahmen auf der Karte festlegen", LM.scanned);
  stepInfo("lm-pick", LM.scanned ? `${LM.on.size} von ${LM.items.length} ausgewählt` : "Erst nach der Untersuchung", LM.can.size > 0 || LM.made.length > 0);
  stepInfo("lm-check", LM.can.size ? `${LM.build.size} von ${LM.can.size} werden gebaut` : "Umrisse, Höhen und Fotos", LM.made.length > 0);
  stepInfo("lm-view", LM.made.length ? `${LM.made.length} erzeugt` : "Noch nichts erzeugt");
  stepInfo("lm-import", LM.made.length ? `${lmKeep().length} Landmarken bereit` : "Das ganze Landmarkenset auf einmal", false);
}
function drawPins() {
  LM.layer.clearLayers(); LM.pins.clear();
  const all = new Map([...LM.built.flatMap((b) => b.items), ...LM.items, ...LM.made].map((x) => [x.id, x]));
  for (const g of LM.groups) {                   // eine Gruppe, ein Marker
    const its = g.members.map((i) => all.get(i)).filter(Boolean);
    if (its.length < 2 || LM.apart.has(g.id)) continue;
    const at = [its.reduce((s, x) => s + x.lat, 0) / its.length, its.reduce((s, x) => s + x.lon, 0) / its.length], on = LM.sel === g.id;
    const pin = L.circleMarker(at, { radius: on ? 12 : 10, weight: 4, color: on ? "#ffffff" : "#4fd08a", fillColor: lmCat(its[0]).color, fillOpacity: .9 });
    pin.bindTooltip(`${esc(g.name)}, ${its.length} Landmarken`);
    pin.on("click", (e) => { L.DomEvent.stop(e); if (LM.picking || LM.moving) return; LM.sel = g.id; lmDraw(); lmView(g.id); });
    pin.addTo(LM.layer); LM.pins.set(g.id, pin);
    its.forEach((x) => all.delete(x.id));
  }
  for (const it of all.values()) {
    const made = lmMade(it.id) || LM.built.some((b) => b.items.some((x) => x.id === it.id)), on = LM.on.has(it.id) || LM.build.has(it.id) || (made && LM.sel === it.id);
    const pin = L.circleMarker([it.lat, it.lon], { radius: on ? 9 : 7, weight: on || made ? 3 : 1.5, color: on ? "#ffffff" : made ? "#4fd08a" : "#10151d", fillColor: lmCat(it).color, fillOpacity: .9 });
    pin.bindTooltip(`${esc(it.name)}${it.height ? `, ${lmNum(it.height)} m` : ""}`);
    pin.on("click", (e) => {
      L.DomEvent.stop(e);
      if (LM.picking || LM.moving) return;
      if (made) { LM.sel = it.id; lmDraw(); window.AB_landmark3d(it.id); return; }
      LM.on[LM.on.has(it.id) ? "delete" : "add"](it.id); LM.open.add(lmCat(it).id);
      if (!at("lm-pick")) go("lm-pick");
      lmDraw();
    });
    pin.addTo(LM.layer); LM.pins.set(it.id, pin);
  }
}
async function lmLoad() {
  await lmCats();
  try { lmGot(await api("/api/landmarks", {})); } catch (_) { LM.built = []; }
  lmDraw();
}
let lmWas = false;
window.addEventListener("ab-nav", () => {
  const on = lmHere();
  if (on && !lmWas) { LM.layer.addTo(map); lmLoad(); }
  if (!on) { LM.layer.remove(); lmPick(false); lmMove(null); }
  lmWas = on;
  showFrame();
});
window.addEventListener("ab-changes", () => { if (lmHere()) lmLoad(); });

// ------------------------------------------------------------------ Bauwerk selbst auf der Karte wählen
function lmPick(on) {
  if (LM.picking === on) return;
  LM.picking = on;
  $("#lm-add").textContent = on ? "Abbrechen" : "Bauwerk auf der Karte wählen";
  hint(on ? "Auf der Karte das Bauwerk anklicken" : "");
  showFrame();
}
$("#lm-add").textContent = "Bauwerk auf der Karte wählen";
$("#lm-add").addEventListener("click", () => lmPick(!LM.picking));
map.on("click", async (e) => {
  if (!LM.picking) return;
  lmPick(false);
  const d = await withBusy("OpenStreetMap wird gefragt …", () => api("/api/landmarks_osm", { lat: e.latlng.lat, lon: e.latlng.lng }));
  if (!d) return;
  $("#lm-found-list").innerHTML = d.buildings.length ? d.buildings.map((b) => `<li data-osm="${esc(b.osm)}"><div class="lm-text">${esc(b.name || "Ohne Namen")}
      <div class="muted small">${b.known ? `${lmNum(b.height)} m` : "Höhe unbekannt, 8 m angenommen"} · ${b.detailed ? `${b.parts} 3D-Teile` : "nur Grundriss"}</div></div>
      <button type="button" class="btn tiny">Hinzufügen</button></li>`).join("") : '<li class="muted">Hier kennt OpenStreetMap kein Gebäude.</li>';
  $("#lm-found").classList.remove("hidden");
  $("#lm-found").scrollIntoView({ block: "nearest" });
});
$("#lm-found-close").addEventListener("click", () => $("#lm-found").classList.add("hidden"));
$("#lm-found-list").addEventListener("click", async (e) => {
  const li = e.target.closest("li[data-osm]");
  if (!li || !e.target.closest("button")) return;
  const name = prompt("Name der Landmarke:", li.querySelector(".lm-text").firstChild.textContent.trim());
  if (name === null) return;
  try {
    const d = await api("/api/landmarks_add", { osm: li.dataset.osm, name });
    LM.items = d.items; LM.on.add(d.added); LM.scanned = true; LM.open.add("sights");
    $("#lm-found").classList.add("hidden");
    go("lm-pick"); lmDraw();
  } catch (x) { alert(x.message); }
});
// ------------------------------------------------------------------ Zwischenstand des Reiters „Landmarken“
// Alles, was der Nutzer festgelegt hat. Ohne Untersuchung und ohne Übernommenes gibt es nichts zu speichern, die erzeugten liegen beim Programm.
const lmWork = () => LM.scanned || LM.taken.size > 0;
const lmKey = () => (lmWork() ? JSON.stringify([LM.title, LM.items.map((x) => [x.id, x.height]), [...LM.on].sort(), [...LM.build].sort(),
  LM.made.map((x) => [x.id, x.item]), [...LM.off].sort(), [...LM.photos], LM.groups, LM.mode]) : "");
registerArea("landmarks", {
  ready: () => LM.on.size > 0 || LM.build.size > 0 || (lmWork() && LM.made.length > 0),
  key: lmKey,
  phase() {
    if (!lmWork()) return "leer";
    if (LM.done && LM.done.key === lmKey()) return changePhase(LM.done.id);
    return LM.made.some((m) => LM.taken.has(m.id) || LM.items.some((x) => x.id === m.id)) ? "erzeugt" : "offen";
  },
  dump: () => ({ title: LM.title, items: LM.items, on: [...LM.on], can: [...LM.can.values()], build: [...LM.build], photos: [...LM.photos],
    off: [...LM.off], open: [...LM.open], notes: LM.notes, scanned: LM.scanned, taken: [...LM.taken], change: LM.change, sel: LM.sel,
    done: LM.done?.key === lmKey() ? LM.done.id : "", mode: LM.mode, step: NAV.step.landmarks }),
  async load(d) {
    lmPick(false);
    $("#lm-found").classList.add("hidden"); $("#lm-note").textContent = "";
    if (d) await lmLoad();                     // zuerst die erzeugten vom Programm, sonst zählten sie danach als Änderung
    Object.assign(LM, { title: d?.title || "", items: d?.items || [], on: new Set(d?.on), can: new Map((d?.can || []).map((x) => [x.id, x])),
      build: new Set(d?.build), photos: new Map(d?.photos), off: new Set(d?.off), open: new Set(d?.open), notes: d?.notes || [],
      scanned: !!d?.scanned, taken: new Set((d?.taken || []).filter((id) => d.done || LM.made.some((m) => m.id === id))), change: d?.change || "", sel: d?.sel || null, done: null,
      mode: d?.mode || null, apart: new Set(), openGroup: null });      // Gruppen liegen wie die erzeugten Landmarken beim Programm
    lmMove(null); liOpen(false);
    if (d?.done) LM.done = { id: d.done, key: lmKey() };
    resetSteps("landmarks"); NAV.step.landmarks = d?.step || "lm-area";
    lmDraw(); navDraw();
    if (d?.items?.length) map.fitBounds(L.latLngBounds(d.items.map((x) => [x.lat, x.lon])).pad(0.1));
  },
});

// lmgroups.js zeichnet mit und ist erst danach geladen
window.addEventListener("DOMContentLoaded", () => { drawCats(); lmDraw(); });
refreshChanges();
