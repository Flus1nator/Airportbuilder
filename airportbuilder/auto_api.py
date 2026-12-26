"""„Gebäude aus Fotos“ ohne Handarbeit: Fotos und Grundriss hinein, fertige Vorlage heraus.

Die Rechnung läuft im Hintergrund auf mehreren Prozessorkernen (autofit.py, autobake.py). Die Oberfläche fragt den
Stand ab. Das Ergebnis ist eine gewöhnliche Vorlage, die sich im Editor weiterbearbeiten lässt."""

from __future__ import annotations

import copy
import io
import math
import multiprocessing
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from typing import TYPE_CHECKING

from . import photomodel

if TYPE_CHECKING:
    from .server import AppState

MAX_PHOTOS = 12


class Cancelled(Exception):
    pass


class Job:
    """Ein Lauf; nur einer gleichzeitig."""

    def __init__(self) -> None:
        self.step, self.share, self.error, self.done = "Vorbereiten", 0.0, "", False
        self.stop = threading.Event()
        self.started = time.time()
        self.result: dict | None = None
        self.fit: dict | None = None            # Form und Kameras, für eine neue Auswahl der Fotos
        self.pool: ProcessPoolExecutor | None = None

    @property
    def finished(self) -> bool:
        """Wie bei den anderen Läufen, damit man alle gleich abfragen kann."""
        return self.done

    def at(self, step: str, share: float) -> None:
        if self.stop.is_set():
            raise Cancelled
        self.step, self.share = step, round(share, 3)

    def run(self, tasks: list[tuple], step: str, lo: float, hi: float) -> list:
        """Aufgaben (Funktion, Argumente …) verteilen und auf alle warten."""
        self.at(step, lo)
        if self.pool is None:
            out = []
            for i, (fn, *args) in enumerate(tasks):
                out.append(fn(*args))
                self.at(step, lo + (hi - lo) * (i + 1) / len(tasks))
            return out
        todo = futures = [self.pool.submit(fn, *args) for fn, *args in tasks]
        while todo:
            finished, todo = wait(todo, timeout=.5, return_when=FIRST_COMPLETED)
            for f in finished:
                f.result()
            self.at(step, lo + (hi - lo) * (1 - len(todo) / max(1, len(futures))))
        return [f.result() for f in futures]

    def close(self) -> None:
        pool, self.pool = self.pool, None
        if pool is not None:
            workers = list((getattr(pool, "_processes", None) or {}).values())
            pool.shutdown(wait=False, cancel_futures=True)
            for p in workers:
                if self.stop.is_set():
                    p.terminate()


def _start_worker() -> None:
    import cv2
    cv2.setNumThreads(1)


def _pool() -> ProcessPoolExecutor | None:
    n = min(8, max(1, (os.cpu_count() or 2) - 1))
    if n < 2 or os.environ.get("AIRPORTBUILDER_SERIAL"):
        return None
    # „spawn“ überall: fork verträgt sich nicht mit dem laufenden Webserver
    return ProcessPoolExecutor(n, multiprocessing.get_context("spawn"), _start_worker)


def tower_candidate(bodies: list[dict]) -> str | None:
    """Baukörper, der eine Kanzel tragen könnte: schlank und deutlich höher als breit genug für einen Tower."""
    best = None
    for b in bodies:
        pts = photomodel.footprint(b)
        wd = min(max(p[i] for p in pts) - min(p[i] for p in pts) for i in (0, 1))
        if b["h"] >= 8 and 3 <= wd <= 15 and b["h"] > .8 * wd and (best is None or b["h"] > best["h"]):
            best = b
    return best["id"] if best else None


# ------------------------------------------------------------------ Ablauf

def _fit(job: Job, photos: list[dict], bodies: list[dict], sure_roof: bool) -> dict:
    """Form und Kameras aus allen Fotos."""
    from . import autofit as af
    options = af.variants(bodies, tower_candidate(bodies), sure_roof)
    n = len(photos)

    def first(p: dict, v: tuple) -> tuple:
        return af.job_first, p["path"], p["focal"], *v

    text = "Kamerastandorte suchen"
    total = n + min(2, n) * (len(options) - 1)
    a = .05 + .5 * n / total
    base = job.run([first(p, options[0]) for p in photos], text, .05, a)
    lead = sorted(range(n), key=lambda i: base[i][0])[:2]           # die zwei deutlichsten Fotos entscheiden über die Form
    more = job.run([first(photos[i], v) for v in options[1:] for i in lead], "Form vergleichen", a, .55)
    rows = [[base[i] for i in lead]] + [more[k:k + len(lead)] for k in range(0, len(more), len(lead))]
    # eine Kanzel nur, wenn sie die Fotos wirklich besser erklärt
    score = [sum(r[0] for r in row) / len(row) + (.01 if v[1] else 0) for row, v in zip(rows, options)]
    k = min(range(len(options)), key=lambda i: score[i])
    v, row = options[k], rows[k]
    j = min(range(len(lead)), key=lambda i: row[i][0])
    cost, vec = job.run([(af.job_refine, photos[lead[j]]["path"], photos[lead[j]]["focal"], *v, row[j][1])],
                        "Form anpassen", .55, .62)[0]
    shape = af.Shape(*v)
    x = vec[7:]
    poses: list[list] = [[] for _ in photos]
    poses[lead[j]] = [(cost, vec[:7])]
    rest = [i for i in range(n) if i != lead[j]]
    for i, got in zip(rest, job.run([(af.job_pose, photos[i]["path"], photos[i]["focal"], shape.build(x)) for i in rest],
                                    "Übrige Fotos einordnen", .62, .78) if rest else []):
        poses[i] = got
    good = [i for i in range(n) if poses[i][0][0] <= af.GOOD]
    if len(good) > 1:
        x = job.run([(af.job_shape, [(photos[i]["path"], photos[i]["focal"], poses[i][0][1]) for i in good], *v, x)],
                    "Maße mit allen Fotos abgleichen", .78, .83)[0]
    out = shape.build(x)
    for i, got in zip(range(n), job.run([(af.job_polish, p["path"], p["focal"], out, poses[i][0][1]) for i, p in enumerate(photos)],
                                        "Fotos genau ausrichten", .83, .88)):
        poses[i][0] = got
    return {"bodies": out, "poses": poses, "choice": [0] * n, "use": [poses[i][0][0] <= af.GOOD for i in range(n)],
            "cab": f"{v[1]}k" if v[1] else None}


def _hex(bgr) -> str:
    return "#" + "".join(f"{int(max(0, min(255, v))):02x}" for v in (bgr[2], bgr[1], bgr[0]))


def _jpg(bgr) -> tuple[bytes, tuple[int, int]]:
    from PIL import Image
    buf = io.BytesIO()
    im = Image.fromarray(bgr[:, :, ::-1])
    im.save(buf, "JPEG", quality=93, subsampling=0)
    return buf.getvalue(), im.size


def _roof_colors(st: "AppState", site: dict | None, bodies: list[dict]) -> dict[str, str]:
    """Dachfarben aus dem vorhandenen Luftbild (Ortho4XP), wenn es eines gibt."""
    if not site:
        return {}
    from PIL import Image, ImageDraw, ImageStat
    from .imagery import find_textures
    from .models import place_ring
    at, out = (float(site["lon"]), float(site["lat"])), {}
    try:
        tiles = find_textures(st.root, (at[1] - 1e-5, at[0] - 1e-5, at[1] + 1e-5, at[0] + 1e-5))
        if not tiles:
            return {}
        s, w, n, e = tiles[-1].bounds
        with Image.open(tiles[-1].path) as im:
            im = im.convert("RGB")
    except (OSError, ValueError, NotImplementedError):
        return {}
    for b in bodies:
        a = math.radians(b.get("rot") or 0)
        local = [(x * math.cos(a) + y * math.sin(a) + b["x"], y * math.cos(a) - x * math.sin(a) + b["y"])
                 for x, y in ((.8 * px, .8 * py) for px, py in photomodel.footprint(b))]
        px = [((lon - w) / (e - w) * im.width, (n - lat) / (n - s) * im.height)
              for lon, lat in place_ring(local, at, float(site["heading"]))]
        box = [int(min(p[0] for p in px)), int(min(p[1] for p in px)), int(max(p[0] for p in px)) + 1, int(max(p[1] for p in px)) + 1]
        if box[0] < 0 or box[1] < 0 or box[2] > im.width or box[3] > im.height or min(box[2] - box[0], box[3] - box[1]) < 4:
            continue
        mask = Image.new("L", (box[2] - box[0], box[3] - box[1]))
        ImageDraw.Draw(mask).polygon([(x - box[0], y - box[1]) for x, y in px], fill=255)
        mid = [ImageStat.Stat(c, mask).median[0] for c in im.crop(box).split()]
        out[b["id"]] = "#" + "".join(f"{int(v):02x}" for v in mid)
    return out


def _finish(job: Job, st: "AppState", photos: list[dict], recipe: dict, fit: dict) -> dict:
    """Texturen aus den gewählten Fotos und fertige Vorlage."""
    from . import autobake, autofit as af
    job.at("Fotos auf die Wände legen", .88)
    bodies = copy.deepcopy(fit["bodies"])
    mesh, faces = af.mesh_of(bodies), photomodel.build({"bodies": bodies})
    cams = [fit["poses"][i][fit["choice"][i]][1] for i in range(len(photos))]
    views = {p["id"]: autobake.View(p["path"], cams[i], mesh) for i, p in enumerate(photos) if fit["use"][i]}
    baked = autobake.bake(faces, views, mesh, lambda s: job.at("Fotos auf die Wände legen", .88 + .11 * s)) if views else {}
    autobake.even_light(baked)
    seen = {k: b for k, b in baked.items() if b["seen"] >= autobake.MIN_SEEN}
    by_id = {b["id"]: b for b in bodies}
    walls = [f for f in faces if f.kind == "wall"]
    for f in walls:
        bid, part = f.key.split("/")
        own = {k: b for k, b in baked.items() if k.startswith(bid + "/")}
        spec = by_id[bid]["faces"].setdefault(part, {})
        if f.key in seen:
            b = seen[f.key]
            jpg, size = _jpg(b["image"])
            pid = st.photos._write(jpg, size)["id"]
            quad = [[round(x * b["ppm"], 1), round(size[1] - y * b["ppm"], 1)] for x, y in f.quad]
            spec.update(mat="putz", color=_hex(b["color"]), items=[{"type": "photo", "photo": pid, "quad": quad}])
        elif bid == fit["cab"] and (best := [k for k in own if k in seen]):
            # Kanzeln sind rundum gleich: fehlende Seiten wie die am besten sichtbare
            spec["same"] = max(best, key=lambda k: seen[k]["seen"] * seen[k]["res"] ** .5)
        elif own:
            spec.update(mat="putz", color=_hex(max(own.values(), key=lambda b: b["color"].sum())["color"]))
    for bid, c in _roof_colors(st, recipe.get("site"), [b for b in bodies if b["id"] != fit["cab"]]).items():
        by_id[bid]["faces"].setdefault("roof", {}).update(mat="pappe", color=c)
    if fit["cab"] and autobake.has_railing(views, faces, mesh, fit["cab"]):
        by_id[fit["cab"][:-1]]["rail"] = {"h": 1.0, "out": .05}
    out = {**recipe, "bodies": bodies, "auto": True,
           "photos": [{k: p[k] for k in ("id", "w", "h", "name")} for p in photos]}
    return {"recipe": photomodel.check(out), "photos": _photo_rows(photos, fit, mesh),
            "walls": {"seen": len(seen), "all": len(walls)}, "cab": bool(fit["cab"]),
            "seconds": round(time.time() - job.started)}


def _photo_rows(photos: list[dict], fit: dict, mesh) -> list[dict]:
    from . import autofit as af
    return [{"id": p["id"], "name": p["name"], "used": fit["use"][i], "choice": fit["choice"][i], "choices": len(fit["poses"][i]),
             "fits": round(max(0., min(1., 1 - fit["poses"][i][fit["choice"][i]][0])), 2),
             "lines": af.outline(fit["poses"][i][fit["choice"][i]][1], mesh, p["w"], p["h"])} for i, p in enumerate(photos)]


def _work(st: "AppState", job: Job, photos: list[dict], recipe: dict, sure_roof: bool) -> None:
    from .server import error_text, log_error
    try:
        if job.fit is None:
            job.pool = _pool()
            job.fit = _fit(job, photos, recipe["bodies"], sure_roof)
        job.close()
        job.result = _finish(job, st, photos, recipe, job.fit)
        job.at("Fertig", 1)
    except Cancelled:
        job.error = "Abgebrochen."
    except Exception as ex:  # noqa: BLE001
        log_error("Gebäude aus Fotos")
        job.error = error_text(ex)
    finally:
        job.close()
        job.done = True


def _launch(st: "AppState", job: Job, *args) -> dict:
    st.auto = job
    job.args = args
    threading.Thread(target=_work, args=(st, job, *args), daemon=True).start()
    return {"ok": True}


# ------------------------------------------------------------------ API

def _busy(st: "AppState") -> bool:
    return st.auto is not None and not st.auto.done


def api_auto_start(st: "AppState", body: dict) -> dict:
    """recipe: Vorlage aus /api/photo_start samt gewählter Nachbargebäude; photos: Antworten von /api/photo_add."""
    if _busy(st):
        raise ValueError("Es wird schon ein Gebäude erzeugt.")
    recipe = photomodel.check(copy.deepcopy(body["recipe"]))
    photos = []
    for p in body.get("photos") or []:
        with st.photos.open(str(p["id"])) as im:
            w, h = im.size
        f = p.get("focal")
        photos.append({"id": str(p["id"]), "name": str(p.get("name") or "Foto")[:80], "w": w, "h": h,
                       "path": str(st.photos.path(str(p["id"]))), "focal": float(f) if f and .3 < float(f) < 8 else None})
    if not photos:
        raise ValueError("Bitte zuerst Fotos hinzufügen.")
    if len(photos) > MAX_PHOTOS:
        raise ValueError(f"Bitte höchstens {MAX_PHOTOS} Fotos verwenden.")
    return _launch(st, Job(), photos, recipe, bool(body.get("sure_roof")))


def api_auto_status(st: "AppState", body: dict) -> dict:
    job = st.auto
    if job is None:
        return {"done": True, "error": "Es läuft nichts.", "step": "", "share": 0, "result": None}
    return {"done": job.done, "error": job.error, "step": job.step, "share": job.share,
            "seconds": round(time.time() - job.started), "result": job.result if job.done else None}


def api_auto_cancel(st: "AppState", body: dict) -> dict:
    if st.auto is not None:
        st.auto.stop.set()
    return {"ok": True}


def api_auto_again(st: "AppState", body: dict) -> dict:
    """Texturen neu berechnen: use = {Foto: ja/nein}, choice = {Foto: Nummer des Vorschlags}."""
    old = st.auto
    if _busy(st) or old is None or old.fit is None:
        raise ValueError("Bitte das Gebäude zuerst neu erzeugen.")
    photos, recipe, sure = old.args
    job = Job()
    job.fit = copy.deepcopy(old.fit)
    for i, p in enumerate(photos):
        job.fit["use"][i] = bool((body.get("use") or {}).get(p["id"], job.fit["use"][i]))
        c = int((body.get("choice") or {}).get(p["id"], job.fit["choice"][i]))
        job.fit["choice"][i] = c % len(job.fit["poses"][i])
    if not any(job.fit["use"]):
        raise ValueError("Mindestens ein Foto muss verwendet werden.")
    return _launch(st, job, photos, recipe, sure)


ROUTES = {"/api/auto_start": api_auto_start, "/api/auto_status": api_auto_status, "/api/auto_cancel": api_auto_cancel,
          "/api/auto_again": api_auto_again}
