"""Sichtweite der 3D-Ansichten: 4 × 4 km sind ganz sichtbar, nahe Flächen flimmern nicht.

Die Netze kommen aus nachgestellten Antworten: So stehen Türme genau an den Ecken, auf jeder Grafikkarte gleich."""
import base64
import io
import json

import cv2
import numpy as np
import pytest
from PIL import Image

MAGENTA, GREEN = "#ff00ff", "#00ff00"
HALF, HIGH = 125.0, 400.0                       # Turm: halbe Kante und Höhe
EDGE = 2000.0 - HALF                            # Außenkante der Türme: 4 × 4 km


def quad(corners, normal) -> dict:
    pos = [v for c in corners for v in c]
    return {"pos": pos, "nrm": list(normal) * 4, "uv": [0, 0, 1, 0, 1, 1, 0, 1], "idx": [0, 1, 2, 0, 2, 3]}


def tower(cx: float, cz: float) -> list[dict]:
    x0, x1, z0, z1 = cx - HALF, cx + HALF, cz - HALF, cz + HALF
    return [quad([(x0, 0, z1), (x1, 0, z1), (x1, HIGH, z1), (x0, HIGH, z1)], (0, 0, 1)),
            quad([(x1, 0, z0), (x0, 0, z0), (x0, HIGH, z0), (x1, HIGH, z0)], (0, 0, -1)),
            quad([(x1, 0, z1), (x1, 0, z0), (x1, HIGH, z0), (x1, HIGH, z1)], (1, 0, 0)),
            quad([(x0, 0, z0), (x0, 0, z1), (x0, HIGH, z1), (x0, HIGH, z0)], (-1, 0, 0)),
            quad([(x0, HIGH, z1), (x1, HIGH, z1), (x1, HIGH, z0), (x0, HIGH, z0)], (0, 1, 0))]


def merged(meshes: list[dict]) -> dict:
    out = {"pos": [], "nrm": [], "uv": [], "idx": []}
    for m in meshes:
        base = len(out["pos"]) // 3
        for k in ("pos", "nrm", "uv"):
            out[k] += m[k]
        out["idx"] += [base + i for i in m["idx"]]
    return out


def answer(ui, path: str, data: dict) -> None:
    ui.page.route(f"**{path}", lambda r: r.fulfill(body=json.dumps(data), content_type="application/json"))


def builder_answer(ui, faces: list[tuple[str, dict]], size: list[float]) -> None:
    """faces: (Farbe, Netz) als Antwort auf /api/photo_scene."""
    answer(ui, "/api/photo_scene", {"problems": [], "size": size, "center": [0, 0], "faces": [
        {"key": f"test/{i}", "label": "Turm", "kind": "wall", "w": 10, "h": 10, "quad": [[0, 0], [1, 0], [1, 1], [0, 1]],
         "tex": None, "color": colour, **mesh} for i, (colour, mesh) in enumerate(faces)]})


def shot(ui, selector: str) -> np.ndarray:
    ui.idle()
    ui.page.evaluate("() => new Promise((ok) => setTimeout(() => requestAnimationFrame(() => requestAnimationFrame(ok)), 400))")
    return np.asarray(Image.open(io.BytesIO(ui.page.locator(selector).screenshot())).convert("RGB")).astype(int)


def magenta(img: np.ndarray) -> np.ndarray:
    r, g, b = img[..., 0], img[..., 1], img[..., 2]
    return (r > 80) & (r > g * 1.3) & (b > g * 1.3)


def towers_seen(img: np.ndarray) -> int:
    _, _, stats, _ = cv2.connectedComponentsWithStats(magenta(img).astype(np.uint8), 8)
    return sum(1 for s in stats[1:] if s[cv2.CC_STAT_AREA] >= 20)


def builder(ui) -> str:
    builder_answer(ui, [(MAGENTA, m) for m in tower(EDGE, -EDGE) + tower(-EDGE, EDGE)], [4000, 4000, HIGH])
    ui.manual_builder()
    ui.click("#pb-frame")
    return "#pb-3d canvas"


def landmarks(ui) -> str:
    out = io.BytesIO()
    Image.new("RGB", (4, 4), MAGENTA).save(out, "PNG")
    mesh = merged(tower(EDGE, -EDGE) + tower(-EDGE, EDGE))
    answer(ui, "/api/landmarks_mesh", {"name": "Zwei Türme", "height": HIGH, "triangles": len(mesh["idx"]) // 3, "mesh": mesh,
                                       "texture": "data:image/png;base64," + base64.b64encode(out.getvalue()).decode(),
                                       "heading": 0, "lat": 50.0, "lon": 7.0, "ortho": []})
    ui.area("landmarks")
    ui.page.evaluate("() => window.AB_landmark3d('turm')")
    ui.model_shown()
    return "#lm-canvas canvas"


def airport(ui) -> str:
    ui.open_airport("EDXX")
    buildings = [{"id": f"t{i}", "name": "Turm", "color": MAGENTA, "meshes": [{**m, "tex": None} for m in tower(x, z)], "parts": []}
                 for i, (x, z) in enumerate(((EDGE, EDGE), (-EDGE, -EDGE)))]
    answer(ui, "/api/scene", {"origin": [7.15, 50.87], "buildings": buildings, "objects": [], "base": [], "base_info": {}})
    ui.click("#btn-3d")
    ui.wait3d()
    ui.click("#v-all")
    return "#v-canvas > canvas"


@pytest.mark.timeout(150)
@pytest.mark.parametrize("view", [builder, landmarks, airport], ids=["baukasten", "landmarken", "flughafen"])
def test_far_corner_is_visible(ui, view):
    assert towers_seen(shot(ui, view(ui))) == 2


@pytest.mark.timeout(150)
def test_near_faces_do_not_flicker(ui):
    def floor(y: float) -> dict:
        return quad([(-200, y, 200), (200, y, 200), (200, y, -200), (-200, y, -200)], (0, 1, 0))

    builder_answer(ui, [(GREEN, floor(10.0)), (MAGENTA, floor(10.05))], [400, 400, 10.05])
    ui.manual_builder()
    ui.click("#pb-top")
    img = shot(ui, "#pb-3d canvas")
    h, w, _ = img.shape
    front = magenta(img)
    # neben der Mitte, dort liegen die Griffe des Baukörpers
    lost = [(fx, fy) for fx in (.40, .43, .57, .60) for fy in (.36, .42, .50, .58, .64) if not front[int(h * fy), int(w * fx)]]
    assert not lost, f"die hintere Fläche scheint durch bei {lost}"
