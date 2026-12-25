"""Bildanbieter aus einer Ortho4XP-Installation: einlesen, Adressen bilden, Rangfolge."""

import io
import urllib.error

import numpy as np
import pytest
from PIL import Image

from airportbuilder import ortho4xp_sources as ox
from airportbuilder.ortho_sources import SOURCES, TileStore, allowed, catalog, choose, tile_url


def jpg(color):
    b = io.BytesIO()
    Image.new("RGB", (256, 256), color).save(b, "JPEG")
    return b.getvalue()


@pytest.fixture
def o4xp(tmp_path):
    g = tmp_path / "O4" / "Ortho4XP" / "Providers" / "Global"
    g.mkdir(parents=True)
    lay = {"BI": "grid_type=webmercator\nurl_template=http://r{switch:0,1}.example.org/a{quadkey}.jpeg?g=1\n",
           "GO2": "grid_type=webmercator\nurl_template=http://m.example.org/x={x}&y={y}&z={zoom}\nmax_threads=16\n",
           "Arc": "# Kommentar\ngrid_type=webmercator\nurl_template=http://a.example.org/MapServer/tile/{zoom}/{y}/{x}\n",
           "PL": "request_type=wms\nepsg_code=3857\nurl_prefix=http://pl.example.org/WMS?\nlayers=Raster\n",
           "OSM": "grid_type=webmercator\nurl_template=http://osm.example.org/{zoom}/{x}/{y}.png\n",
           "Here": "grid_type=webmercator\n", "SE": "request_type=wms\nepsg_code=3006\nurl_prefix=http://s?\nlayers=a\n",
           "CH": "grid_type=webmercator\nurl_template=http://c/{zoom}/{x}/{y}\nfake_headers={'Referer':'x'}\n",
           "EOX": "request_type=wms\nepsg_code=3857\nurl_prefix=http://e?\nlayers=a\nmax_zl=14\n"}
    for k, v in lay.items():
        (g / f"{k}.lay").write_text(v)
    return tmp_path / "O4"


def by_title(settings):
    return {s.title: s for s in catalog(settings) if s.extern}


def test_providers_are_read_and_off_by_default(o4xp):
    st = {"ortho4xp_dir": str(o4xp)}
    ext = by_title(st)
    assert list(ext) == ["Bing", "Esri World Imagery", "Google", "PL (Global)"]
    assert all(s.key.isalpha() for s in ext.values()) and len({s.key for s in catalog(st)}) == len(catalog(st))
    assert allowed(st) == list(SOURCES)
    assert ext["Bing"] in allowed({**st, "ortho_sources": {ext["Bing"].key: True}})
    assert not by_title({}) and not by_title({"ortho4xp_dir": str(o4xp / "fehlt")})


def test_tile_urls(o4xp):
    ext = by_title({"ortho4xp_dir": str(o4xp)})
    assert tile_url(ext["Bing"], 3, 3, 5) == "http://r0.example.org/a213.jpeg?g=1"      # Beispiel aus der Bing-Dokumentation
    assert tile_url(ext["Google"], 14, 7, 9) == "http://m.example.org/x=7&y=9&z=14"
    assert tile_url(ext["Esri World Imagery"], 14, 7, 9).endswith("/tile/14/9/7?blankTile=false")


def test_official_source_leads_and_external_fills(o4xp, tmp_path, monkeypatch):
    """Ohne Vorliebe führt die amtliche Quelle, auch wenn der andere Anbieter mehr Bilder hat."""
    bing = by_title({"ortho4xp_dir": str(o4xp)})["Bing"]
    st = {"ortho4xp_dir": str(o4xp), "ortho_sources": {**{s.key: s.key == "PNOA" for s in SOURCES}, bing.key: True}}
    store = TileStore(tmp_path / "k")
    get = store.get

    def fake(src, z, x, y):
        if src.parts:
            return get(src, z, x, y)
        return jpg((200, 40, 40)) if src.extern else jpg((40, 160, 40)) if x % 2 else None
    monkeypatch.setattr(store, "get", fake)
    pts = [(39.6, 2.6 + i * .0220) for i in range(6)]
    src = choose(store, (39, 2), pts, st)
    assert [p.key for p in src.parts] == ["PNOA", bing.key]
    color = {x % 2: np.asarray(Image.open(io.BytesIO(store.get(src, 14, x, 6200)))).mean((0, 1)).argmax() for x in (8310, 8311)}
    assert color == {0: 0, 1: 1}                                # Lücke rot gefüllt, sonst grün
    assert choose(store, (39, 2), pts, {**st, "ortho_source": bing.key}) is bing


def test_missing_detail_is_enlarged(o4xp, tmp_path, monkeypatch):
    bing = by_title({"ortho4xp_dir": str(o4xp)})["Bing"]
    store = TileStore(tmp_path / "k")
    half = Image.new("RGB", (256, 256), (0, 0, 200))
    half.paste((200, 0, 0), (128, 0, 256, 256))
    b = io.BytesIO()
    half.save(b, "JPEG")

    def fetch(url, *_):
        return b.getvalue() if len(url.split("/a")[1].split(".")[0]) == 14 else None
    monkeypatch.setattr(store, "_fetch", fetch)
    left, right = (np.asarray(Image.open(io.BytesIO(store.get(bing, 15, x, 20)))).mean((0, 1)).argmax() for x in (10, 11))
    assert (left, right) == (2, 0)


def test_blocked_provider_is_not_asked_again(o4xp, tmp_path, monkeypatch):
    bing, calls = by_title({"ortho4xp_dir": str(o4xp)})["Bing"], []

    def refuse(req, timeout):
        calls.append(req.full_url)
        assert req.get_header("User-agent").startswith("Airportbuilder/")
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)
    monkeypatch.setattr("airportbuilder.ortho_sources.urlopen", refuse)
    monkeypatch.setattr("airportbuilder.ortho_sources.time.sleep", lambda s: None)
    store = TileStore(tmp_path / "k")
    for _ in range(3):
        with pytest.raises(RuntimeError, match="Bing"):
            store.get(bing, 14, 1, 1)
    assert len(calls) == 3


def test_folder_is_found_from_scenery_packs(o4xp, tmp_path):
    root = tmp_path / "xp"
    (root / "Custom Scenery").mkdir(parents=True)
    (root / "Custom Scenery" / "scenery_packs.ini").write_text(
        f"I\n1000 Version\nSCENERY\n\nSCENERY_PACK {o4xp / 'Tiles ZL18' / 'zOrtho4XP_+50+007'}/\n")
    assert ox.detect(root) == str(o4xp / "Ortho4XP")
    assert ox.detect(None) == ""
