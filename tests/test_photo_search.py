"""Fotosuche ohne Netz: Lizenzfilter, Doppelte, 429, erlaubte Rechner, Zwischenspeicher."""
import io
import json
import urllib.error
from email.message import Message
from types import SimpleNamespace

import pytest
from PIL import Image

from airportbuilder import photo_search as ps
from airportbuilder.phototex import PhotoStore

UP = "https://upload.wikimedia.org/wikipedia/commons"


def page(name, lic="CC BY-SA 4.0", w=4000, h=3000, mime="image/jpeg", index=1):
    return {"title": f"File:{name}.jpg", "index": index, "imageinfo": [{
        "url": f"{UP}/a/ab/{name}.jpg", "thumburl": f"https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/{name}.jpg/500px-{name}.jpg?utm=1",
        "descriptionurl": f"https://commons.wikimedia.org/wiki/File:{name}.jpg", "width": w, "height": h, "mime": mime,
        "extmetadata": {"LicenseShortName": {"value": lic}, "Artist": {"value": '<a href="x">Erika &amp; Co</a>'}}}]}


def hit(url, lic="by", title="Schleuse", w=1024, h=768):
    return {"url": url, "license": lic, "license_version": "2.0", "title": title, "creator": "Max", "width": w,
            "height": h, "foreign_landing_url": "https://example.org/x", "thumbnail": "https://api.openverse.org/t"}


def limited(wait):
    h = Message()
    h["Retry-After"] = wait
    return urllib.error.HTTPError("u", 429, "Too Many", h, None)


@pytest.fixture
def net(monkeypatch):
    n = SimpleNamespace(commons=[page("Eins")], openverse=[], calls=[], fail={}, waits=[])

    def opener(req, timeout):
        assert timeout == 15 and req.get_header("User-agent") == ps.USER_AGENT
        n.calls.append(req.full_url)
        source = "commons" if "commons" in req.full_url else "openverse"
        if n.fail.get(source):
            raise n.fail[source].pop(0)
        d = {"query": {"pages": n.commons}} if source == "commons" else {"results": n.openverse}
        return io.BytesIO(json.dumps(d).encode())

    monkeypatch.setattr(ps, "urlopen", opener)
    monkeypatch.setattr(ps.time, "sleep", n.waits.append)
    monkeypatch.setattr(ps.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))])
    return n


def test_licences_formats_and_titles(net, tmp_path):
    net.commons = [page("Gut"), page("Frei", "Public domain", index=2), page("Null", "CC0", index=3),
                   page("Nc", "CC BY-NC 2.0"), page("Nd", "CC BY-ND 4.0"), page("Gfdl", "GFDL"),
                   page("Klein", w=700, h=500), page("Vektor", mime="image/svg+xml"), page("Lageplan_Schleuse"),
                   page("Wappen_Dorsten")]
    net.openverse = [hit("https://live.staticflickr.com/1.jpg"), hit("https://live.staticflickr.com/2.jpg", "by-nc"),
                     hit("https://live.staticflickr.com/3.jpg", "by-nd"), hit("http://example.org/4.jpg")]
    found = ps.search("Schleuse", cache=tmp_path)["photos"]
    assert [p["title"] for p in found] == ["Gut", "Schleuse", "Frei", "Null"]
    p = found[0]
    assert p["author"] == "Erika & Co" and "/1920px-Gut.jpg" in p["url"] and (p["w"], p["h"]) == (1920, 1440)


def test_order_and_dedup(net, tmp_path):
    net.openverse = [hit(f"{UP}/a/ab/Eins.jpg", title="anderer Titel"), hit("https://live.staticflickr.com/1.jpg")]
    r = ps.search("Schleuse", 51.669, 6.973, cache=tmp_path, commons_category="Kategorie:Schleuse Dorsten")
    assert [p["source"] for p in r["photos"]] == ["commons", "openverse"]
    assert "gcmtitle=Category%3ASchleuse+Dorsten" in net.calls[0] and "ggsradius=400" in net.calls[1]


def test_retry_then_other_source(net, tmp_path):
    net.fail["commons"] = [limited("3")]
    assert ps.search("a", cache=tmp_path)["errors"] == [] and net.waits == [3.0]
    net.openverse = [hit("https://live.staticflickr.com/1.jpg")]
    net.fail["commons"] = [limited("120")]
    r = ps.search("b", cache=tmp_path)
    assert len(r["photos"]) == 1 and "Wikimedia Commons" in r["errors"][0] and net.waits == [3.0]


def test_all_sources_dead(net, tmp_path):
    net.fail = {"commons": [urllib.error.URLError("x")], "openverse": [limited("1"), limited("1")]}
    with pytest.raises(ValueError, match="nicht möglich"):
        ps.search("a", cache=tmp_path)


def test_cache(net, tmp_path):
    ps.search("a", cache=tmp_path)
    n = len(net.calls)
    assert ps.search("a", cache=tmp_path)["photos"] and len(net.calls) == n


def state(tmp_path, **settings):
    return SimpleNamespace(cache_dir=tmp_path, photos=PhotoStore(tmp_path / "fotos"), settings=settings)


def test_fetch(net, tmp_path, monkeypatch):
    buf = io.BytesIO()
    Image.new("RGB", (900, 600), "red").save(buf, "JPEG")
    loaded = []
    monkeypatch.setattr(ps, "_open_image", lambda url, hosts: loaded.append(url) or io.BytesIO(buf.getvalue()))
    net.openverse = [hit("https://bilder.example.org/1.jpg")]
    st = state(tmp_path)
    ids = [p["id"] for p in ps.api_photo_search(st, {"query": "a"})["photos"]]
    r = ps.api_photo_fetch(st, {"ids": ids + ["0" * 16, "../x", "https://boese.example/x.jpg"]})
    assert len(r["photos"]) == 2 and len(r["errors"]) == 3 and len(loaded) == 2
    p = r["photos"][0]
    assert st.photos.path(p["id"]).is_file() and p["name"] == "Eins"
    assert ps.credits([p]) == ["Eins, Erika & Co, CC BY-SA 4.0, https://commons.wikimedia.org/wiki/File:Eins.jpg"]


def test_host_check(net, tmp_path, monkeypatch):
    for url in ("http://upload.wikimedia.org/a", "https://boese.example/a", "https://upload.wikimedia.org:8080/a",
                "https://x@upload.wikimedia.org/a"):
        with pytest.raises(ValueError):
            ps._check_url(url, ps.HOSTS)
    ps._check_url(f"{UP}/a.jpg", ps.HOSTS)
    with pytest.raises(ValueError):             # Weiterleitung auf fremden Rechner
        ps._Redirect(ps.HOSTS).redirect_request(None, None, 302, "", {}, "https://boese.example/a")
    monkeypatch.setattr(ps.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("127.0.0.1", 443))])
    with pytest.raises(ValueError):
        ps._check_url(f"{UP}/a.jpg", ps.HOSTS)


def test_settings_and_limits(net, tmp_path):
    with pytest.raises(ValueError, match="abgeschaltet"):
        ps.api_photo_search(state(tmp_path, photo_sources=dict.fromkeys(ps.SOURCES, False)), {"query": "a"})
    ps.api_photo_search(state(tmp_path, photo_sources={"openverse": False}), {"query": "a"})
    assert all("openverse" not in u for u in net.calls)
    with pytest.raises(ValueError, match="höchstens"):
        ps.api_photo_fetch(state(tmp_path), {"ids": [str(i) for i in range(13)]})


# ------------------------------------------------------------------ Panoramax, Mapillary, Geograph

def pano(ident, lic="CC-BY-SA-4.0", fov=None):
    lens = {"sensor_array_dimensions": [3168, 1584]}
    if fov:
        lens["field_of_view"] = fov
    return {"id": ident, "providers": [{"name": "Britzz"}],
            "assets": {"sd": {"href": f"https://bilder.example.org/{ident}.jpg"}, "thumb": {"href": f"https://bilder.example.org/{ident}_t.jpg"}},
            "properties": {"license": lic, "datetime": "2024-12-05T17:04:20+00:00", "pers:interior_orientation": lens}}


@pytest.fixture
def street(monkeypatch):
    n = SimpleNamespace(calls=[], answers={}, fail={})

    def opener(req, timeout):
        url = req.full_url
        n.calls.append(req)
        host = url.split("/")[2]
        if host in n.fail:
            raise n.fail[host]
        if "/api/photo/" in url:
            return io.BytesIO(json.dumps(n.answers["photo"]).encode())
        return io.BytesIO(json.dumps(n.answers.get(host, {})).encode())

    monkeypatch.setattr(ps, "urlopen", opener)
    return n


def test_panoramax_takes_only_free_flat_pictures(street, tmp_path):
    street.answers["api.panoramax.xyz"] = {"features": [pano("aaaaaaaa-1"), pano("bbbbbbbb-2", "etalab-2.0"),
                                                        pano("cccccccc-3", "proprietary"), pano("dddddddd-4", fov=360)]}
    found = ps.search("x", 51.6, 6.9, cache=tmp_path, sources=("panoramax",))["photos"]
    assert [p["license"] for p in found] == ["CC BY-SA 4.0", "Licence Ouverte 2.0"]
    assert ps.credits(found)[0] == ("Aufnahme vom 2024-12-05 (aaaaaaaa), Britzz, CC BY-SA 4.0, "
                                    "https://explore.panoramax.fr/#focus=pic&pic=aaaaaaaa-1")


def test_mapillary_token_stays_out_of_address_and_log(street, tmp_path):
    token, log = "MLY|1234567890|abcdefabcdefabcd", []
    street.answers["graph.mapillary.com"] = {"data": [
        {"id": "77", "thumb_2048_url": "https://scontent.example.org/a.jpg", "creator": {"username": "erika"}, "width": 4000, "height": 3000},
        {"id": "78", "thumb_2048_url": "https://scontent.example.org/b.jpg", "is_pano": True}]}
    found = ps.search("x", 51.6, 6.9, cache=tmp_path, sources=("mapillary",), keys={"mapillary": token}, log=log.append)["photos"]
    assert [p["title"] for p in found] == ["Mapillary-Bild 77"]
    assert ps.credits(found) == ["Mapillary-Bild 77, erika (mapillary.com/app/user/erika), CC BY-SA 4.0, "
                                 "https://www.mapillary.com/app/?pKey=77&focus=photo"]
    assert token not in street.calls[0].full_url and street.calls[0].get_header("Authorization") == "OAuth " + token
    street.fail["graph.mapillary.com"] = urllib.error.HTTPError("u", 401, "no", Message(), None)
    with pytest.raises(ValueError, match="lehnt den Schlüssel ab"):
        ps.search("x", 52.0, 6.9, cache=tmp_path, sources=("mapillary",), keys={"mapillary": token}, log=log.append)
    assert token not in " ".join(log)


def test_geograph_takes_the_address_from_the_answer(street, tmp_path):
    street.answers["api.geograph.org.uk"] = {"items": [{"guid": "8471272"}]}
    street.answers["photo"] = {"title": "Westminster", "realname": "Chris Allen", "imgserver": "https://s0.geograph.org.uk",
                               "image": "/geophotos/a.jpg", "thumbnail": "/geophotos/a_120x120.jpg", "sizeinfo": ["640", "480"]}
    found = ps.search("x", 51.5, -0.12, cache=tmp_path, sources=("geograph",), keys={"geograph": "abc123def4"})["photos"]
    assert found[0]["url"] == "https://s0.geograph.org.uk/geophotos/a.jpg"
    assert ps.credits(found) == ["Westminster, Chris Allen, CC BY-SA 2.0, https://www.geograph.org.uk/photo/8471272"]
    n = len(street.calls)
    assert ps.search("x", 51.6, 6.9, cache=tmp_path, sources=("geograph",), keys={"geograph": "abc123def4"})["photos"] == []
    assert len(street.calls) == n                                       # außerhalb von Großbritannien nicht gefragt


def test_missing_key_is_named_and_the_others_answer(net, tmp_path):
    r = ps.search("Schleuse", cache=tmp_path, sources=("commons", "mapillary", "geograph"))
    assert r["photos"] and [e.split(":")[0] for e in r["errors"]] == ["Mapillary", "Geograph"]
    assert all("Schlüssel fehlt" in e for e in r["errors"])


def test_keys_are_never_returned(tmp_path, monkeypatch):
    from airportbuilder import claude_api
    monkeypatch.setattr(ps, "save_settings", lambda d: None)
    st = state(tmp_path)
    out = ps.api_photo_key(st, {"source": "mapillary", "key": "MLY|1234567890|abcdefabcdefabcd"})
    assert out["keys"]["mapillary"] == {"set": True, "hint": "…abcd"} and out["sources"]["mapillary"]
    assert "MLY" not in json.dumps(out) and "mapillary_key" not in claude_api.public_settings(st.settings)
    with pytest.raises(ValueError):
        ps.api_photo_key(st, {"source": "geograph", "key": "a b"})
    assert ps.api_photo_key(st, {"source": "mapillary", "clear": True})["keys"]["mapillary"]["set"] is False
