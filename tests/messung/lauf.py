"""Vorübergehend: Warum lädt die Seite auf den Windows-Rechnern so langsam?"""
import os, socket, sys, tempfile, time, threading
if os.name == "nt": os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", os.path.join(os.environ["LOCALAPPDATA"], "ms-playwright"))
home = tempfile.mkdtemp()
for k in ("APPDATA", "LOCALAPPDATA", "HOME", "USERPROFILE"):
    os.environ.setdefault("X" + k, os.environ.get(k, "")); 
os.environ["APPDATA"] = os.environ["LOCALAPPDATA"] = home
from playwright.sync_api import sync_playwright
from airportbuilder import server

def t(name, f, n=3):
    out = []
    for _ in range(n):
        a = time.perf_counter()
        try: f()
        except Exception as ex: name += f" [{type(ex).__name__}]"
        out.append(round(time.perf_counter() - a, 3))
    print(name, out, flush=True)

t("getfqdn", lambda: socket.getfqdn("127.0.0.1"))
t("geschlossener Port", lambda: socket.create_connection(("127.0.0.1", 28499), 5))
def start():
    global srv, st, url
    srv, st, url = server.start_server()
    st.browser_mode = True; import traceback; traceback.print_exc = lambda *a, **k: None
t("start_server", start)
JS = """() => { const n = performance.getEntriesByType('navigation')[0];
 const r = performance.getEntriesByType('resource').map(e => [Math.round(e.startTime), Math.round(e.requestStart - e.startTime), Math.round(e.responseEnd - e.requestStart), e.name.split('/').pop().slice(0,30)]);
 r.sort((a,b) => (b[1]+b[2]) - (a[1]+a[2])); return [Math.round(n.responseEnd), Math.round(n.domContentLoadedEventEnd), Math.round(n.loadEventEnd), r.length, r.slice(0,4)] }"""
GL = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
def pages(tag):
    with sync_playwright() as p:
        for name, args, js in (("wie Test", GL, True), ("ohne Proxy", GL + ["--no-proxy-server"], True), ("ohne JS-Messung", GL, False), ("ohne GL", [], True)):
            b = p.chromium.launch(args=args)
            for i in range(3):
                c = b.new_context(viewport={"width": 1500, "height": 950}); g = c.new_page()
                c.route(lambda u: "127.0.0.1" not in u, lambda r: r.abort())
                if js:
                    d = c.new_cdp_session(g); d.send("Profiler.enable"); d.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": False})
                a = time.perf_counter()
                try: g.goto(url, timeout=90000); info = g.evaluate(JS)
                except Exception as ex: info = str(ex)[:80]
                print(tag, name, i, round(time.perf_counter() - a, 2), info, flush=True)
                c.close()
            b.close()
pages("frei")
if len(sys.argv) > 1:
    import subprocess
    if sys.argv[1] == "last":
        ps = [subprocess.Popen([sys.executable, __file__]) for _ in range(3)]
        [q.wait() for q in ps]
os._exit(0)
