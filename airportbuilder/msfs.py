"""MSFS-Szenerien (2020/2024, Community-Pakete) für X-Plane 12 umwandeln.

Gelesen werden die kompilierten BGL-Dateien eines Pakets:
* Abschnitt 0x2B (ModelData): eigene 3D-Modelle, als glTF-Binärdaten (GLB) eingebettet.
* Abschnitt 0x25 (SceneryObject): Platzierungen (Position, Kurs, Maßstab, Modell-GUID).

Eigene Modelle werden zu X-Plane-OBJ8-Dateien, ihre DDS-Texturen zu PNG. Platzierungen von
MSFS-Bibliotheksobjekten (Modelle, die nur im MSFS selbst liegen) lassen sich nicht übertragen
und werden nur gezählt. Verschlüsselte Marketplace-Pakete lassen sich nicht lesen.

FSX-Szenerien haben denselben BGL-Aufbau, ihre Modelle (RIFF/MDLX) liest ``fsx.py``.

Koordinaten: MSFS-Modelle sind linkshändig (x Osten, y oben, z Norden), X-Plane-OBJ ist
rechtshändig (x Osten, y oben, z Süden). Umgerechnet wird mit z -> -z.
"""

from __future__ import annotations

import io
import json
import math
import re
import shutil
import struct
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterator

from .geo import LonLat, distance_m, offset_point, signed_area_m2

Log = Callable[[str], None]

SECTION_MODELS = 0x2B
SECTION_OBJECTS = 0x25
SECTION_AIRPORT = 0x03
REC_LIBRARY_OBJECT = 0x0B


# ------------------------------------------------------------------ BGL

def _subsections(d: bytes, cut: list[int] | None = None) -> Iterator[tuple[int, int, int, int]]:
    """(Abschnittstyp, Anzahl Einträge, Datenoffset, Datengröße) aller Unterabschnitte.

    In cut landen Stellen, an denen die Datei vor ihrem angekündigten Ende aufhört."""
    cut = [] if cut is None else cut
    if len(d) < 0x38:
        cut.append(len(d))
        return
    if struct.unpack_from("<I", d, 0)[0] != 0x19920201:
        return
    n = struct.unpack_from("<I", d, 0x14)[0]
    for i in range(n):
        if 0x38 + 20 * (i + 1) > len(d):
            cut.append(len(d))
            return
        typ, _, cnt, off, tot = struct.unpack_from("<IIIII", d, 0x38 + 20 * i)
        if cnt == 0:
            continue
        esz = tot // cnt
        if off + tot > len(d):
            cut.append(off)
            continue
        if esz not in (16, 20):
            continue
        for k in range(cnt):
            v = struct.unpack_from("<%dI" % (esz // 4), d, off + esz * k)
            if v[-2] + v[-1] > len(d):
                cut.append(v[-2])
            yield typ, v[-3], v[-2], v[-1]


@dataclass
class MsfsModel:
    guid: str
    name: str
    glb: bytes
    source: str
    mdl: bytes = b""           # FSX-Modell (MDLX), dann ist glb leer


@dataclass
class MsfsPlacement:
    guid: str
    lat: float
    lon: float
    alt_m: float
    heading: float
    scale: float
    source: str


@dataclass
class MsfsPackage:
    title: str = ""
    models: dict[str, MsfsModel] = field(default_factory=dict)
    placements: list[MsfsPlacement] = field(default_factory=list)
    textures: dict[str, bytes] = field(default_factory=dict)   # Dateiname (klein) -> Inhalt
    other_records: int = 0
    has_airport: bool = False
    encrypted: int = 0
    old_models: dict[str, str] = field(default_factory=dict)   # GUID -> Name (FS2004 und älter)
    old_files: list[str] = field(default_factory=list)         # BGL-Dateien im Aufbau bis FS2002
    damaged: list[str] = field(default_factory=list)           # abgeschnittene BGL-Dateien
    manifest: bool = False                                     # manifest.json gibt es nur bei MSFS

    @property
    def simulator(self) -> str:
        if any(m.mdl for m in self.models.values()) or not (self.models or self.manifest):
            return "FSX"
        return "MSFS"


def _parse_model_blob(blob: bytes) -> tuple[str, bytes | None]:
    name = ""
    gx = blob.find(b"GXML")
    if gx >= 0:
        size = struct.unpack_from("<I", blob, gx + 4)[0]
        m = re.search(rb'name="([^"]+)"', blob[gx + 8: gx + 8 + size])
        if m:
            name = m.group(1).decode("utf-8", "replace")
    g = blob.find(b"GLB\x00")
    if g < 0:
        return name, None
    size = struct.unpack_from("<I", blob, g + 4)[0]
    glb = blob[g + 8: g + 8 + size]
    return name, glb if glb[:4] == b"glTF" else None


def parse_bgl(d: bytes, source: str, pkg: MsfsPackage) -> None:
    from . import fsx

    cut: list[int] = []
    for typ, cnt, doff, dsz in _subsections(d, cut):
        if typ == SECTION_MODELS:
            for k in range(cnt):
                p = doff + 24 * k
                if p + 24 > len(d):
                    cut.append(p)
                    break
                guid = str(uuid.UUID(bytes_le=d[p:p + 16]))
                mo, ms = struct.unpack_from("<II", d, p + 16)
                blob = d[doff + mo: doff + mo + ms]
                if len(blob) < ms:
                    cut.append(doff + mo)
                if fsx.is_mdlx(blob):
                    pkg.models[guid] = MsfsModel(guid, fsx.model_name(blob) or Path(source).stem, b"",
                                                 source, mdl=blob)
                    continue
                if fsx.is_old_model(blob):
                    pkg.old_models[guid] = Path(source).stem
                    continue
                name, glb = _parse_model_blob(blob)
                if glb:
                    pkg.models[guid] = MsfsModel(guid, name or Path(source).stem, glb, source)
        elif typ == SECTION_OBJECTS:
            p, end = doff, min(doff + dsz, len(d))
            while p + 4 <= end:
                rid, rsz = struct.unpack_from("<HH", d, p)
                if rsz < 4:
                    break
                if p + rsz > end:
                    cut.append(p)
                    break
                rec = d[p:p + rsz]
                if rid == REC_LIBRARY_OBJECT and rsz >= 60:
                    lo, la, alt, _flags, _pitch, _bank, hdg = struct.unpack_from("<IIiHHHH", rec, 4)
                    guid = str(uuid.UUID(bytes_le=rec[44:60]))
                    scale = struct.unpack_from("<f", rec, 60)[0] if rsz >= 64 else 1.0
                    if not (0.01 < scale < 100):
                        scale = 1.0
                    pkg.placements.append(MsfsPlacement(
                        guid, 90.0 - la * 180.0 / 2 ** 29, lo * 360.0 / (3 * 2 ** 28) - 180.0,
                        alt / 1000.0, hdg * 360.0 / 65536.0, scale, source))
                else:
                    pkg.other_records += 1
                p += rsz
        elif typ == SECTION_AIRPORT:
            pkg.has_airport = True
    if cut:
        pkg.damaged.append(source)


def _iter_files(path: Path) -> Iterator[tuple[str, Callable[[], bytes]]]:
    if path.is_file() and zipfile.is_zipfile(path):
        z = zipfile.ZipFile(path)
        for info in z.infolist():
            if not info.is_dir():
                yield info.filename, (lambda i=info: z.read(i))
    else:
        for f in sorted(path.rglob("*")):
            if f.is_file():
                yield str(f.relative_to(path)), f.read_bytes


def read_package(path: str | Path) -> MsfsPackage:
    """MSFS-Paket oder FSX-Szenerie (Ordner oder ZIP) einlesen."""
    from . import fsx

    path = Path(path)
    pkg = MsfsPackage(title=path.stem)
    for name, read in _iter_files(path):
        low = name.lower().replace("\\", "/")
        base = low.rsplit("/", 1)[-1]
        if base == "manifest.json":
            pkg.manifest = True
            try:
                pkg.title = json.loads(read()).get("title") or pkg.title
            except (ValueError, AttributeError):
                pass
        elif low.endswith(".bgl"):
            data = read()
            if data[:4] != struct.pack("<I", 0x19920201):
                if fsx.is_old_bgl(data):
                    pkg.old_files.append(name)
                else:
                    pkg.encrypted += 1
                continue
            parse_bgl(data, name, pkg)
        elif low.endswith((".dds", ".png", ".jpg", ".bmp")):
            if "/texture" in "/" + low:
                pkg.textures.setdefault(base, read())
    return pkg


# ------------------------------------------------------------------ glTF

_CT = {5126: ("f", 4), 5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2), 5125: ("I", 4)}
_NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def _load_glb(glb: bytes) -> tuple[dict, bytes]:
    jl = struct.unpack_from("<I", glb, 12)[0]
    js = json.loads(glb[20:20 + jl].rstrip(b" \x00"))
    p = 20 + jl
    binb = b""
    if p + 8 <= len(glb):
        bl = struct.unpack_from("<I", glb, p)[0]
        binb = glb[p + 8: p + 8 + bl]
    return js, binb


def _accessor(js: dict, binb: bytes, i: int, half: bool = False) -> list[tuple]:
    a = js["accessors"][i]
    bv = js["bufferViews"][a["bufferView"]]
    fmt, sz = _CT[a["componentType"]]
    n = _NC[a["type"]]
    if half and a["componentType"] == 5122:
        fmt = "e"   # ASOBO_asset_optimized: Texturkoordinaten als 16-Bit-Gleitkomma
    stride = bv.get("byteStride") or sz * n
    off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    f = struct.Struct("<%d%s" % (n, fmt))
    return [f.unpack_from(binb, off + k * stride) for k in range(a["count"])]


def _mat_mul(a: list[float], b: list[float]) -> list[float]:
    return [sum(a[r + 4 * k] * b[k + 4 * c] for k in range(4)) for c in range(4) for r in range(4)]


def _node_matrix(node: dict) -> list[float]:
    if "matrix" in node:
        return list(node["matrix"])
    tx, ty, tz = node.get("translation", [0, 0, 0])
    qx, qy, qz, qw = node.get("rotation", [0, 0, 0, 1])
    sx, sy, sz = node.get("scale", [1, 1, 1])
    r = [1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy + qz * qw), 2 * (qx * qz - qy * qw),
         2 * (qx * qy - qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz + qx * qw),
         2 * (qx * qz + qy * qw), 2 * (qy * qz - qx * qw), 1 - 2 * (qx * qx + qy * qy)]
    return [r[0] * sx, r[1] * sx, r[2] * sx, 0, r[3] * sy, r[4] * sy, r[5] * sy, 0,
            r[6] * sz, r[7] * sz, r[8] * sz, 0, tx, ty, tz, 1]


def _apply_dir(m: list[float], p: tuple) -> tuple[float, float, float]:
    x, y, z = p[0], p[1], p[2]
    v = (m[0] * x + m[4] * y + m[8] * z, m[1] * x + m[5] * y + m[9] * z, m[2] * x + m[6] * y + m[10] * z)
    ln = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2) or 1.0
    return v[0] / ln, v[1] / ln, v[2] / ln


def _apply(m: list[float], p: tuple) -> tuple[float, float, float]:
    x, y, z = p[0], p[1], p[2]
    return (m[0] * x + m[4] * y + m[8] * z + m[12], m[1] * x + m[5] * y + m[9] * z + m[13],
            m[2] * x + m[6] * y + m[10] * z + m[14])


@dataclass
class MeshPart:
    texture: str | None        # Dateiname der Grundtextur im Paket
    lit: str | None            # Leuchttextur (emissive)
    blend: bool
    tris: list[tuple[tuple, tuple, tuple]]  # je Dreieck 3 Ecken (x, y, z, u, v[, nx, ny, nz]) im MSFS-System
    normal_tex: str | None = None   # Normal-Map
    mr_tex: str | None = None       # Metal/Rough-Map (glTF: G = rau, B = metallisch)
    metallic: float = 0.0
    roughness: float = 0.7
    opaque: bool = False       # Alphakanal hat nichts mit Durchsicht zu tun (FSX: Glanz)
    fsx: bool = False          # aus einem FSX-Modell


def glb_parts(glb: bytes) -> list[MeshPart]:
    js, binb = _load_glb(glb)
    half = "ASOBO_asset_optimized" in (js.get("extensionsUsed") or [])
    images = js.get("images", [])
    textures = js.get("textures", [])

    def tex_name(ref: dict | None) -> str | None:
        if not ref:
            return None
        t = textures[ref["index"]]
        src = t.get("source")
        if src is None:
            src = (t.get("extensions") or {}).get("MSFT_texture_dds", {}).get("source")
        if src is None or src >= len(images):
            return None
        return Path(images[src].get("uri", "")).name or None

    parts: dict[tuple, MeshPart] = {}
    nodes = js.get("nodes", [])
    scene = js.get("scenes", [{}])[js.get("scene", 0)] if js.get("scenes") else {}
    roots = scene.get("nodes") or [i for i in range(len(nodes))
                                    if not any(i in n.get("children", []) for n in nodes)]
    ident = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]

    def visit(i: int, parent: list[float]) -> None:
        node = nodes[i]
        m = _mat_mul(parent, _node_matrix(node))
        if "mesh" in node:
            for prim in js["meshes"][node["mesh"]].get("primitives", []):
                if prim.get("mode", 4) != 4 or "POSITION" not in prim.get("attributes", {}):
                    continue
                pos = [_apply(m, p) for p in _accessor(js, binb, prim["attributes"]["POSITION"])]
                n_i = prim["attributes"].get("NORMAL")
                try:
                    nrm = [_apply_dir(m, n) for n in _accessor(js, binb, n_i)] if n_i is not None else None
                except (KeyError, struct.error):
                    nrm = None
                if nrm is not None and len(nrm) != len(pos):
                    nrm = None
                uv_i = prim["attributes"].get("TEXCOORD_0")
                uvs = _accessor(js, binb, uv_i, half) if uv_i is not None else [(0.0, 0.0)] * len(pos)
                idx = ([v[0] for v in _accessor(js, binb, prim["indices"])] if "indices" in prim
                       else list(range(len(pos))))
                mat = js.get("materials", [])[prim["material"]] if "material" in prim else {}
                pbr = mat.get("pbrMetallicRoughness", {})
                # glTF-Standard für metallicFactor ist 1; ohne Angabe ist das bei Gebäuden falsch
                metal = float(pbr["metallicFactor"]) if "metallicFactor" in pbr else 0.0
                rough = float(pbr.get("roughnessFactor", 0.7 if "metallicFactor" not in pbr else 1.0))
                key = (tex_name(pbr.get("baseColorTexture")), tex_name(mat.get("emissiveTexture")),
                       mat.get("alphaMode") == "BLEND", tex_name(mat.get("normalTexture")),
                       tex_name(pbr.get("metallicRoughnessTexture")), round(metal, 2), round(rough, 2))
                part = parts.setdefault(key, MeshPart(key[0], key[1], key[2], [], key[3], key[4], key[5], key[6]))
                for t in range(0, len(idx) - 2, 3):
                    if nrm is not None:
                        tri = tuple((*pos[j], float(uvs[j][0]), float(uvs[j][1]), *nrm[j]) for j in idx[t:t + 3])
                    else:
                        tri = tuple((*pos[j], float(uvs[j][0]), float(uvs[j][1])) for j in idx[t:t + 3])
                    part.tris.append(tri)
        for c in node.get("children", []):
            visit(c, m)

    for r in roots:
        visit(r, ident)
    return [p for p in parts.values() if p.tris]


def fix_up_axis(parts: list[MeshPart]) -> bool:
    """Modelle, die mit Z-oben statt Y-oben umgewandelt wurden (z. B. alte FSX-Modelle über
    ModelConverterX), aufrichten. Erkennung: In Y-oben-Lesart läge ein großer Teil des Modells
    unter dem Boden (y < 0), während die z-Ausdehnung bei 0 endet. Dann so drehen, dass -z nach
    oben zeigt und die bisher nach oben zeigende Seite (+y, die Hauptfassade) nach vorn (-z):
    (x, y, z) -> (-x, -z, -y), eine echte Drehung (Determinante +1, Dreiecke behalten ihre
    Umlaufrichtung). Danach auf den Boden stellen. Liefert True, wenn gedreht wurde."""
    pts = [v for p in parts for t in p.tris for v in t]
    if not pts:
        return False
    ymin, ymax = min(v[1] for v in pts), max(v[1] for v in pts)
    zmin, zmax = min(v[2] for v in pts), max(v[2] for v in pts)
    if not (ymin < -0.5 and ymin < -0.15 * (ymax - ymin) and zmax - zmin > 0.3):
        return False
    lift = max(0.0, zmax)          # nach dem Drehen liegt der tiefste Punkt bei y = -zmax

    def rot(v: tuple) -> tuple:
        out = (-v[0], -v[2] + lift, -v[1], v[3], v[4])
        if len(v) >= 8:
            out += (-v[5], -v[7], -v[6])
        return out
    for p in parts:
        p.tris = [tuple(rot(v) for v in t) for t in p.tris]
    return True


# ------------------------------------------------------------------ X-Plane-Ausgabe

def texture_png_name(name: str) -> str:
    stem = re.sub(r"(\.(png|jpg|jpeg|tga|bmp))?\.dds$", "", name, flags=re.I)
    stem = re.sub(r"\.(png|jpg|jpeg|bmp)$", "", stem, flags=re.I)
    return re.sub(r"[^A-Za-z0-9_.-]", "_", stem).lower() + ".png"


def find_texture(pkg: MsfsPackage, name: str | None) -> bytes | None:
    """Textur nach Name. FSX-Modelle nennen oft eine .bmp, obwohl eine .dds beiliegt (und umgekehrt)."""
    if not name:
        return None
    low = name.lower()
    stem = re.sub(r"\.(bmp|dds|png|jpg|tga)$", "", low)
    for candidate in (low, stem + ".dds", stem + ".bmp", stem + ".png"):
        if candidate in pkg.textures:
            return pkg.textures[candidate]
    return None


def convert_texture(data: bytes, out: Path) -> bool:
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        im.load()
        im.convert("RGBA").save(out)
        return True
    except Exception:  # noqa: BLE001 - unbekanntes DDS-Format (z. B. BC7 bei altem Pillow)
        return False


def _xp(v: tuple, s: float) -> tuple[float, float, float]:
    return v[0] * s, v[1] * s, -v[2] * s


def obj8_text(part: MeshPart, scale: float, tex: str | None, lit: str | None,
              normal: str | None = None) -> str:
    """X-Plane-OBJ8. Normalen aus dem Modell (glatt), sonst flach; beidseitig sichtbar.

    Mit Normal-Map im XP12-Materialformat (NORMAL_METALNESS, GLOBAL_specular 1)."""
    verts: list[str] = []
    all_pts = [_xp(v, scale) for tri in part.tris for v in tri]
    cx = sum(p[0] for p in all_pts) / len(all_pts)
    cy = sum(p[1] for p in all_pts) / len(all_pts)
    cz = sum(p[2] for p in all_pts) / len(all_pts)
    for tri in part.tris:
        a, b, c = (_xp(v, scale) for v in tri)
        e1 = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        e2 = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
        n = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0])
        ln = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2)
        if ln < 1e-9:
            continue
        n = (n[0] / ln, n[1] / ln, n[2] / ln)
        mid = ((a[0] + b[0] + c[0]) / 3 - cx, (a[1] + b[1] + c[1]) / 3 - cy, (a[2] + b[2] + c[2]) / 3 - cz)
        # Normale nach außen (vom Modellmittelpunkt weg); Dächer/Böden nach Höhe
        if abs(n[1]) < 0.7 and n[0] * mid[0] + n[2] * mid[2] < 0:
            n = (-n[0], -n[1], -n[2])
        elif abs(n[1]) >= 0.7 and (n[1] > 0) != (mid[1] >= 0):
            n = (-n[0], -n[1], -n[2])
        for (x, y, z), src in zip((a, b, c), tri):
            vn = (src[5], src[6], -src[7]) if len(src) >= 8 else n
            verts.append(f"VT {x:.3f} {y:.3f} {z:.3f} {vn[0]:.3f} {vn[1]:.3f} {vn[2]:.3f} "
                         f"{src[3]:.5f} {1.0 - src[4]:.5f}")
    lines = ["I", "800", "OBJ", ""]
    if tex:
        lines.append(f"TEXTURE {tex}")
    if lit:
        lines.append(f"TEXTURE_LIT {lit}")
    if tex and normal:
        lines.append(f"TEXTURE_NORMAL {normal}")
        lines.append("NORMAL_METALNESS")
        lines.append("GLOBAL_specular 1.0")
    lines.append(f"POINT_COUNTS {len(verts)} 0 0 {len(verts)}")
    lines.append("")
    lines += verts
    idx = list(range(len(verts)))
    full = len(idx) - len(idx) % 10
    for k in range(0, full, 10):
        lines.append("IDX10 " + " ".join(map(str, idx[k:k + 10])))
    lines += [f"IDX {i}" for i in idx[full:]]
    lines.append("")
    lines.append("ATTR_no_cull")
    if not part.blend:
        lines.append("ATTR_no_blend 0" if part.opaque else "ATTR_no_blend 0.5")
    lines.append(f"TRIS 0 {len(verts)}")
    return "\n".join(lines) + "\n"


def footprint(parts: list[MeshPart], scale: float) -> tuple[list[tuple[float, float]], float]:
    """Konvexe Hülle von oben (x Osten, y Norden in Metern, unrotiert) und Höhe."""
    pts = sorted({(round(v[0] * scale, 2), round(v[2] * scale, 2)) for p in parts for t in p.tris for v in t})
    height = max((v[1] * scale for p in parts for t in p.tris for v in t), default=0.0)
    if len(pts) < 3:
        return pts, height

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1], height


@dataclass
class ImportedObject:
    """Eine umgewandelte Platzierung, fertig für die DSF."""
    objs: list[str]               # Pfade relativ zum Szenerieordner
    name: str
    lon: float
    lat: float
    heading: float
    height_m: float
    ring: list[LonLat]            # Grundfläche von oben (für Karte und Ersetzen)
    building: bool                # groß genug, um ein erzeugtes Gebäude zu ersetzen

    @property
    def area_m2(self) -> float:
        return abs(signed_area_m2(self.ring)) if len(self.ring) >= 3 else 0.0


def _rotate_ring(local: list[tuple[float, float]], lon: float, lat: float, heading: float) -> list[LonLat]:
    h = math.radians(heading)
    c, s = math.cos(h), math.sin(h)
    # Kurs im Uhrzeigersinn: Modell-x (Osten) wird zu (cos h, -sin h) in Ost/Nord
    return [offset_point((lon, lat), x * c + y * s, -x * s + y * c) for x, y in local]


def _save_png(im, path: Path) -> None:
    tmp = path.with_suffix(".part")
    im.save(tmp, "PNG", optimize=False, compress_level=6)
    tmp.replace(path)


def _listed(names: list[str], limit: int = 10) -> str:
    """Namen für eine Meldung. Alle stehen in der import.json."""
    rest = len(names) - limit
    return ", ".join(names[:limit]) + (f" und {rest} weitere" if rest > 0 else "")


def _import_notes(pkg: MsfsPackage, types: dict[str, int], missing: set[str], unreadable: dict[str, str],
                  lost: int) -> list[str]:
    """Hinweise auf alles, was beim Umwandeln weggefallen ist."""
    from . import fsx

    notes = []
    if unreadable:
        notes.append(f"Nicht lesbare Modelle: {len(unreadable)} ({_listed(sorted(unreadable.values()))}). "
                     f"Fehlende Platzierungen: {lost}.")
    old = sorted({*pkg.old_models.values(), *pkg.old_files})
    if old:
        notes.append(f"{fsx.OLD_FORMAT} Ausgelassen: {_listed(old)}.")
    if missing:
        notes.append(f"Im Paket fehlende Texturen: {len(missing)} ({_listed(sorted(missing))}).")
    library = {g: n for g, n in types.items() if g not in pkg.old_models}
    if library and pkg.simulator == "FSX":
        notes.append(f"Fehlende Modelle aus der FSX-Bibliothek: {len(library)} ({_listed(sorted(library))}). "
                     f"Betroffene Platzierungen: {sum(library.values())}.")
    if pkg.damaged:
        notes.append(f"Beschädigt oder abgeschnitten: {_listed(sorted(pkg.damaged))}.")
    return notes


def convert_package(pkg: MsfsPackage, out_dir: Path, log: Log = print, enhance: bool = True) -> dict:
    """Modelle in out_dir/objects und out_dir/textures schreiben; liefert die Importbeschreibung.

    enhance: Texturen für X-Plane 12 aufbereiten (hochskalieren, Normal-/Material-Map)."""
    from . import fsx
    from .texfx import Material, render_textures

    obj_dir, tex_dir = out_dir / "objects", out_dir / "textures"
    for d in (obj_dir, tex_dir):
        if d.is_dir():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    parts_cache: dict[str, list[MeshPart]] = {}
    written: dict[tuple[str, float], list[str]] = {}
    textures_done: dict[tuple, tuple[str | None, str | None, str | None]] = {}
    objects: list[dict] = []
    library: list[dict] = []
    failed_tex: set[str] = set()
    missing_tex: set[str] = set()
    unreadable: dict[str, str] = {}                  # GUID -> Name
    lost = 0                                         # Platzierungen unlesbarer Modelle
    notes: list[str] = []
    upgraded: dict[str, tuple[int, int]] = {}
    uprighted: list[str] = []

    def textures(part: MeshPart) -> tuple[str | None, str | None, str | None]:
        """(Albedo, Leuchttextur, Normal-Map) als Pfade relativ zum OBJ."""
        if not part.texture:
            return None, None, None
        key = (part.texture, part.lit, part.normal_tex, part.mr_tex,
               round(part.metallic, 2), round(part.roughness, 2))
        if key in textures_done:
            return textures_done[key]
        get = lambda n: find_texture(pkg, n)  # noqa: E731
        data, lit_data = get(part.texture), get(part.lit)
        missing_tex.update(n for n, d in ((part.texture, data), (part.lit, lit_data)) if n and d is None)
        if data is None:
            failed_tex.add(part.texture)
            textures_done[key] = (None, None, None)
            return textures_done[key]
        if part.fsx and lit_data is not None:
            try:
                lit_data = fsx.upright_texture(lit_data)
            except Exception as e:  # noqa: BLE001 - Leuchttextur weglassen, Farbe behalten
                log(f"Textur {part.lit} nicht lesbar: {e}")
                failed_tex.add(part.lit)
                lit_data = None
        try:
            if part.fsx:
                data = fsx.upright_texture(data)
            r = render_textures(data, Material(part.metallic, part.roughness), get(part.normal_tex),
                                get(part.mr_tex), lit_data, enhance=enhance)
        except Exception as e:  # noqa: BLE001 - z. B. BC7 bei altem Pillow
            log(f"Textur {part.texture} nicht lesbar: {e}")
            failed_tex.add(part.texture)
            textures_done[key] = (None, None, None)
            return textures_done[key]
        base = texture_png_name(part.texture)[:-4]
        # gleiche Albedo nur einmal schreiben; Normal-Map hängt vom Material ab
        alb = f"{base}.png"
        if not (tex_dir / alb).is_file():
            _save_png(r["albedo"], tex_dir / alb)
        if r["px"] > r["src_px"]:
            upgraded[part.texture] = (r["src_px"], r["px"])
        nml = lit = None
        if r["normal"] is not None:
            suffix = "" if (part.metallic, part.roughness) == (0.0, 0.7) and not part.normal_tex else \
                f"_{int(part.metallic * 100)}_{int(part.roughness * 100)}"
            nml = f"{base}{suffix}_nml.png"
            if not (tex_dir / nml).is_file():
                _save_png(r["normal"], tex_dir / nml)
        if r["lit"] is not None:
            lit = f"{texture_png_name(part.lit)[:-4]}.png"
            if not (tex_dir / lit).is_file():
                _save_png(r["lit"], tex_dir / lit)
        textures_done[key] = (f"../textures/{alb}", f"../textures/{lit}" if lit else None,
                              f"../textures/{nml}" if nml else None)
        return textures_done[key]

    # Ausreißer (z. B. vergessene Beispielobjekte am anderen Ende der Welt) weglassen
    lats = sorted(p.lat for p in pkg.placements)
    lons = sorted(p.lon for p in pkg.placements)
    mid = (lons[len(lons) // 2], lats[len(lats) // 2]) if lats else (0.0, 0.0)
    far = 0
    for pl in pkg.placements:
        if distance_m(mid, (pl.lon, pl.lat)) > 30_000:
            far += 1
            continue
        model = pkg.models.get(pl.guid)
        if model is None:
            library.append({"guid": pl.guid, "lon": pl.lon, "lat": pl.lat, "heading": round(pl.heading, 2),
                            "scale": round(pl.scale, 3), "alt_m": round(pl.alt_m, 2)})
            continue
        if pl.guid not in parts_cache:
            hints: list[str] = []
            try:
                if model.mdl:
                    parts_cache[pl.guid], hints = fsx.parts(model.mdl)
                else:
                    parts_cache[pl.guid] = glb_parts(model.glb)
            except (KeyError, IndexError, ValueError, struct.error) as e:
                log(f"Modell {model.name} nicht lesbar: {e}")
                parts_cache[pl.guid] = []
                unreadable[pl.guid] = model.name
            notes += [f"Modell {model.name}: {h}" for h in hints]
            if parts_cache[pl.guid] and not model.mdl and fix_up_axis(parts_cache[pl.guid]):
                uprighted.append(model.name)
                log(f"Modell {model.name} lag auf der Seite (Z-oben) und wurde aufgerichtet.")
        parts = parts_cache[pl.guid]
        if not parts:
            lost += 1
            continue
        scale = round(pl.scale, 3)
        key = (pl.guid, scale)
        if key not in written:
            safe = re.sub(r"[^A-Za-z0-9_-]", "_", model.name)[:40] or "modell"
            files = []
            for k, part in enumerate(parts):
                fname = f"{safe}_{pl.guid[:8]}_{int(scale * 100)}{'_' + str(k) if len(parts) > 1 else ''}.obj"
                alb, lit, nml = textures(part)
                (obj_dir / fname).write_text(obj8_text(part, scale, alb, lit, nml),
                                             encoding="utf-8", newline="\n")
                files.append(f"objects/{fname}")
            written[key] = files
        local, height = footprint(parts, scale)
        ring = _rotate_ring(local, pl.lon, pl.lat, pl.heading)
        obj = ImportedObject(written[key], model.name, pl.lon, pl.lat, pl.heading, round(height, 1), ring,
                             building=False)
        obj.building = obj.area_m2 >= 30 and height >= 2.5
        objects.append(asdict(obj))
    types: dict[str, int] = {}
    for item in library:
        types[item["guid"]] = types.get(item["guid"], 0) + 1
    notes += _import_notes(pkg, types, missing_tex, unreadable, lost)
    summary = {
        "title": pkg.title, "models": len(pkg.models), "placements": len(pkg.placements),
        "converted": len(objects), "library_objects_skipped": len(library),
        "library_types": len(types),
        "other_records": pkg.other_records, "encrypted_files": pkg.encrypted,
        "textures_failed": sorted(failed_tex), "has_airport": pkg.has_airport,
        "textures_upgraded": {k: list(v) for k, v in sorted(upgraded.items())},
        "enhanced": enhance, "format": 2, "far_away_skipped": far, "uprighted": uprighted,
        "simulator": pkg.simulator, "textures_missing": sorted(missing_tex),
        "models_failed": sorted(unreadable.values()), "notes": notes,
        "models_old": sorted({*pkg.old_models.values(), *pkg.old_files}), "files_damaged": sorted(pkg.damaged),
    }
    data = {"summary": summary, "objects": objects, "library": library}
    (out_dir / "import.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    if far:
        log(f"{far} Platzierungen liegen über 30 km vom Platz entfernt und wurden ausgelassen.")
    for note in notes:
        log(note)
    log(f"{pkg.simulator}-Import {pkg.title}: {len(objects)} Objekte aus {len(pkg.models)} Modellen umgewandelt, "
        f"{len(upgraded)} Texturen für X-Plane 12 aufbereitet, "
        f"{len(library)} Platzierungen von {len(types)} {pkg.simulator}-Bibliotheksobjekten zum Zuordnen.")
    return data


def import_msfs(source: str | Path, out_dir: Path, log: Log = print, enhance: bool = True) -> dict:
    from . import fsx

    pkg = read_package(source)
    # Alte BGL-Dateien ohne Modelle (z. B. Ausschlüsse) liegen auch in FSX-Paketen und stören nicht
    if not pkg.models and (pkg.old_models or (pkg.old_files and not pkg.placements)):
        raise ValueError(fsx.OLD_FORMAT)
    if not pkg.models and pkg.encrypted:
        raise ValueError("Das Paket ist verschlüsselt (Marketplace) und kann nicht gelesen werden.")
    if not pkg.placements and pkg.damaged:
        raise ValueError(f"Beschädigt oder abgeschnitten: {_listed(sorted(pkg.damaged))}. "
                         "Es sind keine Objektplatzierungen lesbar.")
    if not pkg.placements:
        raise ValueError("Keine Objektplatzierungen in den BGL-Dateien gefunden.")
    out_dir.mkdir(parents=True, exist_ok=True)
    data = convert_package(pkg, out_dir, log, enhance)
    data["summary"]["source"] = str(source)
    (out_dir / "import.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return data
