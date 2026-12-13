"""Kleines künstliches MSFS-Paket: ein Quader-Modell (20 x 10 x 6 m) und zwei Platzierungen."""

import io
import json
import struct
import uuid

MODEL_GUID = uuid.UUID("11111111-2222-3333-4444-555555555555")
LIB_GUID = uuid.UUID("99999999-8888-7777-6666-555555555555")


def box_glb() -> bytes:
    # Quader: x -10..10, y 0..6, z -5..5 ; Nordseite (z=+5) ist markiert durch Dachüberstand bei z bis 7
    xs, ys, zs = (-10, 10), (0, 6), (-5, 7)
    pos, uv, idx = [], [], []
    faces = [((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0))]  # Platzhalter, unten ersetzt
    corners = [(x, y, z) for x in xs for y in ys for z in zs]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    for q in quads:
        base = len(pos)
        for k, ci in enumerate(q):
            pos.append(corners[ci])
            uv.append([(0, 0), (1, 0), (1, 1), (0, 1)][k])
        idx += [base, base + 1, base + 2, base, base + 2, base + 3]
    binb = b"".join(struct.pack("<3f", *p) for p in pos)
    uv_off = len(binb)
    binb += b"".join(struct.pack("<2f", *t) for t in uv)
    idx_off = len(binb)
    binb += b"".join(struct.pack("<H", i) for i in idx)
    while len(binb) % 4:
        binb += b"\x00"
    js = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "material": 0}]}],
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "textures": [{"extensions": {"MSFT_texture_dds": {"source": 0}}}],
        "images": [{"uri": "HALLE.PNG.DDS"}],
        "buffers": [{"byteLength": len(binb)}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": uv_off, "byteStride": 12},
                        {"buffer": 0, "byteOffset": uv_off, "byteLength": idx_off - uv_off, "byteStride": 8},
                        {"buffer": 0, "byteOffset": idx_off, "byteLength": len(idx) * 2}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(pos), "type": "VEC3",
             "min": [-10, 0, -5], "max": [10, 6, 7]},
            {"bufferView": 1, "componentType": 5126, "count": len(uv), "type": "VEC2"},
            {"bufferView": 2, "componentType": 5123, "count": len(idx), "type": "SCALAR"}],
    }
    jb = json.dumps(js).encode()
    while len(jb) % 4:
        jb += b" "
    body = struct.pack("<I4s", len(jb), b"JSON") + jb + struct.pack("<I4s", len(binb), b"BIN\x00") + binb
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


def _riff_model(glb: bytes) -> bytes:
    xml = f'<ModelInfo guid="{{{MODEL_GUID}}}" version="1.1" name="TestHalle"></ModelInfo>'.encode()
    gxml = b"GXML" + struct.pack("<I", len(xml)) + xml
    glbd_inner = b"GLB\x00" + struct.pack("<I", len(glb)) + glb
    glbd = b"GLBD" + struct.pack("<I", len(glbd_inner)) + glbd_inner
    payload = b"GLTF" + gxml + glbd
    return b"RIFF" + struct.pack("<I", len(payload)) + payload


def _placement(guid: uuid.UUID, lat: float, lon: float, hdg: float, scale: float) -> bytes:
    lo = round((lon + 180.0) * (3 * 2 ** 28) / 360.0)
    la = round((90.0 - lat) * 2 ** 29 / 180.0)
    rec = struct.pack("<HHIIiHHHHHH", 0x0B, 64, lo, la, 0, 0, 0, 0, round(hdg * 65536 / 360) % 65536, 0, 0)
    rec += uuid.uuid4().bytes_le + guid.bytes_le + struct.pack("<f", scale)
    assert len(rec) == 64
    return rec


def bgl(lat: float, lon: float, hdg: float = 90.0) -> bytes:
    model = _riff_model(box_glb())
    models_data = MODEL_GUID.bytes_le + struct.pack("<II", 24, len(model)) + model
    objs_data = _placement(MODEL_GUID, lat, lon, hdg, 1.0) + _placement(LIB_GUID, lat, lon + 0.001, 0, 1.0)
    header = bytearray(0x38)
    struct.pack_into("<I", header, 0, 0x19920201)
    struct.pack_into("<H", header, 4, 0x38)
    struct.pack_into("<I", header, 0x14, 2)
    table_end = 0x38 + 2 * 20
    sub1 = table_end
    sub2 = sub1 + 16
    data1 = sub2 + 16
    data2 = data1 + len(models_data)
    out = bytearray(header)
    out += struct.pack("<IIIII", 0x2B, 0, 1, sub1, 16)
    out += struct.pack("<IIIII", 0x25, 0, 1, sub2, 16)
    out += struct.pack("<IIII", 0, 1, data1, len(models_data))
    out += struct.pack("<IIII", 0, 2, data2, len(objs_data))
    out += models_data + objs_data
    return bytes(out)


def make_package(root, lat: float, lon: float, hdg: float = 90.0):
    from PIL import Image
    scen = root / "testpaket" / "scenery" / "world" / "scenery"
    (scen / "TEXTURE").mkdir(parents=True)
    (root / "testpaket" / "manifest.json").write_text(json.dumps({"title": "Testpaket", "content_type": "SCENERY"}))
    (scen / "halle.bgl").write_bytes(bgl(lat, lon, hdg))
    buf = io.BytesIO()
    Image.new("RGBA", (8, 8), (200, 50, 50, 255)).save(buf, "PNG")
    (scen / "TEXTURE" / "HALLE.PNG.DDS").write_bytes(buf.getvalue())
    return root / "testpaket"
