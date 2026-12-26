"""Tempo der Ortho-Erzeugung: 20 Texturen ZL16 von einem nachgebildeten HTTPS-Dienst mit 30 ms Antwortzeit.

    python -m tests.bench_ortho

Rechnet zuerst wie 0.14.1 (neue Verbindung je Bildkachel, jede als eigene Datei, Rechnen in Threads), dann wie heute.
Der Ausgangswert entsteht so auf demselben Rechner im selben Lauf. Ziel: mindestens viermal so schnell. Keine Sperre,
von Hand gestartet.

Der Übungsdienst liegt auf demselben Rechner: Neue Verbindungen kosten hier keine Laufzeit im Netz, und 24 Verbindungen
mit 30 ms begrenzen den Faktor auf etwa 3. Mit echten Diensten und dem Quellcode von 0.14.1, je 8 Texturen ZL16
(26.12.2026): Spanien 14,3 auf 3,8 s, Niederlande 72,8 auf 18,1 s, Österreich 89,8 auf 13,0 s."""
import io
import os
import sys
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

from airportbuilder import __version__, net, ortho_build, ortho_encode
from airportbuilder.ortho_grid import TILES, Cell, cell_at
from airportbuilder.ortho_sources import TileStore, tile_url
from airportbuilder.ortho_tex import missing_share, shore_alpha, write_dds
from airportbuilder.safefile import keep

from .tile_server import TileServer, client_context

COUNT, ZL, DELAY_S, TARGET = 20, 16, .03, 4.0
TILE = (51, 7)


def ground(cells: list[Cell]) -> np.ndarray:
    """Zwei Dreiecke Land unter allen Texturen."""
    s, w = min(c.bounds[0] for c in cells) - 1, min(c.bounds[1] for c in cells) - 1
    n, e = max(c.bounds[2] for c in cells) + 1, max(c.bounds[3] for c in cells) + 1
    return np.array([[(w, s, 0), (e, s, 0), (e, n, 0)], [(w, s, 0), (e, n, 0), (w, n, 0)]], float)


def like_0_14_1(folder: Path, cache: Path, cells: list[Cell], src, land: np.ndarray) -> None:
    pool = ThreadPoolExecutor(12)

    def tile(z: int, x: int, y: int) -> bytes:
        req = urllib.request.Request(tile_url(src, z, x, y), headers={"User-Agent": f"Airportbuilder/{__version__}"})
        with net.urlopen(req, timeout=30) as r:
            data = r.read()
        Image.open(io.BytesIO(data)).verify()
        keep(cache / src.key / str(z) / str(x) / f"{y}.jpg", data)
        return data

    def one(c: Cell) -> None:
        alpha = shore_alpha(c, [land])
        im = Image.new("RGB", (TILES * 256, TILES * 256))
        load = lambda i: Image.open(io.BytesIO(tile(c.zl, c.x + i % TILES, c.y + i // TILES))).convert("RGB")      # noqa: E731
        for i, part in enumerate(pool.map(load, range(TILES * TILES))):
            im.paste(part, (i % TILES * 256, i // TILES * 256))
        missing_share(im, alpha)
        write_dds(folder / f"{c.y}_{c.x}.dds", im, alpha)

    with ThreadPoolExecutor(max(2, min(4, (os.cpu_count() or 4) // 2))) as threads:
        list(threads.map(one, cells))
    pool.shutdown()


def main() -> int:
    first = cell_at(TILE[0] + .5, TILE[1] + .5, ZL)
    cells = [Cell(ZL, first.x + i % 5 * TILES, first.y + i // 5 * TILES) for i in range(COUNT)]
    land = ground(cells)
    noise = np.random.default_rng(1).integers(-12, 12, (256, 256, 1))
    y, x = np.mgrid[0:256, 0:256]
    out = io.BytesIO()
    Image.fromarray(np.clip(np.stack([70 + x // 4, 95 + y // 5, 60 + x // 9], -1) + noise, 0, 255).astype(np.uint8)).save(out, "JPEG", quality=80)
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"
    trust = client_context()
    net.ssl_context = lambda: trust
    server = TileServer(tls=True, delay=DELAY_S, fixed=out.getvalue())
    took = {}
    try:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            src = server.source()

            def timed(name: str, work) -> None:
                server.connections = server.requests = 0
                began = time.perf_counter()
                work()
                took[name] = time.perf_counter() - began
                print(f"{name:>8}: {took[name]:6.1f} s, {server.requests} Abrufe über {server.connections} Verbindungen", flush=True)

            timed("0.14.1", lambda: like_0_14_1(tmp / "alt", tmp / "bilder", cells, src, land))
            timed("jetzt", lambda: ortho_build.build_textures(tmp / "neu", TILE, cells, src, TileStore(tmp / "leer"), [land], [],
                                                               threading.Event(), lambda *_: None, print))
            made = len(list((tmp / "neu" / "textures").glob("*.dds")))
            assert made == COUNT and not list((tmp / "leer").rglob("*.jpg"))
    finally:
        server.close()
    factor = took["0.14.1"] / took["jetzt"]
    print(f"{out.tell() / 1000:.0f} kB je Bildkachel, {ortho_encode.workers()} Rechenprozesse, {os.cpu_count()} Kerne")
    print(f"Faktor {factor:.1f}, Ziel {TARGET:.0f}: {'erreicht' if factor >= TARGET else 'VERFEHLT'}")
    return 0 if factor >= TARGET else 1


if __name__ == "__main__":              # Rechenprozesse laden dieses Modul noch einmal
    sys.exit(main())
