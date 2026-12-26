/* Änderungen am Simulator: importieren, rückgängig machen, ins Backup verschieben, löschen. Dazu der Szenerie-Check. */
"use strict";

const CH = { list: [], backup: "", picked: new Map(), marked: new Set(), open: new Set() };
const size = (b) => (b >= 1e9 ? `${(b / 1e9).toLocaleString("de", { maximumFractionDigits: 1 })} GB` : b >= 1e6 ? `${Math.round(b / 1e6)} MB` : `${Math.max(1, Math.round(b / 1e3))} KB`);
const CH_STATE = { unfertig: ["rt-bad", "unfertig"], erzeugt: ["ch-ready", "erzeugt"], importiert: ["rt-new", "in X-Plane"], backup: ["ch-back", "im Backup"], geloescht: ["rt-old", "gelöscht"] };

// Rückfrage im eigenen Fenster: buttons = [[Wert, Text, Klasse], …]
function ask(title, html, buttons) {
  const d = $("#ask");
  $("#ask-title").textContent = title;
  $("#ask-text").innerHTML = html;
  $("#ask-buttons").innerHTML = buttons.map(([v, t, c]) => `<button type="button" class="btn ${c || ""}" value="${esc(v)}">${esc(t)}</button>`).join("");
  return new Promise((ok) => {
    const done = (v) => { d.onclose = null; if (d.open) d.close(); ok(v); };
    $("#ask-buttons").onclick = (e) => { const b = e.target.closest("button"); if (b) done(b.value); };
    d.onclose = () => done("");
    d.showModal();
  });
}

// Aufgabe starten und bis zum Ende verfolgen. Liefert true, wenn alles geklappt hat.
async function followTask(start, text) {
  let t;
  busy(true, text); S.logNext = 0;
  try {
    t = await start();
    while (!t.finished) {
      await new Promise((ok) => { setTimeout(ok, 350); });
      t = await api("/api/changes/status", {});
      const pct = t.total ? Math.min(99, Math.floor(t.done / t.total * 100)) : 0;
      $("#busy-text").textContent = pct ? `${text} ${pct} %` : text;
      await pollLog();
    }
  } catch (e) { t = { error: e.message, notes: [] }; }
  busy(false);
  await refreshChanges();
  if (t.error) { await ask("Das hat nicht geklappt", `<p>${esc(t.error)}</p>`, [["ok", "Schließen", "primary"]]); return false; }
  if (t.notes.length) await ask("Hinweis", t.notes.map((n) => `<p>${esc(n)}</p>`).join(""), [["ok", "Schließen", "primary"]]);
  window.dispatchEvent(new Event("ab-changes"));
  return true;
}
const importChange = (id, groups, title) => followTask(() => api("/api/changes/import", { id, groups }), `„${title}“ wird importiert …`);

// Nach dem Erzeugen: Import als eigener Schritt
async function offerImport(change, text, notes = []) {
  await refreshChanges();
  const ready = change.groups.filter((g) => g.state === "erzeugt");
  const v = await ask(change.title, `<p>${esc(text)}</p>${notes.map((n) => `<p class="rt-warn">${esc(n)}</p>`).join("")}
    <p class="muted small">Unter „Änderungen“ kannst du das jederzeit importieren und wieder rückgängig machen.</p>`,
    [["later", "Später"], ["go", "Jetzt importieren", "accent"]]);
  if (v === "go" && await importChange(change.id, ready.map((g) => g.key), change.title)) {
    logLine(`Importiert: ${change.title}. X-Plane zeigt es nach dem nächsten Start.`);
    return true;
  }
  return false;
}

async function refreshChanges() {
  try {
    const d = await api("/api/changes", {});
    CH.list = d.changes; CH.backup = d.backup; CH.backupSet = d.backup_set; CH.logDir = d.log_dir;
  } catch (_) { CH.list = []; }
  const n = CH.list.filter((c) => !c.archived && !c.running && c.groups.some((g) => g.state === "erzeugt")).length;
  $("#ch-badge").textContent = n; $("#ch-badge").classList.toggle("hidden", !n);
  drawChanges(); drawAirportBar();
}
const finished = (c) => !c.running && c.groups.some((g) => g.state === "importiert" || g.state === "backup");
const picked = (c, g) => CH.picked.get(c.id)?.[g.key] ?? true;
// Eine Karte, für die Liste und das Archiv. pre macht die IDs eindeutig, wenn eine Änderung mehrfach erscheint.
function card(c, pre) {
  const alive = c.groups.filter((g) => g.state !== "geloescht");
  const total = alive.reduce((s, g) => s + g.size, 0);
  const id = (g) => esc(`ch-${pre}-${c.id}-${g.key}`);
  const mark = c.archived ? "" : `<input type="checkbox" class="ch-mark" title="${finished(c) ? "Zum Archivieren markieren" : "Ins Archiv kommt nur, was importiert oder im Backup ist."}" aria-label="Markieren"${finished(c) ? "" : " disabled"}${CH.marked.has(c.id) ? " checked" : ""}> `;
  return `<div class="card ch-card" data-id="${esc(c.id)}">
    <div class="card-title">${mark}<button type="button" class="lm-go ch-name" title="Umbenennen">${esc(c.title)}</button>${alive.length ? `<span class="muted small">${size(total)}</span>` : ""}</div>
    ${c.created ? `<div class="muted small">${esc(c.created.replace(/^(\d+)-(\d+)-(\d+) /, "$3.$2.$1, "))} Uhr</div>` : ""}
    <ul class="ch-groups">${c.groups.map((g) => `<li>${g.state === "geloescht" ? '<span class="ch-gap"></span>' : `<input type="checkbox" data-group="${esc(g.key)}" id="${id(g)}"${picked(c, g) ? " checked" : ""}>`}
      <label for="${id(g)}"><b>${esc(g.label)}</b><span class="muted small">${[g.count, g.state === "geloescht" ? "" : size(g.size)].filter(Boolean).map(esc).join(" · ")}</span>
      ${g.note ? `<span class="muted small">${esc(g.note)}</span>` : ""}${g.state === "geloescht" ? "" : `<span class="muted small ch-place">${g.places.map(esc).join("<br>")}</span>`}</label>
      <span class="pill ${CH_STATE[g.state][0]}">${CH_STATE[g.state][1]}</span></li>`).join("")}</ul>
    ${c.running ? '<div class="muted small">Wird gerade erzeugt.</div>' : `<div class="row wrap ch-actions"></div>`}</div>`;
}
function drawChanges() {
  $("#ch-empty").classList.toggle("hidden", CH.list.length > 0);
  $("#ch-foot").textContent = CH.list.length ? `Protokolldateien: ${CH.logDir}` : "";
  const active = CH.list.filter((c) => !c.archived);
  CH.marked = new Set(active.filter((c) => finished(c) && CH.marked.has(c.id)).map((c) => c.id));
  $("#ch-list").innerHTML = active.map((c) => card(c, "a")).join("");
  $("#ch-archive-go").disabled = !CH.marked.size;
  drawArchive();
  $$("#ch-list .ch-card, #ch-archive-list .ch-card").forEach(drawActions);
}
function drawArchive() {
  const old = CH.list.filter((c) => c.archived), by = $("#ch-archive-by").value;
  const keys = (c) => (by === "type" ? c.types : by === "icao" ? [c.icao || "Ohne ICAO"] : [c.region || "Ohne Region"]);
  const sets = new Map();
  old.forEach((c) => keys(c).forEach((k) => sets.set(k, [...(sets.get(k) || []), c])));
  $("#ch-archive").classList.toggle("hidden", !old.length);
  // „toggle“ meldet der Browser erst nach dem Aufklappen, bis dahin gilt, was gerade zu sehen ist
  $$("#ch-archive-list details").forEach((d) => CH.open[d.open ? "add" : "delete"](d.dataset.key));
  $("#ch-archive-list").innerHTML = [...sets.keys()].sort((a, b) => a.localeCompare(b, "de")).map((k, i) => {
    const rows = sets.get(k);
    return `<details class="setg" data-key="${esc(`${by}|${k}`)}"${CH.open.has(`${by}|${k}`) ? " open" : ""}><summary>${esc(k)}<small>${rows.length} ${rows.length === 1 ? "Eintrag" : "Einträge"}</small></summary>${rows.map((c) => card(c, `g${i}`)).join("")}</details>`;
  }).join("");
}
const chosen = (c) => c.groups.filter((g) => g.state !== "geloescht" && picked(c, g));
// Von den angekreuzten Gruppen diejenigen, auf die der Knopf passt
const CH_FIT = { import: ["erzeugt", "backup"], backup: ["erzeugt", "importiert"] };
const fit = (groups, what) => (CH_FIT[what] ? groups.filter((g) => CH_FIT[what].includes(g.state)) : groups);
function drawActions(card) {
  const c = CH.list.find((x) => x.id === card.dataset.id), box = card.querySelector(".ch-actions");
  if (!box) return;
  const back = c.archived ? '<button class="btn grow" data-do="unarchive">Aus dem Archiv holen</button>' : "";
  if (c.groups.every((g) => g.state === "geloescht")) { box.innerHTML = `<button class="btn tiny" data-do="forget">Eintrag entfernen</button>${back}`; return; }
  const g = chosen(c), can = fit(g, "import").length, move = fit(g, "backup").length;
  const why = !CH.backup ? (CH.backupSet ? "Das Backup ist in den Einstellungen ausgeschaltet." : "Bitte zuerst in den Einstellungen ein Backup-Verzeichnis eintragen.") : "";
  const active = g.some((x) => x.state === "importiert");
  box.innerHTML = (can ? `<button class="btn accent grow" data-do="import">${fit(g, "import").every((x) => x.state === "backup") ? "Wieder importieren" : "In X-Plane importieren"}</button>` : "")
    + (active ? '<div class="ch-undo muted small">Änderungen rückgängig machen:</div>' : "")
    + `<button class="btn grow" data-do="backup"${move && !why ? "" : " disabled"} title="${esc(why)}">In Backup verschieben</button>`
    + `<button class="btn danger grow" data-do="delete"${g.length ? "" : " disabled"}>Endgültig löschen</button>`
    + back
    + (why && active ? `<div class="muted small ch-undo">${esc(why)}</div>` : "");
}
function cardChanged(e) {
  const card = e.target.closest(".ch-card");
  if (!card) return;
  if (e.target.classList.contains("ch-mark")) {
    CH.marked[e.target.checked ? "add" : "delete"](card.dataset.id);
    $("#ch-archive-go").disabled = !CH.marked.size;
    return;
  }
  if (!e.target.dataset.group) return;
  CH.picked.set(card.dataset.id, Object.fromEntries([...card.querySelectorAll("[data-group]")].map((x) => [x.dataset.group, x.checked])));
  // dieselbe Änderung kann im Archiv mehrfach stehen: alle Karten gleich halten
  $$("#ch-list .ch-card, #ch-archive-list .ch-card").filter((x) => x.dataset.id === card.dataset.id).forEach((x) => {
    x.querySelectorAll("[data-group]").forEach((b) => { b.checked = CH.picked.get(card.dataset.id)[b.dataset.group]; });
    drawActions(x);
  });
}
async function cardClicked(e) {
  const card = e.target.closest(".ch-card");
  if (!card) return;
  const c = CH.list.find((x) => x.id === card.dataset.id), what = e.target.dataset.do;
  if (e.target.closest(".ch-name")) {
    const title = prompt("Name der Änderung:", c.title);
    if (title) { try { await api("/api/changes/rename", { id: c.id, title }); } catch (x) { alert(x.message); } refreshChanges(); }
    return;
  }
  if (!what) return;
  if (what === "forget") { await api("/api/changes/forget", { id: c.id }).catch((x) => alert(x.message)); return refreshChanges(); }
  if (what === "unarchive") { await api("/api/changes/unarchive", { ids: [c.id] }).catch((x) => alert(x.message)); return refreshChanges(); }
  const g = fit(chosen(c), what), groups = g.map((x) => x.key);
  if (what === "import") {
    if (await importChange(c.id, groups, c.title)) logLine(`Importiert: ${c.title}. X-Plane zeigt es nach dem nächsten Start.`);
    return;
  }
  const names = g.map((x) => `<li>${esc(x.label)}, ${size(x.size)}</li>`).join(""), sum = size(g.reduce((s, x) => s + x.size, 0));
  const v = what === "delete"
    ? await ask("Endgültig löschen?", `<p>Aus „${esc(c.title)}“ werden gelöscht:</p><ul>${names}</ul><p>Die Daten sind danach weg und müssten neu erzeugt werden.</p>`,
      [["", "Abbrechen"], ...(CH.backup && fit(g, "backup").length === g.length ? [["backup", "Lieber ins Backup"]] : []), ["delete", `${sum} löschen`, "danger"]])
    : await ask("In Backup verschieben?", `<p>Diese Teile von „${esc(c.title)}“ kommen aus X-Plane heraus und lassen sich später wieder importieren:</p><ul>${names}</ul><p class="muted small">${esc(CH.backup)}</p>`,
      [["", "Abbrechen"], ["backup", `${sum} verschieben`, "primary"]]);
  if (v) await followTask(() => api("/api/changes/undo", { id: c.id, groups, mode: v }), v === "backup" ? "Wird ins Backup verschoben …" : "Wird gelöscht …");
}
for (const list of ["#ch-list", "#ch-archive-list"]) {
  $(list).addEventListener("change", cardChanged);
  $(list).addEventListener("click", cardClicked);
}

// ------------------------------------------------------------------ Archiv
async function archiveMarked() {
  const ids = [...CH.marked];
  const send = (mode) => withBusy("Wird archiviert …", () => api("/api/changes/archive", { ids, mode }));
  let d = await send("");
  if (d?.conflicts) {
    const old = d.conflicts.map((x) => `<li>„${esc(x.old.title)}“, archiviert am ${esc(x.old.archived.replace(/^(\d+)-(\d+)-(\d+) (\d+:\d+).*/, "$3.$2.$1, $4"))} Uhr</li>`);
    const v = await ask("Archiv aktualisieren?", `<p>Zum selben Ziel steht schon im Archiv:</p><ul>${[...new Set(old)].join("")}</ul><p>Beim Überschreiben ersetzt die neue Änderung den alten Eintrag. Die ältere Fassung wird samt ihrem Backup gelöscht.</p>`,
      [["", "Abbrechen"], ["new", "Neuen Eintrag anlegen"], ["replace", "Eintrag überschreiben", "primary"]]);
    if (!v) return;
    d = await send(v);
  }
  if (d) CH.marked.clear();
  await refreshChanges();
}
$("#ch-archive-go").addEventListener("click", archiveMarked);
$("#ch-archive-by").addEventListener("change", drawChanges);
$("#ch-archive-list").addEventListener("toggle", (e) => {
  if (e.target.dataset.key) CH.open[e.target.open ? "add" : "delete"](e.target.dataset.key);
}, true);

// ------------------------------------------------------------------ Szenerie-Check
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

window.addEventListener("ab-nav", () => { if (NAV.area === "changes" && CH.seen !== "changes") refreshChanges(); CH.seen = NAV.area; });
