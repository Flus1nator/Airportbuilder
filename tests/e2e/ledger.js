/* Läuft im Test vor der Seite: meldet vorhandene und wirklich bediente Elemente und zählt offene Anfragen. */
(() => {
  const CONTROLS = "button, input:not([type=hidden]), select, textarea, summary, a[href]";
  const VENDOR = ".leaflet-control-zoom, .leaflet-control-layers, .leaflet-control-attribution, .leaflet-pm-toolbar, .leaflet-popup-close-button";
  const T = window.__ab = { pending: 0 };
  const short = (e) => {
    const d = [...e.attributes].map((a) => a.name).find((n) => n.startsWith("data-"));
    return d ? `[${d}]` : e.classList.length ? `.${e.classList[0]}` : e.tagName.toLowerCase();
  };
  // Laufende Nummern und Zeitstempel gibt es nur in diesem Lauf: Solche Elemente zählen nach ihrer Form
  const fixed = (e) => e.id && !/-\d+(-|$)|\d{6,}/.test(e.id);
  const key = (e) => {
    if (fixed(e)) return `#${e.id}`;
    let p = e.parentElement;
    while (p && !fixed(p)) p = p.parentElement;
    return `${p ? `#${p.id}` : "body"} ${short(e)}`;
  };
  const sent = { known: new Set(), used: new Set() };
  const tell = (kind, keys) => {
    const fresh = [...new Set(keys)].filter((k) => !sent[kind].has(k));
    fresh.forEach((k) => sent[kind].add(k));
    if (fresh.length) window.__abTell(kind, fresh);
  };
  const look = (root) => {
    if (root.nodeType !== 1 && root.nodeType !== 9) return;
    const all = [...(root.matches?.(CONTROLS) ? [root] : []), ...root.querySelectorAll(CONTROLS)];
    tell("known", all.filter((e) => e.isConnected && !e.closest(VENDOR)).map(key));
  };
  const use = (e) => {
    if (!e.isTrusted && e.target.type !== "file") return;             // Dateien legt Playwright selbst ins Feld
    const c = e.target.closest?.(CONTROLS) || e.target.closest?.("label")?.control;
    // Ein Klick per Skript löst bei Kästchen trotzdem echte input- und change-Ereignisse aus: dort zählt nur der Klick selbst
    if (e.type !== "click" && c?.matches("[type=checkbox], [type=radio]")) return;
    if (c && !c.closest(VENDOR)) tell("used", [key(c)]);
  };
  for (const n of ["click", "input", "change"]) window.addEventListener(n, use, true);
  document.addEventListener("DOMContentLoaded", () => look(document));
  new MutationObserver((list) => { for (const m of list) { if (m.type === "attributes") look(m.target); else m.addedNodes.forEach(look); } })
    .observe(document, { childList: true, subtree: true, attributes: true, attributeFilter: ["id"] });
  const real = window.fetch;
  window.fetch = (...a) => {
    T.pending += 1;
    // erst nach der Antwort und ihrer Verarbeitung wieder abziehen
    const p = real(...a), done = () => setTimeout(() => { T.pending -= 1; }, 0);
    p.then((r) => r.clone().arrayBuffer().then(done, done), done);
    return p;
  };
})();
