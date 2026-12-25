"""Server: beschädigte Dateien, falscher X-Plane-Ordner und Update-Suche ohne Netz."""

import http.client
import io
import socket
import ssl
import urllib.error

import pytest

from airportbuilder import project, server, settings, update

from .fixtures import OVERPASS
from .test_airportbuilder import xplane  # noqa: F401 (Fixture)


@pytest.fixture(autouse=True)
def own_machine(tmp_path, monkeypatch):
    """Zwischenspeicher, Heimordner und gemerkter Hinweis gehören dem Test."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(settings, "broken_file", None, raising=False)
    monkeypatch.setattr(server, "detect_xplane_roots", lambda: [])


def break_settings():
    p = settings.settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b'{"xplane_root": "C')
    return p


def logged(st):
    return "\n".join(st.log_lines)


def test_broken_settings_are_reported():
    p = break_settings()
    st = server.AppState()
    assert "Die Einstellungen waren beschädigt" in logged(st)
    assert p.with_name("settings.json.defekt").read_bytes() == b'{"xplane_root": "C'


def test_settings_hint_survives_an_earlier_load():
    break_settings()
    settings.load_settings()                    # wie instance.claim, tools oder userlib vor AppState
    assert settings.load_settings() == {}
    assert "Die Einstellungen waren beschädigt" in logged(server.AppState())


def test_intact_settings_give_no_hint():
    settings.save_settings({"last_icao": "EDXX"})
    st = server.AppState()
    assert st.settings["last_icao"] == "EDXX" and "beschädigt" not in logged(st)


@pytest.fixture
def st(xplane, monkeypatch):  # noqa: F811
    real = project.collect_buildings
    monkeypatch.setattr(server, "collect_buildings", lambda *a, **k: real(*a, overpass_data=OVERPASS, **k))
    state = server.AppState()
    server.api_settings(state, {"xplane_root": str(xplane), "use_nrw": False})
    return state


@pytest.mark.parametrize("reload", [False, True])
def test_airport_opens_despite_a_broken_project(st, reload):
    server.api_open(st, {"icao": "EDXX"})
    path = project.projects_dir() / "EDXX.json"
    half = path.read_bytes()[:40]
    path.write_bytes(half)
    d = server.api_open(st, {"icao": "EDXX", "reload_buildings": reload})
    assert len(d["project"]["buildings"]) == 3
    assert "Die gespeicherte Bearbeitung von EDXX war beschädigt" in logged(st)
    assert path.with_name("EDXX.json.defekt").read_bytes() == half
    server.api_open(st, {"icao": "EDXX"})
    assert "beschädigt" not in logged(st)


@pytest.mark.parametrize("extra", [{}, {"margin_m": 999, "openaip_key": "x"}])
def test_wrong_folder_keeps_the_valid_one(st, xplane, tmp_path, extra):  # noqa: F811
    before, stored = dict(st.settings), settings.settings_path().read_bytes()
    with pytest.raises(ValueError) as ex:
        server.api_settings(st, {"xplane_root": str(tmp_path / "falsch"), **extra})
    assert str(ex.value) == "Das ist kein X-Plane-12-Ordner. Der bisherige Ordner bleibt eingestellt."
    assert st.settings == before and st.settings["xplane_root"] == str(xplane)
    assert settings.settings_path().read_bytes() == stored


def test_unplugged_folder_does_not_block_other_settings(st, tmp_path):
    gone = str(tmp_path / "abgezogen")
    st.settings["xplane_root"] = gone           # war beim Speichern gültig, das Laufwerk fehlt gerade
    d = server.api_settings(st, {"xplane_root": gone, "margin_m": 250})
    assert not d["xplane_ok"] and settings.load_settings()["margin_m"] == 250
    assert settings.load_settings()["xplane_root"] == gone


def test_empty_folder_stays_allowed(st):
    d = server.api_settings(st, {"xplane_root": "", "margin_m": 250})
    assert not d["xplane_ok"] and settings.load_settings()["xplane_root"] == ""
    assert settings.load_settings()["margin_m"] == 250


def fail_with(monkeypatch, error):
    def urlopen(*a, **k):
        raise error
    monkeypatch.setattr(update, "urlopen", urlopen)


def shown(monkeypatch, error):
    """Der Text, den die Oberfläche bei der Update-Suche anzeigt."""
    fail_with(monkeypatch, error)
    with pytest.raises(Exception) as ex:
        server.api_update_check(None, {})
    return server.error_text(ex.value)


@pytest.mark.parametrize("error", [
    urllib.error.URLError(socket.gaierror(-3, "Temporary failure in name resolution")),
    urllib.error.URLError(OSError(101, "Network is unreachable")),
    TimeoutError("timed out"), ConnectionResetError(104, "reset"), OSError("kaputt"),
    http.client.IncompleteRead(b"")])
def test_messages_without_network(monkeypatch, error):
    text = shown(monkeypatch, error)
    assert text == "Keine Internetverbindung. GitHub ist nicht erreichbar."


@pytest.mark.parametrize("code", [403, 500])
def test_http_status_is_kept(monkeypatch, code):
    error = urllib.error.HTTPError(update.API, code, "Fehler", None, None)
    assert shown(monkeypatch, error) == f"GitHub hat mit dem HTTP-Status {code} geantwortet. Bitte später noch einmal versuchen."
    with pytest.raises(urllib.error.HTTPError) as ex:        # selfcheck.py wertet den Status aus
        update.check()
    assert ex.value.code == code


def test_certificate_error_is_not_called_offline(monkeypatch):
    text = shown(monkeypatch, urllib.error.URLError(ssl.SSLCertVerificationError("certificate verify failed")))
    assert "Sichere Verbindung zu GitHub" in text and "Internetverbindung" not in text


def test_unreadable_answer_is_german(monkeypatch):
    monkeypatch.setattr(update, "urlopen", lambda *a, **k: io.BytesIO(b"<html>"))
    with pytest.raises(ValueError, match="unverständliche Antwort"):
        server.api_update_check(None, {})


@pytest.mark.parametrize("error,text", [
    (PermissionError(13, "Permission denied", "/x/Custom Scenery/a.dsf"),
     "Kein Zugriff auf „/x/Custom Scenery/a.dsf“. Ist die Datei noch in einem anderen Programm offen, zum Beispiel in X-Plane?"),
    (FileNotFoundError(2, "No such file", "/x/a.dsf"), "„/x/a.dsf“ wurde nicht gefunden."),
    (OSError(28, "No space left on device"), "Auf dem Laufwerk ist kein Platz mehr."),
])
def test_file_errors_are_readable(error, text):
    assert server.error_text(error) == text


def test_web_errors_keep_their_details():
    from urllib.error import HTTPError
    assert "HTTP Error 500" in server.error_text(HTTPError("https://dienst.example", 500, "kaputt", {}, None))


def test_only_the_three_ways_to_claude():
    st = server.AppState()
    for way in ("prompt", "desktop", "api"):
        assert server.api_settings(st, {"claude_way": way})["settings"]["claude_way"] == way
    with pytest.raises(ValueError, match="gibt es nicht"):
        server.api_settings(st, {"claude_way": "fax"})
    assert settings.load_settings()["claude_way"] == "api"
