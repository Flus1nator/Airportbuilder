"""Bilderkennung für „Gebäude aus Fotos“: Was ist im Foto Himmel, Gebäude, Boden oder Hindernis?

Das kleine Netz (MobileNetV2 + C1, trainiert auf ADE20K durch das MIT CSAIL, BSD-Lizenz in data/) liegt dem
Programm bei und rechnet mit OpenCV auf dem eigenen Rechner. Es wird nichts ins Internet geschickt."""

from __future__ import annotations

import functools
from pathlib import Path

import cv2
import numpy as np

DATA = Path(__file__).resolve().parent / "data"
MODEL = DATA / "ade20k_mobilenetv2.onnx"
UNKNOWN, SKY, BUILDING, GROUND = 0, 1, 2, 3
_MEAN, _STD = np.array([.485, .456, .406], np.float32), np.array([.229, .224, .225], np.float32)
_BUILDING = ("building", "house", "wall", "tower", "windowpane", "door", "signboard", "skyscraper", "hovel", "booth",
             "base", "bridge", "ship", "awning", "screen door", "blind", "column")
_GROUND = ("road", "grass", "earth", "sidewalk", "floor", "field", "runway", "path", "dirt track", "sand", "land")
# verdeckt die Wand und gehört nicht auf ihre Textur
_BLOCKING = ("person", "car", "bus", "truck", "van", "airplane", "tree", "plant", "fence", "minibike", "bicycle",
             "bannister", "streetlight", "flag", "palm", "flower", "bench", "pole", "boat", "pot", "sky", "grass",
             "road", "earth", "sidewalk", "animal", "traffic light")


@functools.lru_cache(maxsize=1)
def _names() -> list[str]:
    return (DATA / "ade20k_classes.txt").read_text(encoding="utf-8").split("\n")[:150]


@functools.lru_cache(maxsize=1)
def _net():
    # aus dem Speicher laden: OpenCV kommt unter Windows nicht mit Umlauten im Programmpfad zurecht
    return cv2.dnn.readNetFromONNX(np.frombuffer(MODEL.read_bytes(), np.uint8))


def read(path: str | Path) -> np.ndarray:
    """Bild als BGR (cv2.imread scheitert unter Windows an Umlauten im Pfad)."""
    im = cv2.imdecode(np.frombuffer(Path(path).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if im is None:
        raise ValueError("Ein Foto lässt sich nicht lesen.")
    return im


def shrink(im: np.ndarray, longest: int) -> np.ndarray:
    k = longest / max(im.shape[:2])
    return im if k >= 1 else cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)


def classes(im: np.ndarray, longest: int = 1024) -> np.ndarray:
    """Klassennummer je Bildpunkt, in halber Netzgröße."""
    h, w = im.shape[:2]
    k = longest / max(h, w)
    nw, nh = (max(64, round(v * k / 32) * 32) for v in (w, h))
    x = (cv2.resize(im, (nw, nh), interpolation=cv2.INTER_AREA)[:, :, ::-1].astype(np.float32) / 255 - _MEAN) / _STD
    net = _net()
    net.setInput(x.transpose(2, 0, 1)[None].astype(np.float32))
    y = net.forward()[0]
    return np.stack([cv2.resize(c, (nw // 2, nh // 2)) for c in y]).argmax(0).astype(np.uint8)


def _isin(lab: np.ndarray, names: tuple[str, ...]) -> np.ndarray:
    return np.isin(lab, [i for i, n in enumerate(_names()) if n in names])


def groups(lab: np.ndarray) -> np.ndarray:
    g = np.zeros(lab.shape, np.uint8)
    for value, names in ((SKY, ("sky",)), (BUILDING, _BUILDING), (GROUND, _GROUND)):
        g[_isin(lab, names)] = value
    return g


def blocking(lab: np.ndarray) -> np.ndarray:
    return _isin(lab, _BLOCKING)


def railing(lab: np.ndarray) -> np.ndarray:
    return _isin(lab, ("railing", "bannister"))
