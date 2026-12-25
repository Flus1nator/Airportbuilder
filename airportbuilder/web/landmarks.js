/* Reiter „Landmarken“: Auswahl, Markierungen auf der Karte, Prüfung, eigene Gebäude, Paket bauen. */
"use strict";

const LM = { items: [], status: null, layer: L.layerGroup(), pins: new Map(), picking: false, loaded: false };
const lmTab = () => $("#tab-landmarks").classList.contains("active");
const lmItem = (id) => LM.items.find((x) => x.id === id);
const lmNum = (v) => Number(v).toLocaleString("de-DE", { maximumFractionDigits: 1 });

function lmStatusText(it) {
  const s = LM.status?.[it.id];
  if (!s) return "";
  const solid = s.replaced.filter((r) => !/\/details\//.test(r.path));
  if (!solid.length) return "Dort steht bisher kein Modell.";
  const top = solid.reduce((a, b) => (b.height > a.height ? b : a));
  const name = top.path.split("/").pop().replace(/\.\w+$/, "") + (top.height > 1 ? `, ${top.height} m` : "");
  return `Ersetzt ${solid.length === 1 ? "eine einfache Form" : `${solid.length} einfache Formen`} (${name}).`;
}

function lmApply(d) {
  LM.items = d.items;
  $("#lm-pack").textContent = d.pack ? `Gebaut in: ${d.pack}` : "Noch nicht gebaut.";
  $("#lm-unbuild").classList.toggle("hidden", !d.pack);
  lmDraw();
}

function lmDraw() {
  const groups = [...new Set(LM.items.map((x) => x.group))];
  $("#lm-groups").innerHTML = groups.map((g) => {
    const its = LM.items.filter((x) => x.group === g), on = its.filter((x) => x.on).length;
    return `<div class="card"><label class="check lm-group"><input type="checkbox" data-group="${esc(g)}"${on === its.length ? " checked" : ""}>
      <span class="card-title">${esc(g)} <span class="muted small">${on} von ${its.length}</span></span></label>
      <ul class="list lm-list">${its.map((it) => `<li data-id="${esc(it.id)}">
        <input type="checkbox" class="lm-on" title="Beim Bauen berücksichtigen" aria-label="${esc(it.name)} bauen"${it.on ? " checked" : ""}>
        <div class="lm-text"><button type="button" class="lm-go" title="Auf der Karte zeigen">${esc(it.name)}</button>
          <div class="muted small">${it.estimated ? `<label class="lm-h" title="Höhe nicht belegt. Hier lässt sie sich anpassen.">ca. <input type="number" min="5" max="400" step="0.5" value="${it.height}"> m, geschätzt</label>`
            : `${lmNum(it.height)} m`}${it.note ? ` · ${esc(it.note)}` : ""}</div>
          <div class="small lm-status">${esc(lmStatusText(it))}</div></div>
        <button type="button" class="btn tiny lm-3d">3D</button>${it.custom ? '<button type="button" class="btn tiny lm-del" title="Aus der Liste entfernen">✕</button>' : ""}</li>`).join("")}</ul></div>`;
  }).join("");
  for (const box of $$("#lm-groups [data-group]")) {
    const its = LM.items.filter((x) => x.group === box.dataset.group), on = its.filter((x) => x.on).length;
    box.indeterminate = on > 0 && on < its.length;
  }
  $("#lm-build").textContent = `${LM.items.filter((x) => x.on).length} Landmarken bauen`;
  $("#lm-build").disabled = !LM.items.some((x) => x.on);
  LM.layer.clearLayers(); LM.pins.clear();
  for (const it of LM.items) {
    const pin = L.circleMarker([it.lat, it.lon], { radius: 7, weight: 2, color: it.on ? "#ffb454" : "#8b93a3",
      fillColor: it.on ? "#ffb454" : "#2a2e36", fillOpacity: it.on ? 0.55 : 0.4 });
    pin.bindTooltip(`${esc(it.name)}, ${lmNum(it.height)} m`);
    pin.on("click", (e) => { L.DomEvent.stop(e); window.AB_landmark3d(it.id); });
    pin.addTo(LM.layer); LM.pins.set(it.id, pin);
  }
}

async function lmSave(change) {
  try { lmApply(await api("/api/landmarks_state", change)); }
  catch (e) { alert(e.message); lmDraw(); }
}
const lmOff = () => LM.items.filter((x) => !x.on).map((x) => x.id);

async function lmOpen() {
  if (!map.hasLayer(LM.layer)) LM.layer.addTo(map);
  if (LM.loaded) return;
  try {
    lmApply(await api("/api/landmarks", {}));
    LM.loaded = true;
    const home = LM.items.filter((x) => x.group !== "Mallorca");
    if (home.length && !S.project) map.fitBounds(L.latLngBounds(home.map((x) => [x.lat, x.lon])).pad(0.08));
  } catch (e) { $("#lm-pack").textContent = e.message; }
}
$$(".tabs button").forEach((b) => b.addEventListener("click", () => {
  if (lmTab()) return lmOpen();
  LM.layer.remove(); lmPick(false);
}));

$("#lm-groups").addEventListener("change", (e) => {
  const t = e.target;
  if (t.dataset.group) LM.items.forEach((x) => { if (x.group === t.dataset.group) x.on = t.checked; });
  else if (t.classList.contains("lm-on")) lmItem(t.closest("li").dataset.id).on = t.checked;
  else if (t.type === "number") return lmSave({ heights: { [t.closest("li").dataset.id]: t.value === "" ? null : Number(t.value) } });
  lmSave({ off: lmOff() });
});
$("#lm-groups").addEventListener("click", (e) => {
  const li = e.target.closest("li[data-id]");
  if (!li) return;
  const it = lmItem(li.dataset.id);
  if (e.target.closest(".lm-3d")) window.AB_landmark3d(it.id);
  else if (e.target.closest(".lm-go")) { map.setView([it.lat, it.lon], 17); LM.pins.get(it.id)?.openTooltip(); }
  else if (e.target.closest(".lm-del")) {
    if (confirm(`„${it.name}“ aus der Liste entfernen?`)) api("/api/landmarks_remove", { id: it.id }).then(lmApply).catch((x) => alert(x.message));
  }
});

$("#lm-check").addEventListener("click", async () => {
  const d = await withBusy("Installierte Szenerie wird gelesen (beim ersten Mal etwa eine halbe Minute) …", () => api("/api/landmarks_check", {}));
  if (d) { LM.status = d.status; lmDraw(); }
});
$("#lm-build").addEventListener("click", async () => {
  const d = await withBusy("Landmarken werden gebaut …", () => api("/api/landmarks_build", {}));
  if (!d) return;
  lmApply(await api("/api/landmarks", {}));
  alert(`${d.count} Landmarken gebaut.\n\n${d.output_dir}\n\nX-Plane neu starten. Das Paket muss in der scenery_packs.ini über simHeaven und den Luftbildern stehen. Neue Pakete setzt X-Plane selbst nach oben.`);
});
$("#lm-unbuild").addEventListener("click", async () => {
  if (!confirm("Das Landmarken-Paket aus „Custom Scenery“ löschen? Die Auswahl hier bleibt erhalten.")) return;
  try { lmApply(await api("/api/landmarks_unbuild", {})); } catch (e) { alert(e.message); }
});

// ------------------------------------------------------------------ eigenes Gebäude aus OSM
function lmPick(on) {
  if (LM.picking === on) return;
  LM.picking = on;
  $("#lm-add").textContent = on ? "Abbrechen" : "＋ Weiteres Gebäude";
  hint(on ? "Auf der Karte das Gebäude anklicken" : "");
}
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
    lmApply(d);
    $("#lm-found").classList.add("hidden");
    window.AB_landmark3d(d.added);
  } catch (x) { alert(x.message); }
});
