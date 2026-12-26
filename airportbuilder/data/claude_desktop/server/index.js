/* Erweiterung für Claude Desktop: drei Werkzeuge, ohne weitere Pakete. Spricht MCP über stdin/stdout
   (eine JSON-RPC-Nachricht je Zeile) und mit dem laufenden Airportbuilder nur auf 127.0.0.1. */
"use strict";

const fs = require("fs");
const os = require("os");
const path = require("path");
const http = require("http");
const readline = require("readline");

const NOT_RUNNING = "Bitte den Airportbuilder starten und ein Gebäude im Baukasten öffnen.";
const SCHEMA = JSON.parse(fs.readFileSync(path.join(__dirname, "schema.json"), "utf8"));
const TOOLS = [
  { name: "gebaeude_lesen", description: "Liest das im Baukasten von Airportbuilder offene Gebäude: Modell, Regeln für Änderungen, Standort, Ausrichtung, Umriss der Karte, Höhe, Fotos und Luftbild. Immer zuerst aufrufen.",
    inputSchema: { type: "object", properties: {}, additionalProperties: false } },
  { name: "gebaeude_aendern", description: "Schlägt eine Änderung am offenen Gebäude vor. Der Nutzer setzt sie im Baukasten ein oder verwirft sie.",
    inputSchema: SCHEMA },
  { name: "gebaeude_ansicht", description: "Zeigt das Modell als Bild: vorne, hinten, beide Seiten, oben und schräg. Nach jedem Vorschlag aufrufen und mit Fotos und Luftbild vergleichen.",
    inputSchema: { type: "object", properties: { stand: { type: "string", enum: ["vorschlag", "baukasten"],
      description: "vorschlag (Vorgabe): dein letzter Vorschlag. baukasten: was der Nutzer gerade offen hat." } }, additionalProperties: false } },
];
let building = "";          // Kennung aus dem letzten Lesen: ein Vorschlag gilt nur für dieses Gebäude

// Derselbe Ordner wie beim Programm (settings.settings_path)
function read(name) {
  // Gibt Claude Desktop APPDATA nicht weiter, liegt der Ordner unter Windows trotzdem dort
  const home = os.homedir();
  const bases = process.env.APPDATA ? [process.env.APPDATA]
    : [...(process.platform === "win32" ? [path.join(home, "AppData", "Roaming")] : []), path.join(home, ".config")];
  for (const base of bases) {
    try { return JSON.parse(fs.readFileSync(path.join(base, "Airportbuilder", name), "utf8")) || {}; } catch (_) { /* nächster Ort */ }
  }
  return {};
}

function request(port, method, route, token, body) {
  return new Promise((done, fail) => {
    const data = body === undefined ? null : Buffer.from(JSON.stringify(body), "utf8");
    const headers = data ? { "Content-Type": "application/json", "Content-Length": data.length, "X-Token": token } : {};
    const req = http.request({ host: "127.0.0.1", port, path: route, method, headers, timeout: 60000 }, (res) => {
      const parts = [];
      res.on("data", (d) => parts.push(d));
      res.on("end", () => {
        try { done({ status: res.statusCode, data: JSON.parse(Buffer.concat(parts).toString("utf8")) }); } catch (e) { fail(e); }
      });
    });
    req.on("timeout", () => req.destroy(new Error("Zeitüberschreitung")));
    req.on("error", fail);
    req.end(data);
  });
}

// Port und Schlüssel: nur ein Programm, dessen Kennung zu session.json passt, ist das eigene
async function server() {
  const session = read("session.json");
  const valid = (p) => Number.isInteger(p) && p >= 1024 && p <= 65535;
  const first = [read("settings.json").port, read("claude_desktop.json").port].find(valid);
  if (session.token && session.boot && first) {
    for (let port = first; port < Math.min(first + 10, 65536); port++) {
      try {
        const r = await request(port, "GET", "/api/ping");
        if (r.data.app === "airportbuilder" && r.data.boot === session.boot) return { port, token: session.token };
      } catch (_) { /* dort läuft nichts */ }
    }
  }
  throw new Error(NOT_RUNNING);
}

async function ask(route, body) {
  const s = await server();
  const r = await request(s.port, "POST", route, s.token, body);
  if (r.status !== 200) throw new Error(r.data.error || `Der Airportbuilder antwortet mit ${r.status}.`);
  return r.data;
}

const text = (t) => [{ type: "text", text: t }];
const pictures = (list) => (list || []).flatMap((p) => [...text(p.caption), { type: "image", data: p.data, mimeType: p.type }]);

async function tool(name, args) {
  if (name === "gebaeude_lesen") {
    const d = await ask("/api/bridge/model", { images: true });
    building = d.id;
    return [...text(d.text), ...pictures(d.images)];
  }
  if (name === "gebaeude_aendern") {
    if (!building) throw new Error("Bitte zuerst gebaeude_lesen aufrufen.");
    const d = await ask("/api/bridge/propose", { id: building, change: args });
    return text(["Der Vorschlag liegt im Baukasten. Dort setzt der Nutzer ihn ein oder verwirft ihn.", ...d.notes,
      "Prüfe ihn jetzt mit gebaeude_ansicht."].join(" "));
  }
  if (name === "gebaeude_ansicht") {
    if (!building) throw new Error("Bitte zuerst gebaeude_lesen aufrufen.");
    return pictures((await ask("/api/bridge/view", { id: building, which: args.stand || "vorschlag" })).images);
  }
  throw new Error(`Unbekanntes Werkzeug: ${name}`);
}

async function handle(msg) {
  const { id, method, params } = msg;
  if (id === undefined || id === null) return null;           // Mitteilungen brauchen keine Antwort
  const result = (r) => ({ jsonrpc: "2.0", id, result: r });
  if (method === "initialize") {
    return result({ protocolVersion: params?.protocolVersion || "2025-06-18", capabilities: { tools: {} },
      serverInfo: { name: "airportbuilder", version: "1" } });
  }
  if (method === "ping") return result({});
  if (method === "tools/list") return result({ tools: TOOLS });
  if (method === "tools/call") {
    try { return result({ content: await tool(params?.name, params?.arguments || {}) }); }
    catch (e) { return result({ content: text(e.message), isError: true }); }
  }
  return { jsonrpc: "2.0", id, error: { code: -32601, message: "Unbekannte Methode" } };
}

let queue = Promise.resolve();          // der Reihe nach antworten
readline.createInterface({ input: process.stdin, terminal: false }).on("line", (line) => {
  queue = queue.then(async () => {
    let msg;
    try { msg = JSON.parse(line); } catch (_) { return; }
    const reply = await handle(msg);
    if (reply) process.stdout.write(JSON.stringify(reply) + "\n");
  });
});
