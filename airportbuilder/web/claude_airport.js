/* „Mit Claude“ im Reiter Flughafen: meldet die Auftragsart an und setzt die Gebäude in das geöffnete Projekt.
   Braucht AB_task, S, api und open3D (app.js) sowie rpRemember, rpRedraw und dropBuilding (replace.js). */
"use strict";

(() => {
  const opened = (icao) => {
    const p = S.project;
    if (!p || p.icao !== icao) throw new Error("Dieser Flughafen ist nicht mehr geöffnet.");
    return p;
  };
  // Die 3D-Ansicht zeigen oder neu laden. Ein Fehler dabei darf das Übernehmen nicht zurücknehmen.
  function view(focus) {
    if (NAV.area !== "airport" || !window.AB3D) return;
    const shown = !document.getElementById("viewer").classList.contains("hidden");
    Promise.resolve(shown ? window.AB3D.reload(S.project, focus) : open3D(focus)).catch((e) => logLine("FEHLER: " + e.message));
  }

  async function take(result) {
    const project = opened(result.icao), ids = result.items.map((i) => i.id);
    const d = await api("/api/claude_airport_place", { project, items: result.items });
    if (S.project !== project) {
      await api("/api/claude_airport_drop", { project, ids });
      throw new Error("Der Flughafen wurde inzwischen geschlossen oder neu geladen. Es wurde nichts übernommen.");
    }
    rpRemember();
    for (const id of d.exclude) { const b = findB(id); if (b) b.excluded = true; }
    project.buildings.push(...d.add);
    rpRedraw();
    view(d.add[0]?.id);

    // Rücknahme: nur dieser Schritt. Spätere Änderungen an anderen Gebäuden bleiben.
    return async () => {
      const now = opened(result.icao);
      rpRemember();
      for (const b of d.add) dropBuilding(b.id);
      const still = new Set(now.buildings.flatMap((b) => b.instead || []));
      for (const id of d.exclude) { const b = findB(id); if (b && !still.has("building:" + id)) b.excluded = false; }
      rpRedraw();
      view(null);
      await api("/api/claude_airport_drop", { project: now, ids });
    };
  }

  window.AB_task.register("airport", {
    kind: "airport",
    ready: () => !!S.project,
    ref: () => ({ icao: S.project.icao }),
    data: () => api("/api/claude_airport_state", { project: S.project }),
    take,
    hide: true,
  });
})();
