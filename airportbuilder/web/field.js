/* Linien und Schilder: Bearbeitungen im Projekt, Anzeige auf der Karte, Übernahme aus einer anderen Szenerie.
   Nummern wie in der 3D-Vorschau: ab 0 eine Zeile der apt.dat, darunter ein selbst gesetztes Element (-1 ist das erste). */

const ownIndex = (id) => (id < 0 ? -1 - id : null);
const TAKEN = 1000000;                            // ab hier beginnen übernommene Zeilen, siehe layout.py

function pointEdit(id) {
  const le = edits();
  let ed = le.points.find((x) => x.line === id);
  if (!ed) { ed = { line: id }; le.points.push(ed); }
  return ed;
}
function fieldChanged() { setDirty(); drawLayout(); renderLighting(); }

window.AB_field = {
  change(item, values) {
    const le = edits(), own = item.kind === "runway" ? null : ownIndex(item.id);
    if (item.kind === "runway") {
      const rw = le.runways[String(item.runway)] = le.runways[String(item.runway)] || {};
      Object.assign(rw, values);
    } else if (own !== null) Object.assign(le.added[own], values);
    else if (item.kind === "line") le.lines[item.id] = { ...(le.lines[item.id] || {}), ...values };
    else Object.assign(pointEdit(item.id), values);
    fieldChanged();
  },
  shift(item, dlat, dlon) {
    const own = ownIndex(item.id), le = edits();
    if (own !== null) le.added[own].nodes = le.added[own].nodes.map(([a, b]) => [a + dlat, b + dlon]);
    else {
      const ed = le.lines[item.id] = le.lines[item.id] || {}, [a, b] = ed.move || [0, 0];
      ed.move = [a + dlat, b + dlon];
    }
    fieldChanged();
  },
  remove(item) {
    const own = ownIndex(item.id), le = edits();
    if (own !== null) le.added.splice(own, 1);
    else if (item.kind === "line") le.lines[item.id] = { ...(le.lines[item.id] || {}), deleted: true };
    else pointEdit(item.id).deleted = true;
    fieldChanged();
  },
};

/* Layout für die Karte: Linien und Schilder so, wie sie nach den Bearbeitungen liegen */
function fieldFeatures() {
  const le = edits(), out = [];
  for (const f of S.layout.features.features) {
    const p = f.properties;
    if (p.kind === "line") {
      const ed = le.lines[p.line];
      if (!ed) { out.push(f); continue; }
      if (ed.deleted) continue;
      const [dlat, dlon] = ed.move || [0, 0];
      out.push({ ...f, geometry: { ...f.geometry, coordinates: f.geometry.coordinates.map(([x, y]) => [x + dlon, y + dlat]) },
        properties: { ...p, types: ed.type === undefined ? p.types : [ed.type], lit: ed.light === undefined ? p.lit : !!ed.light } });
    } else if (p.kind === "sign") {
      const ed = le.points.find((x) => x.line === p.line);
      if (ed?.deleted) continue;
      const [lon, lat] = f.geometry.coordinates;
      out.push(ed ? { ...f, geometry: { ...f.geometry, coordinates: [ed.lon ?? lon, ed.lat ?? lat] }, properties: { ...p, text: ed.text ?? p.text } } : f);
    } else out.push(f);
  }
  for (const a of le.added) {
    if (a.code === 20) out.push({ type: "Feature", geometry: { type: "Point", coordinates: [a.lon, a.lat] }, properties: { kind: "sign", text: a.text || "" } });
    if (a.code === 120) out.push({ type: "Feature", geometry: { type: "LineString", coordinates: a.nodes.map(([y, x]) => [x, y]) }, properties: { kind: "line", types: [a.type], lit: !!a.light } });
  }
  return out;
}

// Vorlagen für Schilder. Die Auswahl füllt ein Textfeld, dort lässt sich der Text anpassen.
window.AB_signs = {
  options: () => `<option value="">Vorlage wählen …</option>` + Object.entries(S.layout?.options?.sign_types || {}).map(([k, t]) => `<option value="${esc(k)}">${esc(t)}</option>`).join(""),
  fill(sel, input) { sel.innerHTML = this.options(); sel.onchange = () => { if (sel.value) input.value = sel.value; }; },
};

// ------------------------------------------------------------------ Liste der eigenen und geänderten Elemente
const signText = (t) => String(t || "").replace(/\{r([123])\}/g, (_, n) => " " + "I".repeat(n)).replace(/\{@@\}/g, " / ").replace(/\{@[A-Z],?/g, "").replace(/[{}]/g, " ").replace(/\s+/g, " ").trim();

function fieldRows() {
  const le = edits(), o = S.layout.options, rows = [];
  const feats = new Map(S.layout.features.features.filter((f) => ["line", "sign", "pavement"].includes(f.properties.kind)).map((f) => [f.properties.line, f]));
  const middle = (f) => (f.geometry.type === "Point" ? f.geometry.coordinates : f.geometry.type === "Polygon" ? f.geometry.coordinates[0][0] : f.geometry.coordinates[Math.floor(f.geometry.coordinates.length / 2)]);
  for (const p of le.points) {
    const f = feats.get(p.line);
    if (f?.properties.kind !== "sign") continue;
    const [lon, lat] = middle(f);
    rows.push({ id: p.line, kind: "sign", at: [p.lat ?? lat, p.lon ?? lon], text: p.text ?? f.properties.text, heading: p.heading ?? f.properties.heading, state: p.deleted ? "entfernt" : "geändert", deleted: p.deleted });
  }
  for (const [id, ed] of Object.entries(le.lines)) {
    const f = feats.get(Number(id));
    if (!f) continue;
    const [lon, lat] = middle(f), kind = ed.type ?? f.properties.types?.[0];
    rows.push({ id: Number(id), kind: "line", at: [lat, lon], label: `${f.properties.kind === "pavement" ? "Rand" : "Linie"} ${f.properties.name || o.line_types[kind] || ""}`, state: ed.deleted ? "entfernt" : "geändert", deleted: ed.deleted });
  }
  le.added.forEach((a, i) => {
    if (a.code === 20) rows.push({ id: -1 - i, kind: "sign", at: [a.lat, a.lon], text: a.text, heading: a.heading, state: "neu" });
    if (a.code === 120) rows.push({ id: -1 - i, kind: "line", at: a.nodes[0], label: `Linie ${o.line_types[a.type] || ""}`, state: "neu" });
  });
  return rows;
}
function renderFieldList() {
  const rows = fieldRows(), ul = $("#field-list"), kind = $("#fl-sign-type");
  if (!kind.options.length) { kind.innerHTML = AB_signs.options(); kind.options[0].textContent = "Art: Standort A"; }
  ul.rows = rows;
  ul.innerHTML = rows.map((r, i) => `<li data-i="${i}" class="${r.deleted ? "excluded" : ""}"><span class="grow">${esc(r.kind === "sign" ? "Schild " + signText(r.text) : r.label)} <span class="pill">${r.state}</span></span>
    <button class="btn tiny" data-act="zoom" title="Auf der Karte zeigen">Zeigen</button>${r.kind === "sign" && !r.deleted ? `<button class="btn tiny" data-act="text" title="Text und Ausrichtung ändern">Text …</button>` : ""}
    <button class="btn tiny${r.state === "neu" ? " danger" : ""}" data-act="undo" title="${r.state === "neu" ? "Nimmt das Element wieder weg" : "Stellt den ursprünglichen Zustand wieder her"}">${r.state === "neu" ? "Entfernen" : "Zurücknehmen"}</button></li>`).join("");
}
$("#field-list").addEventListener("click", async (e) => {
  const li = e.target.closest("li"), act = e.target.dataset.act;
  if (!li || !act) return;
  const r = $("#field-list").rows[Number(li.dataset.i)], le = edits();
  if (act === "zoom") return map.setView(r.at, Math.max(map.getZoom(), 18));
  if (act === "text") {
    const answer = ask("Schild ändern", `<label>Vorlage <select id="fl-preset"></select></label><label>Text <input id="fl-text" type="text" value="${esc(r.text)}"></label>
      <label>Ausrichtung (Grad) <input id="fl-heading" type="number" step="any" value="${Number(r.heading) || 0}"></label>
      <p class="muted small">{@Y} Richtung, {@L} Standort, {@R} Gebot, {@@} Rückseite. Beispiel: {@L}A{@R}06-24</p>`, [["", "Abbrechen"], ["ok", "Ändern", "primary"]]);
    AB_signs.fill($("#fl-preset"), $("#fl-text"));
    const v = await answer;
    if (v) AB_field.change(r, { text: $("#fl-text").value, heading: Number($("#fl-heading").value) || 0 });
    return;
  }
  if (r.id < 0) le.added.splice(ownIndex(r.id), 1);
  else if (r.kind === "line") delete le.lines[r.id];
  else le.points = le.points.filter((p) => p.line !== r.id);
  fieldChanged();
});

$("#fl-line").addEventListener("click", () => {
  if (!S.project) return alert("Bitte zuerst einen Airport öffnen.");
  stopEditing();
  S.drawFor = (pts) => {
    if (pts.length < 2) return;
    edits().added.push({ code: 120, nodes: pts.map((p) => [p.lat, p.lng]), type: 1, light: 0, name: "Linie" });
    fieldChanged();
  };
  map.pm.enableDraw("Line", { snappable: true, finishOn: "dblclick", templineStyle: { color: "#f2c744" }, hintlineStyle: { color: "#f2c744", dashArray: "5 5" } });
  hint("Verlauf der Linie anklicken, mit Doppelklick abschließen. Esc bricht ab.");
});

// ------------------------------------------------------------------ Aus einer anderen Szenerie übernehmen
function drawTakeCard() {
  const packs = (S.baseSources || []).filter((s) => s.kind === "custom"), t = edits().taken;
  $("#fl-pack").innerHTML = packs.map((s) => `<option value="${esc(s.pack)}">${esc(s.pack)}</option>`).join("") || "<option value=''>Keine andere Szenerie für diesen Flughafen installiert</option>";
  if (t.pack && packs.some((s) => s.pack === t.pack)) $("#fl-pack").value = t.pack;
  $("#fl-pack").disabled = $("#fl-take").disabled = !packs.length;
  $("#fl-own").classList.toggle("hidden", !t.pack);
  const names = { lines: "Linien", signs: "Schilder", lights: "Lichter" };
  $("#fl-note").textContent = t.pack ? `Übernommen aus „${t.pack}“: ${t.kinds.map((k) => names[k]).join(", ") || "Befeuerung der Runways"}.` : "";
}
async function takeField(kinds) {
  const d = await withBusy("Layout wird gelesen …", () => api("/api/field_take", { icao: S.project.icao, pack: $("#fl-pack").value, kinds }));
  if (!d) return;
  const le = edits();
  le.taken = d.taken;
  le.points = le.points.filter((p) => p.line < TAKEN);
  for (const id of Object.keys(le.lines)) if (Number(id) >= TAKEN) delete le.lines[id];
  for (const [k, v] of Object.entries(d.runways)) le.runways[k] = { ...(le.runways[k] || {}), ...v };
  S.layout = d.layout;
  fieldChanged(); drawTakeCard();
}
$("#fl-take").addEventListener("click", () => {
  if (!S.project) return;
  const kinds = ["lines", "signs", "lights"].filter((k) => $("#fl-" + k).checked);
  if (!kinds.length) return alert("Bitte Linien, Schilder oder Lichter ankreuzen.");
  takeField(kinds);
});
$("#fl-own").addEventListener("click", () => takeField([]));
