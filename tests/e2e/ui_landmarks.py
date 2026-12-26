"""Bedienung des Bereichs „Landmarken“: erzeugen, ändern, übernehmen."""
import math
import re
import urllib.parse

from .ui_base import BaseUi

TOWERS = ["Leuchtturm Nord", "Leuchtturm Süd", "Leuchtturm Ost"]


# ------------------------------------------------------------------ Anlagen und ein einzelnes Gebäude in +39+002

LOCK, STADIUM, WORKS, HARBOUR = "Übungsschleuse", "Übungsstadion", "Übungswerk", "Übungshafen"
HOUSE = "Übungshaus"
HOUSE_AT = (39.50, 2.45)


def _sites() -> tuple[list[dict], list[dict]]:
    """(Antwort auf die Suche nach Anlagen, OSM-Ausschnitte zum Aufbauen). Maße in Metern um die Mitte jeder Anlage."""
    found, raw, number = [], [], [1000]

    def way(at: tuple[float, float], pts: list[tuple[float, float]], tags: dict, listed: str = "") -> None:
        lat, lon = at
        ids = []
        for x, y in pts:
            number[0] += 1
            raw.append({"type": "node", "id": number[0], "lat": lat + y / 111_000, "lon": lon + x / (111_000 * math.cos(math.radians(lat)))})
            ids.append(number[0])
        if len(pts) > 2 and pts[0] == pts[-1]:
            raw.pop()
            ids[-1] = ids[0]
        number[0] += 1
        raw.append({"type": "way", "id": number[0], "nodes": ids, "tags": tags})
        if listed:
            own = [n for n in raw if n["type"] == "node" and n["id"] in ids]
            found.append({"type": "way", "id": number[0], "tags": {**tags, "name": listed},
                          "bounds": {"minlat": min(n["lat"] for n in own), "maxlat": max(n["lat"] for n in own),
                                     "minlon": min(n["lon"] for n in own), "maxlon": max(n["lon"] for n in own)}})

    box = lambda x, y, l, w: [(x - l / 2, y - w / 2), (x + l / 2, y - w / 2), (x + l / 2, y + w / 2), (x - l / 2, y + w / 2), (x - l / 2, y - w / 2)]   # noqa: E731
    way((39.52, 2.47), [(-100, 0), (100, 0)], {"lock": "yes", "waterway": "canal", "maxwidth": "12"}, LOCK)
    way((39.52, 2.47), box(0, 25, 12, 8), {"building": "yes", "height": "7"})
    way((39.48, 2.47), box(0, 0, 160, 130), {"leisure": "stadium"}, STADIUM)
    way((39.48, 2.47), box(0, 0, 150, 110), {"building": "stadium", "height": "20"})
    way((39.48, 2.47), box(0, 0, 90, 60), {"leisure": "pitch"})
    way((39.52, 2.53), box(0, 0, 300, 220), {"landuse": "industrial"}, WORKS)
    way((39.52, 2.53), box(-60, 0, 60, 40), {"building": "industrial", "height": "24"})
    way((39.52, 2.53), box(60, 30, 20, 20), {"man_made": "storage_tank"})
    way((39.48, 2.53), box(0, 0, 300, 220), {"landuse": "harbour"}, HARBOUR)
    way((39.48, 2.53), box(0, 0, 70, 40), {"building": "warehouse", "height": "12"})
    way((39.48, 2.53), [(-20, 60), (20, 60)], {"man_made": "crane"})
    way(HOUSE_AT, box(0, 0, 30, 20), {"building": "yes", "height": "24", "name": HOUSE})
    return found, raw


class LandmarksUi(BaseUi):
    def fake_sites(self) -> None:
        """Overpass und OpenStreetMap kennen zusätzlich Schleuse, Stadion, Werk, Hafen und ein Haus."""
        found, raw = _sites()
        plain = self.net._overpass
        kinds = {"lock=yes": LOCK, "leisure=stadium": STADIUM, "man_made=works": WORKS, "landuse=harbour": HARBOUR}

        def overpass(url, q, form):
            query = form["data"][0]
            if "out tags bb 3000" not in query:
                return plain(url, q, form)
            asked = {name for key, name in kinds.items() if key in query}
            return {"elements": [e for e in found if e["tags"]["name"] in asked]}

        def osm(url, q, form):
            w, s, e, n = map(float, urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["bbox"][0].split(","))
            nodes = {x["id"]: x for x in raw if x["type"] == "node"}
            ways = [x for x in raw if x["type"] == "way" and any(w <= nodes[i]["lon"] <= e and s <= nodes[i]["lat"] <= n for i in x["nodes"])]
            ids = {i for x in ways for i in x["nodes"]}
            return {"elements": [nodes[i] for i in ids] + ways}

        self.net._overpass, self.net._osm = overpass, osm

    def scan_frame(self, *cats: str, lat: float = 39.5, lon: float = 2.5, zoom: int = 12) -> None:
        """Bereich „Landmarken“: genau diese Kategorien wählen, Karte stellen, „Bereich untersuchen“."""
        self.area("landmarks")
        self.step("lm-area")
        self._view(lat, lon, zoom)
        self.open_filter()
        for cat in ("lock", "sights", "stadium", "industry", "harbour", "attraction", "church", "heliport"):
            chip = self.page.locator(f'#lm-cats [data-cat="{cat}"]')
            if (chip.get_attribute("aria-pressed") == "true") != (cat in cats):
                self.click(f'#lm-cats [data-cat="{cat}"]')
        self.click("#lm-scan")
        self.idle()

    def open_filter(self) -> None:
        """„Gruppen filtern“ aufklappen (ab Werk zu)."""
        if self.page.locator("#lm-filter").get_attribute("open") is None:
            self.click("#lm-filter > summary")

    def found(self) -> list[str]:
        """Namen der Funde in der Reihenfolge der Liste."""
        return self.page.locator("#lm-groups li .lm-go").all_text_contents()

    def build_found(self, *names: str) -> None:
        """Diese Funde ankreuzen, prüfen, erzeugen. Endet bei „Ansehen und verbessern“."""
        self.step("lm-pick")
        for name in names:
            box = self.page.get_by_role("checkbox", name=name, exact=True)
            if not box.is_visible():
                self.click(f'#lm-groups details.lm-cat:has-text("{name}") > summary span.grow')
            box.check()
        self.click("#lm-check")
        self.idle()
        self.click("#lm-build")
        self.page.locator("#lm-made li[data-id]").first.wait_for()
        self.idle()

    def view_3d(self) -> None:
        """3D-Vorschau der markierten Landmarke öffnen und auf das Modell warten."""
        self.step("lm-view")
        self.click("#lm-3d")
        self.model_shown()

    def model_shown(self) -> None:
        self.page.locator("#lm-viewer").wait_for()
        self.idle()
        self.page.wait_for_function("() => document.querySelector('#lm-status').classList.contains('hidden') && document.querySelector('#lm-title').textContent")

    def landmark_picture(self) -> tuple[int, bytes]:
        """(Anzahl verschiedener Farben, Bild) der 3D-Ansicht."""
        import io

        from PIL import Image
        png = self.page.locator("#lm-canvas canvas").screenshot()
        im = Image.open(io.BytesIO(png)).convert("RGB").resize((200, 130))
        raw = im.tobytes()
        return len({raw[i:i + 3] for i in range(0, len(raw), 3)}), raw

    def make_landmarks(self, count: int, first: int = 0) -> None:
        """Die Leuchttürme der Kachel +39+002 untersuchen und `count` davon erzeugen. Endet bei „Ansehen und verbessern“."""
        self.scan_region("+39+002")
        self.area("landmarks")
        self.step("lm-pick")
        for name in TOWERS[first:first + count]:
            self.page.get_by_role("checkbox", name=name, exact=True).check()
        self.click("#lm-check")
        self.idle()
        self.click("#lm-build")
        self.page.locator("#lm-made li[data-id]").first.wait_for()
        self.idle()

    def edit_landmark(self, index: int) -> None:
        """Eine erzeugte Landmarke im Baukasten ändern und merken."""
        self.step("lm-view")
        self.page.locator("#lm-made .lm-sel").nth(index).click()
        self.click("#lm-change")
        self.page.locator("#pb-root").wait_for()
        self.idle()
        self.click('[data-pb-add="box"]')
        self.click("#pb-save")
        self.page.locator("#pb-root").wait_for(state="hidden")
        self.idle()

    def commit_landmarks(self) -> None:
        """Erzeugte Landmarken in die Bibliothek und nach X-Plane übernehmen."""
        self.step("lm-import")
        self.click("#lm-commit")
        self.page.locator("#lm-note", has_text="In X-Plane importiert").wait_for()
        self.job_done()

    def made(self) -> int:
        return self.page.locator("#lm-made li[data-id]").count()

    def group_mode(self, name: str) -> None:
        """Schritt „Speichern und importieren“: als Gruppe, mit diesem Namen."""
        self.step("lm-import")
        self.check('#lm-mode input[value="group"]')
        self.fill("#lm-gname", name)

    def import_scenery(self, path) -> None:
        """„Szenerie importieren …“: lesen und das Vorausgewählte übernehmen."""
        self.area("landmarks")
        self.click("#lm-import-scn")
        self.fill("#li-path", str(path))
        self.click("#li-scan")
        self.page.locator("#li-list li[data-key]").first.wait_for()
        self.idle()

    def pins(self) -> list[str]:
        """Kennungen der Marker auf der Karte."""
        return self.page.evaluate("() => [...LM.pins.keys()]")
