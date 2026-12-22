"""Modelle samt Texturen kopieren und dabei Texturen durch bearbeitete Fassungen ersetzen.

Gelesen werden die Textformate .obj, .fac und .agp. Jede Zeile, die auf eine vorhandene Datei neben dem
Modell zeigt (Texturen, Normal-Maps, Nachttexturen, Zusatzobjekte), wird mitkopiert und angepasst.
Verweise auf die X-Plane-Library bleiben Verweise."""

from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .mesh3d import _resolve_tex, parse_obj8

TEXT = {".obj", ".fac", ".agp"}
IMAGES = {".png", ".dds", ".bmp", ".jpg", ".jpeg", ".tga"}
_FILE_LINE = re.compile(r"TEXTURE|OBJECT|OBJ$|FACADE|DECAL|PARTICLE|VEGETATION|NORMAL|TREE|WEATHER|RAIN|THERMAL|WIPER", re.I)


@dataclass
class TextureUse:
    """Eine Farbtextur und die Dateien, die dieselbe Fläche beschreiben."""
    path: Path
    label: str
    normals: set[Path] = field(default_factory=set)
    lits: set[Path] = field(default_factory=set)


def _lines(p: Path) -> list[str]:
    return p.read_text(encoding="utf-8", errors="surrogateescape").splitlines()


def _file_in(line: str, folder: Path) -> tuple[str, Path] | None:
    """(Dateiname wie in der Zeile, echte Datei), falls die Zeile auf eine lokale Datei zeigt."""
    head = line.split(None, 1)
    if len(head) < 2 or not _FILE_LINE.match(head[0]):
        return None
    rest = head[1].strip()
    while rest:                                   # Dateinamen dürfen Leerzeichen enthalten, davor stehen Zahlen
        if not re.fullmatch(r"[-+\d.\s]+", rest) and Path(rest.replace("\\", "/")).suffix:
            f = _resolve_tex(folder, rest)
            if f is not None:
                return rest, f
        parts = rest.split(None, 1)
        rest = parts[1] if len(parts) > 1 else ""
    return None


def textures(mains: list[Path]) -> list[TextureUse]:
    """Alle Farbtexturen eines Modells (auch die seiner lokalen Zusatzobjekte)."""
    out: dict[Path, TextureUse] = {}
    seen: set[Path] = set()

    def walk(p: Path) -> None:
        if p in seen or p.suffix.lower() not in TEXT:
            return
        seen.add(p)
        shader = ""
        section: list[TextureUse] = []
        extras: list[tuple[str, Path]] = []
        children: list[Path] = []

        def flush() -> None:
            for kind, f in extras:
                for u in section:
                    (u.normals if kind == "n" else u.lits).add(f)
            section.clear()
            extras.clear()

        for line in _lines(p):
            k = line.split(None, 1)[0].upper() if line.strip() else ""
            if k.startswith("SHADER_"):
                flush()
                shader = {"SHADER_WALL": "Wand", "SHADER_ROOF": "Dach"}.get(k, "")
                continue
            hit = _file_in(line, p.parent)
            if hit is None:
                continue
            f = hit[1]
            if f.suffix.lower() in TEXT:
                children.append(f)
            elif f.suffix.lower() in IMAGES:
                if k in ("TEXTURE", "TEXTURE_DRAPED"):
                    u = out.setdefault(f, TextureUse(f, shader))
                    if shader and shader not in u.label:
                        u.label += " und " + shader
                    section.append(u)
                elif "LIT" in k:
                    extras.append(("l", f))
                elif "NORMAL" in k or (k == "TEXTURE_MAP" and " normal" in line.lower()):
                    extras.append(("n", f))
        flush()
        for c in children:
            walk(c)

    for m in mains:
        walk(m)
    return list(out.values())


def uv_triangles(mains: list[Path], tex: Path, limit: int = 6000) -> list[float]:
    """Genutzte Texturflächen als Dreiecke [u1, v1, u2, v2, u3, v3, …] (v von unten)."""
    from .mesh3d import parse_facade
    out: list[float] = []
    seen: set[Path] = set()
    todo = list(mains)
    while todo and len(out) < limit * 6:
        p = todo.pop(0)
        if p in seen:
            continue
        seen.add(p)
        try:
            if p.suffix.lower() == ".obj":
                m = parse_obj8(p)
                if m.texture == tex:
                    for i in m.idx[:limit * 3]:
                        out += m.uv[2 * i:2 * i + 2]
            elif p.suffix.lower() == ".fac":
                fac = parse_facade(p)
                if fac.wall_tex == tex:
                    for fl in fac.floors:
                        for s in fl.segments.values():
                            for i in s.idx:
                                out += [round(x, 4) for x in s.verts[i][6:8]]
            for line in _lines(p):
                hit = _file_in(line, p.parent)
                if hit and hit[1].suffix.lower() in TEXT:
                    todo.append(hit[1])
        except (OSError, ValueError, IndexError):
            continue
    n = min(len(out), limit * 6)
    return out[:n - n % 6]


def _safe(name: str) -> str:
    stem, suffix = Path(name).stem, Path(name).suffix.lower()
    return (re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_") or "datei")[:60] + suffix


def copy_model(mains: list[Path], dest: Path, replace: dict[Path, bytes] | None = None) -> list[str]:
    """Modelldateien mit allem Zubehör nach dest kopieren. replace: {Originaltextur: neue PNG-Daten}.
    Liefert die neuen Dateinamen der Hauptdateien."""
    dest.mkdir(parents=True, exist_ok=True)
    replace = replace or {}
    names: dict[Path, str] = {}
    used: set[str] = set()

    def reserve(p: Path, name: str) -> str:
        stem, suffix, n = Path(name).stem, Path(name).suffix, 1
        # X-Plane bevorzugt gleichnamige DDS-Dateien vor PNG, deshalb auch der Stamm nur einmal
        while name.lower().rsplit(".", 1)[0] in used:
            n += 1
            name = f"{stem}_{n}{suffix}"
        used.add(name.lower().rsplit(".", 1)[0])
        names[p] = name
        return name

    def put(p: Path) -> str:
        if p in names:
            return names[p]
        if p in replace:
            data = replace[p]
            tag = hashlib.sha1(data).hexdigest()[:8]
            stem = re.sub(r"_ab[0-9a-f]{8}$", "", Path(_safe(p.name)).stem)
            name = reserve(p, f"{stem}_ab{tag}.png")
            (dest / name).write_bytes(data)
            return name
        name = reserve(p, _safe(p.name))
        if p.suffix.lower() not in TEXT:
            shutil.copyfile(p, dest / name)
            return name
        lines = []
        for line in _lines(p):
            hit = _file_in(line, p.parent)
            if hit is not None:
                head = line.rstrip()
                line = head[:len(head) - len(hit[0])] + put(hit[1])
            lines.append(line)
        (dest / name).write_text("\n".join(lines) + "\n", encoding="utf-8", errors="surrogateescape", newline="\n")
        return name

    return [put(m) for m in mains]


def apply_patches(use: TextureUse, patches: list[dict], flatten: bool, unlit: bool) -> dict[Path, bytes]:
    """Bearbeitete Ausschnitte in eine Kopie der Textur einsetzen: {Datei: neue PNG-Daten}.

    patches: [{"x", "y", "png": Bilddaten}]. Transparenz bleibt wie im Original. Auf Wunsch wird an den
    geänderten Stellen auch das Relief (Normal-Map) geglättet und das Nachtlicht gelöscht, sonst bliebe
    z. B. ein entferntes Werbeschild als Prägung oder Leuchtfleck sichtbar."""
    import io
    from PIL import Image, ImageChops, ImageFilter

    with Image.open(use.path) as im:
        src = im.convert("RGBA")
    rgb = src.convert("RGB")
    new = rgb.copy()
    for p in patches:
        with Image.open(io.BytesIO(p["png"])) as part:
            new.paste(part.convert("RGB"), (int(p["x"]), int(p["y"])))
    diff = ImageChops.difference(rgb, new)
    r, g, b = diff.split()
    mask = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > 6 else 0)
    if not mask.getbbox():
        return {}
    out = new.convert("RGBA")
    out.putalpha(src.getchannel("A"))
    has_alpha = src.getchannel("A").getextrema()[0] < 255

    def png(img) -> bytes:
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=4)
        return buf.getvalue()

    res = {use.path: png(out if has_alpha else new)}
    k = max(3, max(mask.size) // 512 * 2 + 1)
    mask = mask.filter(ImageFilter.MaxFilter(min(k, 9))).filter(ImageFilter.GaussianBlur(2))
    for files, on in ((use.normals, flatten), (use.lits, unlit)):
        for f in files if on else ():
            try:
                with Image.open(f) as im:
                    img = im.convert("RGBA")
            except (OSError, ValueError):
                continue
            m = mask.resize(img.size) if img.size != mask.size else mask
            if f in use.normals:
                nr, ng, nb, na = img.split()       # B und A sind Metall und Glanz, nur die Neigung wird neutral
                flat = Image.new("L", img.size, 128)
                img = Image.merge("RGBA", (Image.composite(flat, nr, m), Image.composite(flat, ng, m), nb, na))
            else:
                img = Image.composite(Image.new("RGBA", img.size, (0, 0, 0, 255)), img, m)
            res[f] = png(img)
    return res
