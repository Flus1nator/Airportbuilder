/* Fotos suchen und auswählen: freie Bilder von Wikimedia Commons und Openverse. */
"use strict";

window.AB_pics = (() => {
  const root = document.createElement("div");
  root.className = "viewer pics-root hidden";
  root.innerHTML = `<div class="viewer-bar"><button type="button" class="btn tiny" data-x="back"></button><strong data-x="title"></strong>
      <form data-x="form" class="pics-form"><input type="search" maxlength="120" aria-label="Suchbegriff" data-x="q"><button class="btn tiny" data-x="go">Suchen</button></form>
      <span class="grow"></span><span class="muted small" data-x="count"></span><button type="button" class="btn tiny primary" data-x="ok">Auswahl übernehmen</button></div>
    <p class="muted small pics-hint" data-x="hint"></p><div class="pics-grid" data-x="grid"></div>`;
  document.body.append(root);
  const x = Object.fromEntries([...root.querySelectorAll("[data-x]")].map((e) => [e.dataset.x, e]));
  const HINT = "Freie Bilder von Wikimedia Commons und Openverse. Prüfe, ob wirklich das Bauwerk zu sehen ist. Urheber und Lizenz werden mit dem Modell gespeichert.";
  let o = null, photos = [], on = new Set(), done = null;

  function draw() {
    x.count.textContent = `${on.size} von höchstens ${o.max} ausgewählt`;
    x.ok.disabled = !on.size && !o.on?.length;
    x.grid.replaceChildren(...photos.map((p) => {
      const b = document.createElement("div"), pic = document.createElement("button"), img = document.createElement("img"), text = document.createElement("div"), link = document.createElement("a");
      b.className = "pic" + (on.has(p.id) ? " on" : "");
      pic.type = "button"; pic.className = "pic-img"; pic.setAttribute("aria-pressed", on.has(p.id)); pic.title = p.title;
      img.src = p.thumb; img.alt = p.title; img.loading = "lazy"; img.referrerPolicy = "no-referrer";
      pic.append(img);
      pic.addEventListener("click", () => { if (!on.delete(p.id) && on.size < o.max) on.add(p.id); draw(); });
      text.className = "small"; text.textContent = p.title;
      link.className = "small muted"; link.textContent = [p.author, p.license].filter(Boolean).join(", ") || "Quelle"; link.href = "#";
      link.addEventListener("click", (e) => { e.preventDefault(); api("/api/open_url", { url: p.page }).catch((err) => alert(err.message)); });
      b.append(pic, text, link);
      return b;
    }));
    if (!photos.length) x.grid.innerHTML = '<p class="muted">Keine Fotos gefunden. Versuche einen anderen Suchbegriff, zum Beispiel mit dem Ort.</p>';
  }
  async function search() {
    x.go.disabled = true; x.hint.textContent = "Fotos werden gesucht …";
    try {
      const d = await api("/api/photo_search", { query: x.q.value.trim(), lat: o.lat, lon: o.lon });
      const keep = photos.filter((p) => on.has(p.id));
      photos = [...keep, ...d.photos.filter((p) => !on.has(p.id))];
      x.hint.textContent = [...(d.errors || []), HINT].join(" ");
      draw();
    } catch (e) { x.hint.textContent = e.message; }
    x.go.disabled = false;
  }
  function finish(result) { dropOverlay(root); root.classList.add("hidden"); const f = done; done = null; f?.(result); }
  x.form.addEventListener("submit", (e) => { e.preventDefault(); search(); });
  x.back.addEventListener("click", () => finish(null));
  x.ok.addEventListener("click", () => finish({ ids: [...on], photos }));
  root.addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Escape") finish(null); });

  return {
    /** o: {title, back, query, lat, lon, photos, on, max}. Ergebnis {ids, photos} oder null bei „Zurück“ */
    pick(opts) {
      if (done) finish(null);                   // eine geparkte Auswahl gilt als abgebrochen
      o = { max: 8, ...opts }; photos = o.photos || []; on = new Set(o.on || []);
      x.title.textContent = `Fotos: ${o.title || ""}`; x.back.textContent = `← ${o.back || "Zurück"}`; x.q.value = o.query || ""; x.hint.textContent = HINT;
      root.style.top = document.querySelector(".topbar").offsetHeight + "px"; root.style.bottom = document.querySelector(".logbar").offsetHeight + "px";
      root.classList.remove("hidden"); draw(); x.q.focus();
      registerOverlay(NAV.area, { root, drop: () => finish(null) });
      if (!photos.length && x.q.value) search();
      return new Promise((ok) => { done = ok; });
    },
  };
})();
