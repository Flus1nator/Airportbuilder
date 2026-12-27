"""Route und Orthos: Einlesen, Detailstufen, Netz, Texturen, Eintrag in X-Plane. Läuft ohne Netz."""

import io
import json
import struct
import threading
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from airportbuilder import changes, ortho_api, ortho_build, ortho_encode, ortho_mesh, ortho_plan, ortho_tex, scenery_ini
from airportbuilder.ortho_grid import MIN_ZL, Cell, cell_at, cells_in, tile_xy
from airportbuilder.ortho_sources import SOURCES, TileStore
from airportbuilder.route import Route, Waypoint, parse_route

FMS = """I
1100 Version
CYCLE 2612
DEP LEPA
DES LEIB
NUMENR 3
1 LEPA ADEP 27.0 39.551667 2.738889
28 PUNKT DRCT 5500.0 39.3 2.5
1 LEIB ADES 24.0 38.872778 1.373056
"""
LNM = """<?xml version="1.0"?><LittleNavmap><Flightplan><Header><FlightplanType>VFR</FlightplanType>
<CruisingAlt>1500</CruisingAlt></Header><Waypoints>
<Waypoint><Name>Palma</Name><Ident>LEPA</Ident><Type>AIRPORT</Type><Pos Lon="2.74" Lat="39.55" Alt="27"/></Waypoint>
<Waypoint><Ident>WP1</Ident><Type>USER</Type><Pos Lon="2.5" Lat="39.4" Alt="1500"/></Waypoint></Waypoints></Flightplan></LittleNavmap>"""
GPX = """<gpx xmlns="http://www.topografix.com/GPX/1/1"><rte><rtept lat="39.5" lon="2.7"><ele>300</ele><name>A</name></rtept>
<rtept lat="39.6" lon="2.9"/></rte></gpx>"""
KML = """<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><LineString><coordinates>2.7,39.5,0 2.9,39.6,1000</coordinates>
</LineString></Placemark></kml>"""
PLN = """<SimBase.Document><FlightPlan.FlightPlan><FPType>IFR</FPType><CruisingAlt>10000</CruisingAlt>
<ATCWaypoint id="LEPA"><ATCWaypointType>Airport</ATCWaypointType><WorldPosition>N39° 33' 6.00",E2° 44' 20.00",+000027.00</WorldPosition></ATCWaypoint>
<ATCWaypoint id="X"><ATCWaypointType>User</ATCWaypointType><WorldPosition>S1° 30' 0.00",W2° 0' 0.00",+0</WorldPosition></ATCWaypoint>
</FlightPlan.FlightPlan></SimBase.Document>"""


@pytest.mark.parametrize("name,text,first,vfr,cruise", [
    ("a.fms", FMS, (39.551667, 2.738889), None, 5500), ("a.lnmpln", LNM, (39.55, 2.74), True, 1500),
    ("a.gpx", GPX, (39.5, 2.7), None, 984), ("a.kml", KML, (39.5, 2.7), None, 3281), ("a.pln", PLN, (39.551667, 2.738889), False, 10000)])
def test_route_formats(name, text, first, vfr, cruise):
    r = parse_route(name, text)
    assert (r.points[0].lat, r.points[0].lon) == pytest.approx(first, abs=1e-5)
    assert r.vfr is vfr and r.cruise_ft == pytest.approx(cruise, abs=1)
    assert Route.from_json(r.to_json()).points == r.points


def test_route_errors():
    for name, text in (("a.txt", ""), ("a.gpx", "<gpx"), ("a.gpx", "<!DOCTYPE x><gpx/>"), ("a.fms", "I\n"),
                       ("a.kml", KML.replace("39.5,", "399.5,"))):
        with pytest.raises(ValueError):
            parse_route(name, text)


def _samples(vfr, cruise, km=150):
    r = Route([Waypoint(39.5, 2.0, "A", None, True), Waypoint(39.5, 2.0 + km / 85.9, "B", None, True)])
    return ortho_plan.sample_route(r, ortho_plan.Options(vfr=vfr, cruise_ft=cruise))


def test_zoom_follows_height():
    s = _samples(False, 10000)
    assert s.zl[0] == s.zl[-1] == 18 and s.zl[len(s.zl) // 2] == 14
    half = s.zl[:len(s.zl) // 2]
    assert (np.diff(half) <= 0).all() and set(half) == {14, 15, 16, 17, 18}     # stufenweise im Steigflug
    assert set(_samples(True, 10000).zl) == {18}
    # Höhe über Grund zählt: 10 000 ft über einem 7 000 ft hohen Pass ist tief
    r = Route([Waypoint(46.5, 9.0), Waypoint(46.5, 11.0)])
    s = ortho_plan.sample_route(r, ortho_plan.Options(cruise_ft=10000), lambda la, lo: 7000.0 if lo > 9 else 0.0)
    assert s.zl[len(s.zl) // 2] == 17


def test_field_elevation_is_not_the_flight_altitude():      # 0.15.1 F3
    """22FD nach KPMP: Die Platzhöhe des Ziels (19 ft) galt als Flughöhe der ganzen letzten Strecke."""
    pts = [Waypoint(39.5, 2.0, "A", 400, True), Waypoint(39.5, 3.0, "MITTE", 8000), Waypoint(39.5, 4.0, "PLATZ", 60, True), Waypoint(39.5, 5.0, "B", 19, True)]
    s = ortho_plan.sample_route(Route(pts), ortho_plan.Options(cruise_ft=10000))
    at = lambda lon: s.alt_ft[np.abs(s.lon - lon).argmin()]      # noqa: E731
    assert [round(at(x), -2) for x in (3.0, 3.5, 4.0, 4.2)] == [8000, 9000, 10000, 10000]
    assert s.alt_ft[0] == s.alt_ft[-1] == 0 and at(4.95) < 5000


def test_cruise_from_a_file_ignores_airfields():
    gpx = '<gpx xmlns="http://www.topografix.com/GPX/1/1"><rte>' + "".join(
        f'<rtept lat="39.{i}" lon="2.5"><ele>{m}</ele><name>P{i}</name></rtept>' for i, m in enumerate((2400, 900, 5))) + "</rte></gpx>"
    assert round(parse_route("x.gpx", gpx).cruise_ft) == 2953


def test_zoom_drops_with_distance():
    s = _samples(True, 1500)
    mid = 2.0 + 75 / 85.9
    at = lambda km: ortho_plan.needed_zl((39.5 + km / 111, mid, 39.5 + km / 111, mid), s)      # noqa: E731
    assert [at(k) for k in (0, 2.9, 5, 11, 23, 200)] == [18, 18, 17, 16, 15, MIN_ZL]


# ------------------------------------------------------------------ Netz

def _square_mesh(tmp_path, tile=(39, 2), coast=0.53):
    """Kachel mit Land im Westen und Meer im Osten, Rastergitter 0,05°"""
    lat, lon = tile
    xs = sorted({*np.round(np.arange(0, 1.0001, .05), 4), coast})
    ys = np.round(np.arange(0, 1.0001, .05), 4)
    land, water = [], []
    for x0, x1 in zip(xs, xs[1:]):
        for y0, y1 in zip(ys, ys[1:]):
            q = [(lon + x, lat + y, 0.0 if x >= coast else ortho_mesh.RASTER_ELEVATION, 0.0, 0.0) for x, y in ((x0, y0), (x0, y1), (x1, y1), (x1, y0))]
            for t in ((q[0], q[1], q[2]), (q[0], q[2], q[3])):
                if x0 < coast:
                    land.append(t)
                else:
                    water.append([p + (1.0, 1.0) for p in t])
    return ortho_mesh.Mesh(tile, np.array(land), np.array(water), np.full((11, 11), 50, np.float32), tmp_path)


def _area(t):
    return -((t[:, 1, 0] - t[:, 0, 0]) * (t[:, 2, 1] - t[:, 0, 1]) - (t[:, 1, 1] - t[:, 0, 1]) * (t[:, 2, 0] - t[:, 0, 0])) / 2


def test_split_keeps_area_and_leaves_no_gaps(tmp_path):
    m = _square_mesh(tmp_path)
    lines = ortho_mesh.grid_lines(m.tile, 16)
    land, water = (ortho_mesh.split_triangles(t, *lines) for t in (m.land, m.water))
    assert _area(land).sum() == pytest.approx(.53) and _area(water).sum() == pytest.approx(.47)
    assert (_area(land) > 0).all()                          # Umlaufsinn bleibt
    # Jede Kante im Inneren gehört genau zu zwei Dreiecken: sonst klaffte dort ein Spalt
    edges = {}
    for t in np.concatenate([land[..., :3], water[..., :3]]):
        p = [tuple(np.round(v, 9)) for v in t]
        for a, b in ((0, 1), (1, 2), (2, 0)):
            k = tuple(sorted((p[a], p[b])))
            edges[k] = edges.get(k, 0) + 1
    rim = lambda k: any(k[0][i] == k[1][i] and k[0][i] in (m.tile[1 - i], m.tile[1 - i] + 1) for i in (0, 1))       # noqa: E731
    assert all(n == (1 if rim(k) else 2) for k, n in edges.items())
    # kein Dreieck reicht über eine Texturgrenze
    for t in land:
        c = cell_at(t[:, 1].mean(), t[:, 0].mean(), 16)
        s, w, n, e = c.bounds
        assert t[:, 0].min() >= w - 1e-9 and t[:, 0].max() <= e + 1e-9 and t[:, 1].min() >= s - 1e-9 and t[:, 1].max() <= n + 1e-9


def test_strips_and_fans_keep_winding():
    v = np.array([(0, 0), (0, 1), (1, 0), (1, 1)], float)
    assert (_area(ortho_mesh._triangles(1, v)) > 0).all()
    fan = np.array([(0, 0), (0, 1), (1, 1), (1, 0)], float)
    assert (_area(ortho_mesh._triangles(2, fan)) > 0).all()


def test_parse_mesh_and_overlay_text(tmp_path):
    (tmp_path / "k.txt.elevation.raw").write_bytes(np.array([1, 2, 3, 4], "<i2").tobytes())
    txt = tmp_path / "k.txt"
    txt.write_text("""I
800 written by DSFTool
DSF2TEXT
PROPERTY sim/west 2
PROPERTY sim/planet earth
RASTER_DEF elevation
RASTER_DATA version=1 bpp=2 flags=5 width=2 height=2 scale=2.0 offset=0.0 C:\\Users\\Max Muster\\k.txt.elevation.raw
TERRAIN_DEF terrain_Water
TERRAIN_DEF lib/gras.ter
POLYGON_DEF lib/g12/beaches.bch
POLYGON_DEF lib/wald.for
NETWORK_DEF lib/g10/roads.net
BEGIN_PATCH 1 0.0 -1.0 1 5
BEGIN_PRIMITIVE 0
PATCH_VERTEX 2.0 39.0 -32768.0 0 0
PATCH_VERTEX 2.0 40.0 -32768.0 0 0
PATCH_VERTEX 3.0 40.0 -32768.0 0 0
END_PRIMITIVE
END_PATCH
BEGIN_PATCH 1 0.0 40000.0 2 7
BEGIN_PRIMITIVE 0
PATCH_VERTEX 2.0 39.0 0 0 0 0 0
PATCH_VERTEX 2.0 40.0 0 0 0 0 0
PATCH_VERTEX 3.0 40.0 0 0 0 0 0
END_PRIMITIVE
END_PATCH
BEGIN_PATCH 0 0.0 -1.0 1 5
BEGIN_PRIMITIVE 0
PATCH_VERTEX 2.0 39.0 0 0 0
PATCH_VERTEX 3.0 40.0 0 0 0
PATCH_VERTEX 3.0 39.0 0 0 0
END_PRIMITIVE
BEGIN_SEGMENT 0 10 7 2.1 39.5 0
SHAPE_POINT 2.15 39.5 0
END_SEGMENT 8 2.2 39.5 0
END_PATCH
BEGIN_POLYGON 0 0 2
BEGIN_WINDING
POLYGON_POINT 2.1 39.1
END_WINDING
END_POLYGON
BEGIN_POLYGON 1 128 2
BEGIN_WINDING
POLYGON_POINT 2.2 39.2
END_WINDING
END_POLYGON
BEGIN_SEGMENT 0 10 1 2.5 39.5 0
END_SEGMENT 2 2.6 39.5 0
""")
    m = ortho_mesh.parse_mesh(txt, (39, 2))
    assert m.land.shape == (1, 3, 5) and m.water.shape == (1, 3, 7)
    assert m.elevation.tolist() == [[2, 4], [6, 8]] and len(m.rasters) == 2
    assert m.rasters[1].endswith("offset=0.0 k.txt.elevation.raw")
    n = ortho_mesh.overlay_text(txt, tmp_path / "o.txt")
    out = (tmp_path / "o.txt").read_text()
    assert n == {"polygone": 1, "strassen": 2, "objekte": 0}
    assert "PROPERTY sim/overlay 1" in out and "PATCH" not in out and "TERRAIN_DEF" not in out and "RASTER" not in out
    assert "2.1 39.1" not in out and "2.2 39.2" in out and "SHAPE_POINT 2.15" in out and "beaches.bch" in out      # Definition bleibt, Index stimmt weiter


# ------------------------------------------------------------------ Plan

def test_plan_covers_land_once_and_skips_sea(tmp_path):
    m = _square_mesh(tmp_path)
    mask = ortho_plan.LandMask(m)
    r = Route([Waypoint(39.5, 2.1), Waypoint(39.6, 2.9)])
    s = ortho_plan.sample_route(r, ortho_plan.Options(vfr=True))
    cells = ortho_plan.plan_cells(m.tile, s, mask)
    assert {c.zl for c in cells} >= {16, 17, 18}
    known = set(cells)
    for lat in np.linspace(39.01, 39.99, 23):
        for lon in (2.02, 2.3, 2.52, 2.6, 2.9):
            hits = [c for z in range(14, 19) if (c := cell_at(lat, lon, z)) in known]
            assert len(hits) == (1 if lon < 2.53 else len(hits)) and len(hits) <= 1
    assert not any(c.bounds[1] > 2.54 for c in cells)       # offenes Meer


def _pack(root, name, tile, overlay, textures=()):
    d = root / "Custom Scenery" / name
    f = d / ortho_plan.tile_relpath(tile)
    f.parent.mkdir(parents=True)
    prop = b"sim/planet\0earth\0" + (b"sim/overlay\0001\0" if overlay else b"")
    atom = lambda tag, body: tag[::-1] + struct.pack("<I", len(body) + 8) + body      # noqa: E731
    f.write_bytes(b"XPLNEDSF" + struct.pack("<I", 1) + atom(b"HEAD", atom(b"PROP", prop)) + b"\0" * 16)
    (d / "textures").mkdir()
    for t in textures:
        (d / "textures" / t).touch()
    return d


def test_existing_orthos(tmp_path):
    cs = tmp_path / "Custom Scenery"
    far = tmp_path / "platte"
    _pack(tmp_path, "simHeaven", (39, 2), True)
    _pack(tmp_path, "zOrtho4XP_+39+002", (39, 2), False, ["100_200_BI16.dds", "100_216_BI18.dds", "water.png"])
    _pack(tmp_path, "zAus", (40, 2), False)
    _pack(far, "zFern", (41, 2), False)
    (cs / "scenery_packs.ini").write_text("I\n1000 Version\nSCENERY\n\nSCENERY_PACK Custom Scenery/simHeaven/\n"
                                          "SCENERY_PACK *GLOBAL_AIRPORTS*\nSCENERY_PACK Custom Scenery/zOrtho4XP_+39+002/\n"
                                          f"SCENERY_PACK_DISABLED Custom Scenery/zAus/\nSCENERY_PACK {far}/Custom Scenery/zFern/\n")
    packs = ortho_plan.scenery_packs(tmp_path)
    ex = ortho_plan.existing_ortho(packs, (39, 2))
    assert ex.pack.name == "zOrtho4XP_+39+002" and ex.zls == {16: 1, 18: 1} and not ex.own
    assert ortho_plan.existing_ortho(packs, (40, 2)) is None            # abgeschaltet
    assert ortho_plan.existing_ortho(packs, (41, 2)).pack.name == "zFern"
    assert ortho_plan.existing_overlay(packs, (39, 2)) is None


# ------------------------------------------------------------------ Texturen

def _store(tmp_path, colour=(90, 110, 60)):
    """Kachelspeicher ohne Netz"""
    st = TileStore(tmp_path / "kacheln")

    def fetch(url, *_):
        b = io.BytesIO()
        rng = np.random.default_rng(len(url))
        a = np.clip(np.array(colour) + rng.integers(-25, 25, (256, 256, 1)), 0, 255).astype(np.uint8)
        Image.fromarray(a).save(b, "JPEG")
        return b.getvalue()
    st._fetch = fetch
    return st


def test_dds_layout(tmp_path):
    im = Image.effect_noise((256, 256), 40).convert("RGB")
    for alpha, block, form in ((None, 8, b"DXT1"), (np.full((64, 64), 128, np.uint8), 16, b"DXT5")):
        d = ortho_tex.dds_bytes(im, alpha)
        assert d[:4] == b"DDS " and struct.unpack("<7I", d[4:32])[0] == 124 and d[84:88] == form
        assert struct.unpack("<I", d[28:32])[0] == 9
        assert len(d) == 128 + sum(max(1, (256 >> i) // 4) ** 2 * block for i in range(9))
        back = Image.open(io.BytesIO(d))
        assert np.abs(np.asarray(back.convert("RGB")).astype(int) - np.asarray(im)).mean() < 12


def test_shore_fades_out(tmp_path):
    m = _square_mesh(tmp_path)
    c = cell_at(39.5, 2.53, 18)
    a = ortho_tex.shore_alpha(c, [m.land])
    s, w, n, e = c.bounds
    x = (2.53 - w) / (e - w) * a.shape[1]
    px = (e - w) * 85900 / a.shape[1]
    row = a[a.shape[0] // 2]
    assert row[int(x) - 3] == 255 and 60 < row[int(x + 125 / px)] < 160 and row[min(1023, int(x + 270 / px))] == 0
    assert ortho_tex.shore_alpha(cell_at(39.5, 2.2, 18), [m.land]) is None
    black = Image.new("RGB", (256, 256))
    hidden = ortho_tex.hide_missing(black, a)
    assert (hidden[a == 255] == 255).all() and hidden[a < 255].max() < 255


def test_colours_follow_neighbour(tmp_path):
    rng = np.random.default_rng(1)
    ours = np.clip(rng.normal((100, 110, 80), 20, (4000, 3)), 15, 240)
    theirs = np.clip(ours * (1.1, 1, .9) + (10, -5, 0), 0, 255)
    t = ortho_tex.fit_tone("n", ours, theirs)
    fixed = ours * t.gain + np.array(t.offset)
    assert np.abs(fixed.mean(0) - theirs.mean(0)).max() < 1
    grey = Image.new("RGB", (64, 64), (100, 110, 80))
    near = np.asarray(ortho_tex.apply_tones(grey, (39.99, 2.4, 40.0, 2.41), (39, 2), [t]))
    far = np.asarray(ortho_tex.apply_tones(grey, (39.4, 2.4, 39.41, 2.41), (39, 2), [t]))
    assert abs(int(near[0, 0, 0]) - 120) <= 2 and (far == np.asarray(grey)).all()


# ------------------------------------------------------------------ Paket

def test_build_resume_and_terrain(tmp_path, monkeypatch):
    m = _square_mesh(tmp_path / "netz")
    (tmp_path / "netz").mkdir()
    cells = ortho_plan.plan_cells(m.tile, ortho_plan.sample_route(Route([Waypoint(39.5, 2.5)]), ortho_plan.Options(airport_m=1000, max_zl=15)),
                                  ortho_plan.LandMask(m), 15)
    monkeypatch.setattr(ortho_tex, "SIZE", 256)
    monkeypatch.setattr(ortho_build, "SIZE", 256)
    monkeypatch.setattr(ortho_encode, "workers", lambda: 0)
    store, folder, src = _store(tmp_path), tmp_path / "zpaket", SOURCES[0]
    stop = threading.Event()

    def halt(done, total):
        if done == 2:
            stop.set()
    with pytest.raises(ortho_build.Cancelled):
        ortho_build.build_textures(folder, m.tile, cells, src, store, [m.land], [], stop, halt)
    first = {f.name: f.stat().st_mtime_ns for f in (folder / "textures").glob("*.dds")}
    assert 0 < len(first) < len(cells)
    alphas, gaps = ortho_build.build_textures(folder, m.tile, cells, src, store, [m.land], [], threading.Event(), lambda a, b: None)
    assert not gaps and alphas and all((folder / "textures" / k).stat().st_mtime_ns == v for k, v in first.items())

    seen = {}

    def compile_dsf(tool, txt, dsf, cwd=None):
        seen["text"] = Path(txt).read_text()
        Path(dsf).write_bytes(b"dsf")
        return ""
    monkeypatch.setattr(ortho_mesh, "compile_dsf", compile_dsf)
    (folder / "textures" / "1_1_PNOA18.dds").touch()        # Rest eines alten Plans
    ortho_build.build_terrain(folder, Path("tool"), m, cells, src, alphas)
    assert not (folder / "textures" / "1_1_PNOA18.dds").exists()
    text = seen["text"]
    defs = [x.split()[1] for x in text.splitlines() if x.startswith("TERRAIN_DEF")]
    assert defs[0] == "terrain_Water" and all((folder / d).is_file() for d in defs[1:])
    shore = [d for d in defs if d.endswith("_wasser.ter")]
    assert shore and "WET" in (folder / shore[0]).read_text() and "NO_ALPHA" in (folder / defs[1]).read_text()
    flags = {defs[int(x.split()[1])]: x.split()[4] for x in text.splitlines() if x.startswith("BEGIN_PATCH")}
    assert all(f == ("2" if d in shore else "1") for d, f in flags.items())
    for d in defs[1:]:
        assert (folder / "textures" / (Path(d).stem.replace("_wasser", "") + ".dds")).is_file()


def test_register_order(tmp_path):
    cs = tmp_path / "Custom Scenery"
    cs.mkdir()
    ini = cs / "scenery_packs.ini"
    ini.write_text("I\n1000 Version\nSCENERY\n\nSCENERY_PACK Custom Scenery/a EDLM/\nSCENERY_PACK *GLOBAL_AIRPORTS*\n"
                   "SCENERY_PACK Custom Scenery/simHeaven_X-World/\nSCENERY_PACK F:\\Ortho4XP\\yOrtho4XP_Overlays/\n"
                   "SCENERY_PACK Custom Scenery/z_Orbx_Orthos/\nSCENERY_PACK F:\\Ortho4XP\\Tiles\\zOrtho4XP_+51+007/\n")
    ortho, over = cs / "zAirportbuilder_Ortho_+39+002", cs / ortho_plan.OVERLAY_PACK
    assert scenery_ini.register(tmp_path, [ortho], "ortho") and scenery_ini.register(tmp_path, [over], "overlay")
    assert not scenery_ini.register(tmp_path, [over], "overlay")        # nichts mehr zu tun
    names = [x.rstrip("/").replace("\\", "/").rsplit("/", 1)[-1] for x in ini.read_text().splitlines() if x.startswith("SCENERY_PACK")]
    assert names == ["a EDLM", "SCENERY_PACK *GLOBAL_AIRPORTS*", "simHeaven_X-World", "yOrtho4XP_Overlays", ortho_plan.OVERLAY_PACK,
                     "zAirportbuilder_Ortho_+39+002", "z_Orbx_Orthos", "zOrtho4XP_+51+007"]
    before = ini.read_text()
    assert scenery_ini.switch(tmp_path, ortho, False) and "SCENERY_PACK_DISABLED Custom Scenery/zAir" in ini.read_text()
    assert scenery_ini.switch(tmp_path, ortho, True) and ini.read_text() == before
    assert scenery_ini.unregister(tmp_path, [ortho, over]) and "irportbuilder" not in ini.read_text()
    assert list(cs.glob("*.bak"))


def test_overlay_only_where_needed(tmp_path, monkeypatch):
    """Ohne Orthos oder mit fremdem Overlay stünden Straßen und Wälder doppelt."""
    class St:
        settings, root, log_lines = {}, tmp_path, []
        orthos = ortho_api.Orthos(tmp_path / "cache")

        def log(self, m):
            self.log_lines.append(m)
    built = []
    monkeypatch.setattr(ortho_api, "_tool", lambda st: Path("tool"))
    monkeypatch.setattr(ortho_build, "build_overlay", lambda root, t, tool, cache, log, folder: built.append(t) or folder.mkdir(parents=True) or folder)
    _pack(tmp_path, "zOrtho4XP_a", (39, 2), False)
    _pack(tmp_path, "zOrtho4XP_b", (51, 7), False)
    _pack(tmp_path, "yOrtho4XP_Overlays", (51, 7), True)
    c = changes.new({}, tmp_path, "Test")
    warnings = ortho_api.make_overlays(St(), c, [(39, 2), (51, 7), (40, 2)])
    assert built == [(39, 2)] and c["groups"]["overlays"]["state"] == "erzeugt" and len(warnings) == 1 and "+40+002" in warnings[0]


def test_grid_matches_ortho4xp_names():
    from airportbuilder.imagery import ORTHO_NAME, OrthoTexture
    c = cell_at(51.642, 7.19, 19)
    name = ortho_build.texture_name(c, SOURCES[0]) + ".dds"
    m = ORTHO_NAME.match(name)
    t = OrthoTexture(Path(name), int(m[1]), int(m[2]), m[3], int(m[4]))
    assert t.bounds == pytest.approx(c.bounds) and (c.x % 16, c.y % 16) == (0, 0)
    assert set(Cell(14, 0, 0).children) == set(cells_in(Cell(14, 0, 0).bounds, 15))
    x, y = tile_xy(0, 0, 1)
    assert (x, y) == pytest.approx((1, 1))


def test_quality_levels_come_from_one_sampling():
    r = Route([Waypoint(39.5, 2.5), Waypoint(39.6, 2.6)])
    s = ortho_plan.sample_route(r, ortho_plan.Options(vfr=True))
    assert set(s.zl) == {18} and set(s.capped(14).zl) == {14} and set(s.zl) == {18}


# ------------------------------------------------------------------ Umfang und Zwischenspeicher

def test_size_without_coast_has_no_surcharge():
    s = ortho_plan.summary([Cell(16, 16 * i, 0) for i in range(690)])
    assert (s["disk_mb"], s["download_mb"]) == (7718, 2208)


def test_coast_counts_double():
    c = Cell(16, 0, 0)
    assert ortho_plan.summary([c], {c})["disk_mb"] == 22 and ortho_plan.summary([c])["disk_mb"] == 11


def test_download_size_follows_the_real_pictures(tmp_path):
    store, src = TileStore(tmp_path), SOURCES[0]
    assert store.tile_bytes(src, 16) == 12_500
    for y, size in enumerate((0, 10_000, 30_000)):          # die leere Datei heißt: hier gibt es kein Bild
        store._keep(store.path(src, 16, 5, y), b"x" * size)
    assert store.tile_bytes(src, 16) == 20_000 and store.tile_bytes(src, 17) == 12_500
    assert ortho_plan.summary([Cell(16, 0, 0)], tile_bytes=20_000)["download_mb"] == 5


def test_inland_means_not_a_single_sea_pixel(tmp_path):
    mask = ortho_plan.LandMask(_square_mesh(tmp_path))      # Land westlich von 2,53 Grad
    assert mask.inland((39.4, 2.2, 39.5, 2.3))
    assert not mask.inland((39.4, 2.5, 39.5, 2.55)) and not mask.inland((39.4, 2.8, 39.5, 2.9))


def test_cache_of_one_tile_is_freed_and_the_neighbour_keeps_its_own(tmp_path):
    store, src = TileStore(tmp_path / "ortho_kacheln"), SOURCES[0]
    x, y = tile_xy(53.5, 8.0, 16)                           # genau auf der Grenze zwischen +53+007 und +53+008
    mine, other = store.path(src, 16, int(x) - 1, int(y)), store.path(src, 16, int(x), int(y))
    north = store.path(src, 16, int(tile_xy(54, 7.5, 16)[0]), int(tile_xy(54, 7.5, 16)[1]) - 1)
    for f in (mine, other, north):
        store._keep(f, b"x" * 100)
    for name in ("+53+007_abc", "+53+008_abc"):
        d = tmp_path / "dsf" / name
        d.mkdir(parents=True)
        (d / "fertig").touch()
        (d / "+53.txt").write_bytes(b"y" * 50)
    assert ortho_build.free_cache(tmp_path, (53, 7)) == 150
    assert not mine.exists() and other.exists() and north.exists()
    assert [d.name for d in (tmp_path / "dsf").iterdir()] == ["+53+008_abc"]
    assert ortho_build.free_cache(tmp_path / "gibt es nicht", (53, 7)) == 0
