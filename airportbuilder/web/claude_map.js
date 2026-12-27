/* „Mit Claude“ in den Reitern „Landmarken“, „Orthos“, „Route“ und „Tools“: Art anmelden, Ergebnis einsetzen und zurücknehmen.
   Braucht AB_task (claude_task.js) und die Skripte dieser Reiter. Es wird nichts gestartet oder importiert. */
"use strict";

(() => {
  const look = L.layerGroup().addTo(map);       // Vorschau eines angeklickten Vorschlags
  window.addEventListener("ab-nav", () => look.clearLayers());
  const view = (digits) => {
    const b = map.getBounds(), f = 10 ** digits, lo = (v) => Math.floor(v * f) / f, hi = (v) => Math.ceil(v * f) / f;
    return [lo(b.getSouth()), lo(b.getWest()), hi(b.getNorth()), hi(b.getEast())];
  };
  // Der Auftrag behält seinen Schlüssel, solange der Reiter noch so steht, wie „Übernehmen“ ihn hinterlassen hat.
  // Sonst begänne beim erneuten Öffnen ein neuer Auftrag, und „Rückgängig“ wäre verloren.
  function keeper(state, ref) {
    let last = null, kept = null;
    return {
      ref: () => (kept?.state === state() ? kept.ref : (last = ref())),
      keep: () => { if (last) kept = { state: state(), ref: last }; },
    };
  }

  // ---------------------------------------------------------------- Landmarken
  async function lmDone(d) {
    lmGot(d);
    await loadLibrary();
    lmDraw();
  }
  window.AB_task.register("landmarks", {
    kind: "landmarks",
    ref: () => ({ bbox: frameBox().bbox.map((v) => Number(v.toFixed(2))), finds: LM.items.length }),
    look: (o) => map.setView([o.lat, o.lon], Math.max(map.getZoom(), 16)),
    async take(result) {
      result.ids.forEach((id) => { LM.off.delete(id); LM.taken.add(id); });
      LM.sel = result.ids[0];
      await lmDone(result);
      if (inArea("landmarks")) { go("lm-view"); lmDraw(); }
      logLine(result.ids.length === 1 ? "1 Landmarke von Claude erzeugt und gemerkt." : `${result.ids.length} Landmarken von Claude erzeugt und gemerkt.`);
      return async () => {
        const d = await api("/api/landmarks_drop", { ids: result.ids });
        result.ids.forEach((id) => LM.taken.delete(id));
        await lmDone(d);
      };
    },
  });
  $("#lm-claude").addEventListener("click", () => {
    const ids = [...LM.build].sort();
    if (!ids.length) return;
    const photos = Object.fromEntries(ids.filter((id) => LM.photos.get(id)?.length).map((id) => [id, LM.photos.get(id)]));
    window.AB_task.open("landmarks", { ref: { ids, photos, bbox: undefined, finds: undefined } });
  });

  // ---------------------------------------------------------------- Orthos
  const otNow = () => ({ tiles: [...OT.sel], zl: $("#ot-zl").value, area: $("#ot-area").value, pick: OT.pick });
  function otSet(s) {
    if (RT.running) throw new Error("Gerade werden Orthos erzeugt. Bitte erst danach übernehmen.");
    OT.sel = new Set(s.tiles); OT.pick = s.pick; OT.rated = ""; OT.hint = ""; OT.info.clear();
    $("#ot-zl").value = s.zl; $("#ot-area").value = s.area;
    if (tilePlan()) clearPlan(); else drawTiles();
    if (!OT.sel.size) tileSummary();
    drawScope(); drawSources();
    const fresh = s.tiles.filter((id) => !OT.look.has(id));
    if (fresh.length) lookTiles(fresh).then(otRate); else otRate();
  }
  const otKept = keeper(() => JSON.stringify([[...OT.sel].sort(), $("#ot-zl").value]), () => ({
    tiles: [...OT.sel].sort(), zl: Number($("#ot-zl").value), bbox: OT.sel.size ? undefined : view(0),
  }));
  const tileBounds = (id) => { const [s, w, n, e] = otBox(id); return [[s, w], [n, e]]; };
  window.AB_task.register("orthos", {
    kind: "orthos",
    ref: otKept.ref,
    look(o) {
      look.clearLayers();
      o.tiles.forEach((id) => L.rectangle(tileBounds(id), { weight: 3, dashArray: "8 6", fill: false, interactive: false }).addTo(look));
      map.fitBounds(L.latLngBounds(o.tiles.flatMap(tileBounds)).pad(0.2));
    },
    take(result) {
      const before = otNow(), mine = result.tiles.map(otMain).filter(Boolean);
      const area = mine.some((t) => !t.own) ? "all" : mine.length ? "fine" : before.area;
      otSet({ tiles: result.tiles, zl: String(result.zl), area, pick: result.source });
      otKept.keep();
      look.clearLayers();
      if (inArea("orthos")) { go("scope"); map.fitBounds(L.latLngBounds(result.tiles.flatMap(tileBounds)).pad(0.2)); }
      return () => otSet(before);
    },
  });

  // ---------------------------------------------------------------- Route
  const rtPoints = () => (RT.route?.points || []).map((p) => [Number(p.lat.toFixed(4)), Number(p.lon.toFixed(4)), p.name || ""]);
  const rtKept = keeper(() => JSON.stringify([rtPoints(), RT.rules]), () => ({
    route: rtPoints(), rules: RT.rules, alt: $("#rt-alt").value, bbox: RT.route ? undefined : view(0),
  }));
  function rtCheck() {
    if (RT.running) throw new Error("Gerade werden Orthos erzeugt. Bitte erst danach übernehmen.");
    if (RT.drawing) stopDraw();
  }
  window.AB_task.register("route", {
    kind: "route",
    ref: rtKept.ref,
    look(o) {
      look.clearLayers();
      const line = L.polyline(o.line, { color: "#ffd45e", weight: 4, dashArray: "8 8", interactive: false }).addTo(look);
      map.fitBounds(line.getBounds(), { padding: [50, 50] });
    },
    take(result) {
      rtCheck();
      const before = { route: RT.route, undo: RT.undo || [], rules: RT.rules, zl: RT.zl, alt: $("#rt-alt").value };
      look.clearLayers(); map.closePopup();
      setRoute(result, !inArea("route"));
      RT.undo = before.route ? [...before.undo, before.route] : [];
      $("#rt-undo").disabled = !RT.undo.length;
      rtKept.keep();
      if (inArea("route")) go("route-plan");
      return () => {
        rtCheck();
        RT.route = before.route; RT.undo = before.undo;
        clearPlan(); map.closePopup();
        $("#rt-alt").value = before.alt;
        setRules(before.rules);
        RT.zl = before.zl;
        drawQuality(); showRoute();
      };
    },
  });

  // ---------------------------------------------------------------- Brücken und Gelände („Tools“)
  window.AB_task.register("tools", {
    kind: "bridges",
    ref: () => ({ bbox: view(3) }),
    look(o) {
      look.clearLayers();
      const line = L.polyline(o.line, { color: "#ffd45e", weight: 6, interactive: false }).addTo(look);
      map.fitBounds(line.getBounds(), { padding: [80, 80], maxZoom: 17 });
    },
    async take(result) {
      look.clearLayers();
      await ptOffer(result, "Das Gelände an den Brücken ist vorbereitet. Es wird erst mit „Jetzt importieren“ in deine Ortho-Kachel eingesetzt.");
      return async () => {
        const c = (await api("/api/changes", {})).changes.find((x) => x.id === result.change.id);
        if (c?.groups.some((g) => g.state === "importiert")) throw new Error("Die Änderung ist schon importiert. Du nimmst sie im Reiter „Änderungen“ zurück.");
        if (c) {
          await followTask(() => api("/api/changes/undo", { id: c.id, groups: c.groups.map((g) => g.key), mode: "delete" }), "Wird gelöscht …");
          await api("/api/changes/forget", { id: c.id });
          await refreshChanges();
        }
        await ptLoad();
        ptDraw();
      };
    },
  });
})();
