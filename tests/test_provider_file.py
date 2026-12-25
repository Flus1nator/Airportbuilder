"""Weitere Bildanbieter aus der Anbieterdatei: prüfen, Adressen bilden, Rangfolge, Ausfälle."""

import io
import json
import shutil
import urllib.error
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from airportbuilder import ortho4xp_import, server
from airportbuilder.ortho_sources import SOURCES, TileStore, allowed, catalog, choose, tile_url
from airportbuilder.provider_file import external, read


def jpg(color):
    b = io.BytesIO()
    Image.new("RGB", (256, 256), color).save(b, "JPEG")
    return b.getvalue()


LIST = [{"key": "QUAD", "title": "Quad", "url": "https://r{switch:0,1}.example.org/a{quadkey}.jpeg?g=1"},
        {"key": "TILES", "title": "Kacheln", "url": "https://m.example.org/x={x}&y={y}&z={z}", "max_zl": 18},
        {"key": "WMS", "title": "Polen", "url": "https://pl.example.org/WMS", "layer": "Raster", "area": [49, 14, 55, 24]}]
ST = {"ortho_providers": LIST}
QUAD, TILES, WMS = external(ST)


def file(entries, **more):
    return json.dumps({"airportbuilder_anbieter": 1, "anbieter": entries, **more})


def test_providers_are_off_by_default():
    assert read("\ufeff" + file(LIST)) == LIST
    assert [s.key for s in catalog(ST) if s.extern] == ["QUAD", "TILES", "WMS"]
    assert allowed(ST) == list(SOURCES) and catalog({}) == list(SOURCES)
    assert QUAD in allowed({**ST, "ortho_sources": {"QUAD": True}})
    assert TILES.max_zl == 18 and WMS.covers(52, 21, 53, 22) and not WMS.covers(50, 7, 51, 8)


def test_tile_urls():
    assert tile_url(QUAD, 3, 3, 5) == "https://r0.example.org/a213.jpeg?g=1"            # Beispiel aus der Bing-Dokumentation
    assert tile_url(TILES, 14, 7, 9) == "https://m.example.org/x=7&y=9&z=14"


@pytest.mark.parametrize("bad", [{"key": "PNOA"}, {"key": "A1"}, {"key": ""}, {"url": "file:///etc/{z}{x}{y}"}, {"url": "https://a.org/{z}/{x}"},
                                 {"url": "https://a.org/{z}/{x}/{y}?{token}"}, {"max_zl": 25}, {"max_zl": "x"}, {"area": [1, 2]}, {"area": [55, 14, 49, 24]}])
def test_bad_entries(bad):
    entry = {**LIST[1], **bad}
    with pytest.raises(ValueError):
        read(file([entry]))
    assert external({"ortho_providers": [entry, LIST[0]]}) == (QUAD,)


@pytest.mark.parametrize("text", ["", "kein json", "[]", "{}", file([]), file([1]), file([LIST[0], LIST[0]])])
def test_other_files_are_refused(text):
    with pytest.raises(ValueError):
        read(text)


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "save_settings", lambda d: None)
    monkeypatch.setattr(server, "settings_path", lambda: tmp_path / "cfg" / "settings.json")
    return SimpleNamespace(settings={})


def extern(d):
    return [s["key"] for s in d["ortho_sources"] if s["extern"]]


def test_settings_keep_providers(st):
    server.api_providers(st, {"file": file(LIST)})
    assert extern(server.api_settings(st, {"margin_m": 300})) == ["QUAD", "TILES", "WMS"]   # Datei wird nur einmal gebraucht
    with pytest.raises(ValueError):
        server.api_providers(st, {"file": "{}"})
    assert st.settings["ortho_providers"] == LIST
    server.api_providers(st, {"remove": True})
    assert not external(st.settings)


def test_official_source_leads_and_external_fills(tmp_path, monkeypatch):
    """Ohne Vorliebe führt die amtliche Quelle, auch wenn der andere Anbieter mehr Bilder hat."""
    st = {**ST, "ortho_sources": {**{s.key: s.key == "PNOA" for s in SOURCES}, QUAD.key: True}}
    store = TileStore(tmp_path / "k")
    get = store.get

    def fake(src, z, x, y):
        if src.parts:
            return get(src, z, x, y)
        return jpg((200, 40, 40)) if src.extern else jpg((40, 160, 40)) if x % 2 else None
    monkeypatch.setattr(store, "get", fake)
    pts = [(39.6, 2.6 + i * .0220) for i in range(6)]
    src = choose(store, (39, 2), pts, st)
    assert [p.key for p in src.parts] == ["PNOA", QUAD.key]
    color = {x % 2: np.asarray(Image.open(io.BytesIO(store.get(src, 14, x, 6200)))).mean((0, 1)).argmax() for x in (8310, 8311)}
    assert color == {0: 0, 1: 1}                                # Lücke rot gefüllt, sonst grün
    assert choose(store, (39, 2), pts, {**st, "ortho_source": QUAD.key}) == QUAD


def test_missing_detail_is_enlarged(tmp_path, monkeypatch):
    store = TileStore(tmp_path / "k")
    half = Image.new("RGB", (256, 256), (0, 0, 200))
    half.paste((200, 0, 0), (128, 0, 256, 256))
    b = io.BytesIO()
    half.save(b, "JPEG")

    def fetch(url, *_):
        return b.getvalue() if len(url.split("/a")[1].split(".")[0]) == 14 else None
    monkeypatch.setattr(store, "_fetch", fetch)
    left, right = (np.asarray(Image.open(io.BytesIO(store.get(QUAD, 15, x, 20)))).mean((0, 1)).argmax() for x in (10, 11))
    assert (left, right) == (2, 0)


def test_blocked_provider_is_not_asked_again(tmp_path, monkeypatch):
    calls = []

    def refuse(req, timeout):
        calls.append(req.full_url)
        assert req.get_header("User-agent").startswith("Airportbuilder/")
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)
    monkeypatch.setattr("airportbuilder.ortho_sources.urlopen", refuse)
    monkeypatch.setattr("airportbuilder.ortho_sources.time.sleep", lambda s: None)
    store = TileStore(tmp_path / "k")
    for _ in range(3):
        with pytest.raises(RuntimeError, match="Quad"):
            store.get(QUAD, 14, 1, 1)
    assert len(calls) == 3


@pytest.fixture
def o4xp(tmp_path):
    g = tmp_path / "O4" / "Ortho4XP" / "Providers" / "Global"
    g.mkdir(parents=True)
    lay = {"BI": "grid_type=webmercator\nurl_template=http://r{switch:0,1}.example.org/a{quadkey}.jpeg?g=1\n",
           "GO2": "grid_type=webmercator\nurl_template=http://m.example.org/x={x}&y={y}&z={zoom}\nmax_threads=16\n",
           "Arc": "# Kommentar\ngrid_type=webmercator\nurl_template=http://a.example.org/MapServer/tile/{zoom}/{y}/{x}\n",
           "PL2": "request_type=wms\nepsg_code=3857\nurl_prefix=http://pl.example.org/WMS?\nlayers=Raster\n",
           "OSM": "grid_type=webmercator\nurl_template=http://osm.example.org/{zoom}/{x}/{y}.png\n",
           "Here": "grid_type=webmercator\n", "SE": "request_type=wms\nepsg_code=3006\nurl_prefix=http://s?\nlayers=a\n",
           "DK": "request_type=wms\nepsg_code=3857\nurl_prefix=http://d.example.org/?TICKET=1&\nlayers=a\n",
           "CH": "grid_type=webmercator\nurl_template=http://c.example.org/{zoom}/{x}/{y}\nfake_headers={'Referer':'x'}\n",
           "EOX": "request_type=wms\nepsg_code=3857\nurl_prefix=http://e.example.org?\nlayers=a\nmax_zl=14\n"}
    for k, v in lay.items():
        (g / f"{k}.lay").write_text(v)
    return tmp_path / "O4"


def test_file_is_made_from_ortho4xp(o4xp, tmp_path, st):
    with pytest.raises(ValueError, match="Providers"):
        server.api_providers(st, {"dir": str(tmp_path)})
    server.api_providers(st, {"dir": str(o4xp)})
    shutil.rmtree(o4xp)                                                                 # ab jetzt ohne Ortho4XP
    ext = {s.key: s for s in external(st.settings)}
    assert list(ext) == ["BING", "ESRI", "GOOGLE", "OXPLC"]
    assert tile_url(ext["GOOGLE"], 14, 7, 9) == "http://m.example.org/x=7&y=9&z=14"
    assert tile_url(ext["ESRI"], 14, 7, 9).endswith("/tile/14/9/7?blankTile=false")
    assert ext["OXPLC"].layer == "Raster" and ext["OXPLC"].url == "http://pl.example.org/WMS"
    made = tmp_path / "cfg" / "Bildanbieter.json"
    assert st.settings["ortho_provider_file"] == str(made)
    assert read(made.read_text(encoding="utf-8")) == st.settings["ortho_providers"]     # auf einem anderen Rechner ladbar


@pytest.fixture
def github(o4xp, monkeypatch):
    """Antworten von GitHub: Dateiliste und einzelne Dateien aus dem Beispielordner."""
    base = o4xp / "Ortho4XP"
    hub = SimpleNamespace(stamp="a1", calls=[], fail=None)

    def answer(req, timeout):
        hub.calls.append(req.full_url)
        if hub.fail:
            raise hub.fail
        if req.full_url == ortho4xp_import.API:
            files = [{"path": p.relative_to(base).as_posix(), "type": "blob", "sha": "x"} for p in base.rglob("*.*")]
            return io.BytesIO(json.dumps({"tree": [{"path": "Providers", "type": "tree", "sha": hub.stamp}, *files,
                                                   {"path": "Providers/../../weg.lay", "type": "blob", "sha": "x"}]}).encode())
        return io.BytesIO((base / req.full_url.removeprefix(ortho4xp_import.RAW)).read_bytes())
    monkeypatch.setattr(ortho4xp_import, "urlopen", answer)
    return hub


def test_first_start_loads_from_github(st, github, o4xp):
    d = server.api_providers(st, {"auto": True})
    assert d["changed"] and extern(d) == ["BING", "ESRI", "GOOGLE", "OXPLC"]
    assert allowed(st.settings) == list(SOURCES)                                        # alle aus
    assert not [u for u in github.calls if ".." in u or not u.startswith("https://")]
    github.calls.clear()
    assert not server.api_providers(st, {"auto": True})["changed"] and not github.calls     # höchstens einmal am Tag

    st.settings |= {"ortho_provider_checked": 0, "ortho_sources": {"BING": True}}
    assert not server.api_providers(st, {"auto": True})["changed"] and len(github.calls) == 1   # gleicher Stand: nur die Liste

    st.settings["ortho_provider_checked"] = 0
    github.stamp = "b2"
    (o4xp / "Ortho4XP/Providers/Global/BI.lay").write_text("grid_type=webmercator\nurl_template=http://neu.example.org/{quadkey}\n")
    assert server.api_providers(st, {"auto": True})["changed"]
    assert [s.url for s in allowed(st.settings) if s.extern] == ["http://neu.example.org/{quadkey}"]     # bleibt eingeschaltet


@pytest.mark.parametrize("body", [{"file": file(LIST)}, {"remove": True}])
def test_own_choice_is_not_replaced(st, github, body):
    server.api_providers(st, body)
    before = dict(st.settings)
    server.api_providers(st, {"auto": True})
    assert st.settings == before and not github.calls
    assert extern(server.api_providers(st, {"dir": ""}))[0] == "BING"                   # Knopf ohne Pfad: GitHub


def test_providers_from_0_12_0_and_switched_off_search_stay(st, github):
    st.settings["ortho_providers"] = LIST
    server.api_providers(st, {"auto": True})
    st.settings = {"check_updates": False}
    server.api_providers(st, {"auto": True})
    assert not github.calls


def test_github_outage_keeps_providers(st, github):
    server.api_providers(st, {"dir": ""})
    before = dict(st.settings)
    github.fail = urllib.error.HTTPError("https://api.github.com", 403, "rate limit", {}, None)
    with pytest.raises(ValueError, match="später"):
        server.api_providers(st, {"dir": ""})
    github.fail = OSError("kein Netz")
    with pytest.raises(ValueError, match="GitHub ist nicht erreichbar"):
        server.api_providers(st, {"dir": ""})
    assert st.settings == before


@pytest.mark.parametrize("url", ["https://a.org/{zoom}/{x}/{y}.jpg?access_token=pk.1", "https://a.org/services;key=1/{zoom}/{x}/{y}",
                                 "https://a.org/{zoom}/{x}/{y}?a=1&apiKey=2"])
def test_foreign_keys_are_refused(tmp_path, url):
    p = tmp_path / "Mapbox.lay"
    p.write_text(f"grid_type=webmercator\nurl_template={url}\n")
    assert ortho4xp_import.parse(p) is None
