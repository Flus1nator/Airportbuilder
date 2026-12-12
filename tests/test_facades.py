"""Facade-Geometrie: Linien-Facades (RING 0) mit fester Breite, geschlossene Facades (RING 1)."""

import math

from airportbuilder.buildings import Building
from airportbuilder.dsf import dsf_text
from airportbuilder.facades import (FacadeInfo, chain_geometry, choose_facade, facade_info, fits_line_facade,
                                    outlines, parse_fac, place, shown_height)
from airportbuilder.geo import distance_m, oriented_box, offset_point, signed_area_m2, to_local
from airportbuilder.library import FacadeLibrary


def _seg(n, z, x0, x1, y1):
    return "\n".join([f"SEGMENT {n}", "MESH 0 5000 1 4 6",
                      f"VERTEX {x0} 0 0 0 0 1 0 0", f"VERTEX {x1} {y1} {-z} 0 0 1 0 0",
                      f"VERTEX {x1} -1 0 0 0 1 0 0"])


GABLED = "\n".join(["A", "1000", "FACADE", "RING 0", "FLOOR f",
                    _seg(0, 0.2, -10.3, 10.3, 7.8), _seg(1, 4, -10.3, 10.3, 7.8), _seg(2, 12, -10.3, 10.3, 7.8),
                    "WALL 0 10000 0 0 door", "SPELLING 0 1 0", "SPELLING 0 2 0",
                    "FLOOR g", _seg(0, 0.2, -50, 50, 30)])
GARAGE = "\n".join(["A", "1000", "FACADE", "RING 0", "FLOOR f",
                    _seg(0, 0.2, 0, 5.3, 4.5), _seg(1, 2, 0, 5.3, 4.5), "WALL 0 10000 0 0 r", "SPELLING 0 1 0"])
FLAT = "\n".join(["A", "1000", "FACADE", "RING 1", "FLOOR h8", "ROOF_HEIGHT 7.4", "FLOOR h12", "ROOF_HEIGHT 11.4",
                  _seg(0, 1, -0.2, 0.2, 8)])


def rect(lon, lat, length, width, heading=0.0):
    """CCW-Rechteck mit Längsachse in Richtung heading (Grad, 0 = Nord)."""
    h = math.radians(heading)
    u, r = (math.sin(h), math.cos(h)), (math.cos(h), -math.sin(h))
    pts = []
    for a, b in [(-1, -1), (-1, 1), (1, 1), (1, -1)]:
        e = u[0] * a * length / 2 + r[0] * b * width / 2
        n = u[1] * a * length / 2 + r[1] * b * width / 2
        pts.append(offset_point((lon, lat), e, n))
    if signed_area_m2(pts) < 0:
        pts.reverse()
    return pts


def bld(ring, cat="hangar", h=6.0, bid="b1"):
    _, length, width, heading = oriented_box(ring)
    return Building(bid, ring, cat, h, "test", abs(signed_area_m2(ring)), length_m=length, width_m=width,
                    heading_deg=heading)


def test_parse_fac():
    g = parse_fac(GABLED)
    assert not g.ring and g.centred and abs(g.width - 20.6) < 0.01 and abs(g.height - 7.8) < 0.01
    assert abs(g.min_length - 4.4) < 0.01          # nur erstes FLOOR zählt
    ga = parse_fac(GARAGE)
    assert not ga.centred and abs(ga.width - 5.3) < 0.01
    f = parse_fac(FLAT)
    assert f.ring and f.floor_heights == [7.4, 11.4]
    assert shown_height(f, 10.5) == 11.4 and shown_height(g, 3) == 7.8


def test_oriented_box_center():
    ring = rect(7.3, 51.78, 60, 20, heading=30)
    c, length, width, heading = oriented_box(ring)
    assert abs(length - 60) < 0.1 and abs(width - 20) < 0.1 and abs(heading - 30) < 0.5
    assert distance_m(c, (7.3, 51.78)) < 0.1


def test_gabled_hangar_is_centre_line():
    ring = rect(7.3, 51.78, 60, 21, heading=75)
    lines = chain_geometry(bld(ring), parse_fac(GABLED))
    assert len(lines) == 1 and len(lines[0]) == 2
    a, e = lines[0]
    assert abs(distance_m(a, e) - 60) < 0.2
    mid = ((a[0] + e[0]) / 2, (a[1] + e[1]) / 2)
    assert distance_m(mid, (7.3, 51.78)) < 0.2


def test_garage_body_right_of_line():
    ring = rect(7.3, 51.78, 12, 5.3, heading=0)       # Längsachse Nord-Süd
    info = parse_fac(GARAGE)
    (a, e), = chain_geometry(bld(ring, "small"), info)
    (ax, ay), (ex, ey) = to_local([a, e], (7.3, 51.78))
    assert ey > ay                                      # Linie läuft nach Norden
    assert abs(ax + 2.65) < 0.1                         # Garage liegt rechts (östlich) der Linie
    out = outlines(bld(ring, "small"), info)[0]
    xs = [p[0] for p in to_local(out, (7.3, 51.78))]
    assert abs(min(xs) + 2.65) < 0.1 and abs(max(xs) - 2.65) < 0.1


def test_wide_garage_rows():
    ring = rect(7.3, 51.78, 20, 10.6)
    assert len(chain_geometry(bld(ring, "small"), parse_fac(GARAGE))) == 2


def _lib(tmp_path):
    files = {"lib/airport/hangars/gabled/uni_20m/a.fac": GABLED,
             "lib/airport/hangars/flat/white_01.fac": FLAT,
             "lib/airport/buildings/utility/garage/5m/a.fac": GARAGE}
    real = {}
    for i, (virt, text) in enumerate(files.items()):
        p = tmp_path / f"f{i}.fac"
        p.write_text(text)
        real[virt] = [p]
    return FacadeLibrary(facades=sorted(files), real_paths=real)


def test_choose_facade_fits_footprint(tmp_path):
    lib = _lib(tmp_path)
    ok = bld(rect(7.3, 51.78, 40, 21))
    assert choose_facade(ok, lib).endswith("uni_20m/a.fac") and fits_line_facade(ok, facade_info(lib, choose_facade(ok, lib)))
    wide = bld(rect(7.3, 51.78, 60, 45), h=11)
    assert choose_facade(wide, lib) == "lib/airport/hangars/flat/white_01.fac"
    lshape = [(7.3, 51.78), (7.3006, 51.78), (7.3006, 51.7801), (7.3002, 51.7801), (7.3002, 51.7804), (7.3, 51.7804)]
    assert choose_facade(bld(lshape, bid="L"), lib) == "lib/airport/hangars/flat/white_01.fac"


def test_dsf_writes_two_point_lines(tmp_path):
    lib = _lib(tmp_path)
    b = bld(rect(7.3, 51.78, 40, 21))
    b.facade = choose_facade(b, lib)
    place(b, lib)
    assert b.placement == "linie" and b.model_height_m == 7.8
    txt = dsf_text((51, 7), [b])
    assert "BEGIN_POLYGON 0 8 2" in txt                 # Höhe an Modell (7,8 m) angeglichen
    block = txt.split("BEGIN_WINDING")[1].split("END_WINDING")[0]
    assert block.count("POLYGON_POINT") == 2
    f = bld(rect(7.31, 51.78, 60, 45), h=11, bid="f")
    f.facade = choose_facade(f, lib)
    place(f, lib)
    assert f.placement == "grundriss" and f.model_height_m == 11.4 and f.dsf_height == 12
    assert dsf_text((51, 7), [f]).count("POLYGON_POINT") == 4
