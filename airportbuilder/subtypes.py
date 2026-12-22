"""Unterkategorien der Gebäudetypen mit den passenden Modellen der X-Plane-12-Library.

Die Muster passen auf Pfade aus Resources/default scenery/*/library.txt (geprüft an den Pfaden, die
Gateway-Szenerien tatsächlich verwenden). Ein Modell kann eine Facade (.fac, passt sich dem Grundriss an)
oder ein fertiges Objekt (.obj/.agp mit fester Größe) sein."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Subtype:
    label: str
    pattern: str
    height: float
    size: tuple[float, float]           # Länge × Breite beim Einsetzen, wenn das Modell keine feste Größe hat

    def matches(self, paths: list[str]) -> list[str]:
        rx = re.compile(self.pattern, re.IGNORECASE)
        return [p for p in paths if rx.search(p)]


GARAGE = Subtype("Garage", r"lib/airport/buildings/utility/garage/\d+m/", 3, (8, 6))
SHED = Subtype("Schuppen", r"buildings/utility/(sheds/|red_white/shed_)|US/industrial/light/(Wood|Tin)?Shed\d", 3, (12, 5))
CONTAINER = Subtype("Container", r"lib/industrial_area/containers/(20|40)ft/", 2.6, (6, 2.5))
GUARD = Subtype("Pförtnerhaus / Kiosk", r"US/industrial/light/(GateHut|StorHut)", 3, (3, 3))
PARKING = Subtype("Parkhaus", r"buildings/parking_garages/garage_|_Airports/Facades/Garage_\d", 12, (60, 35))
FIRE = Subtype("Feuerwache", r"buildings/fire_stations/|Misc_Buildings/Fire_Station", 7, (29, 14))
HARDENED = Subtype("Bunker / Flugzeugshelter", r"military/hardened_shelters/\d+x\d+_\d+\.obj$", 8, (30, 16))
CARGO = Subtype("Frachthalle", r"buildings/warehouses/cargo/|Misc_Buildings/Cargo_Terminal", 12, (60, 35))

SUBTYPES: dict[str, dict[str, Subtype]] = {
    "hangar": {
        "gabled": Subtype("Satteldach-Halle", r"hangars/gabled/uni_\d+m/", 8, (30, 24)),
        "flat": Subtype("Flachdach-Halle", r"hangars/flat/[a-z]+_\d+\.fac$", 9, (40, 30)),
        "arched": Subtype("Rundbogen-Halle", r"hangars/(arched|quonset)/", 7, (30, 20)),
        "sloped": Subtype("Fertighalle", r"hangars/(sloped|gabled)/\d+x\d+/|European_Airports/hangars/\d+x\d+", 6, (28, 26)),
        "row": Subtype("T-Hangar / Hallenzeile", r"hangars/(long|T)/|Hangars/Long_Row|Hangars/Corrugated_Row", 5, (60, 14)),
        "carousel": Subtype("Karussell-Halle", r"carousel", 6, (22, 22)),
        "side": Subtype("Anbau / Schleppdach", r"hangars/side_sheds/", 4, (20, 6)),
        "fbo": Subtype("FBO / Geschäftsflieger", r"hangars/FBO_hangars/|Hangars/FBO_", 12, (52, 38)),
        "hardened": HARDENED,
        "military": Subtype("Militär-Wartungshalle", r"hangars/military/(service/\d|ground_shelters|ramada_shelters)", 9, (28, 26)),
        "vintage": Subtype("Historische Halle", r"Vintage_Airports/Hangars/|arched/44x42/vintage", 12, (44, 42)),
    },
    "terminal": {
        "modern": Subtype("Modernes Terminal", r"Modern_Airports/Facades/(terminal_|modern)\d", 15, (80, 40)),
        "kit": Subtype("Terminal-Baukasten", r"Terminal_kit/term_building_", 15, (80, 40)),
        "classic": Subtype("Klassisches Terminal", r"Classic_Airports/Facades/classic\d", 12, (60, 30)),
        "vintage": Subtype("Historisches Abfertigungsgebäude", r"Vintage_Airports/Terminals/|various/vintage_admin", 10, (40, 20)),
        "cargo": CARGO,
    },
    "office": {
        "office": Subtype("Bürohaus", r"buildings/offices/office_building_|Misc_Buildings/White_Office", 12, (30, 15)),
        "model": Subtype("Bürohaus (fertiges Modell)", r"buildings/offices/\d+x\d+/|Misc_Buildings/\w+_Office_\d", 12, (32, 25)),
        "mid": Subtype("Mittelhohes Gebäude", r"facades/generic/(mid|low)_", 18, (35, 18)),
        "high": Subtype("Hochhaus", r"facades/generic/high_", 45, (35, 25)),
    },
    "commercial": {
        "club": Subtype("Vereinsheim / Flachbau", r"buildings/utility/flat_building_", 4, (20, 10)),
        "shop": Subtype("Geschäftshaus", r"facades/commercial/low_", 7, (30, 15)),
        "restaurant": Subtype("Restaurant / Café", r"US/commercial/(diner|ComRest)", 5, (24, 15)),
        "fire": FIRE,
        "petrol": Subtype("Straßentankstelle", r"US/commercial/(store_|canopy_)", 5, (18, 12)),
    },
    "industrial": {
        "warehouse": Subtype("Lagerhalle", r"buildings/warehouses/flat/|Misc_Buildings/\w+_Warehouse", 9, (50, 30)),
        "gabled": Subtype("Lagerhalle mit Satteldach", r"buildings/warehouses/gabled/", 10, (50, 30)),
        "cargo": CARGO,
        "logistics": Subtype("Logistikhalle", r"facades/industrial/warehouse_", 12, (90, 60)),
    },
    "residential": {
        "house": Subtype("Einfamilienhaus", r"EU/suburban/hRes|US/suburban/[A-Z]?-?(Sml)?Rnch", 7, (12, 9)),
        "apartment": Subtype("Mehrfamilienhaus", r"EU/suburban/hApt|EU/urban_mid/(apart12\w*?|midBlk)_12x\d+\.obj$", 12, (16, 12)),
        "trailer": Subtype("Mobilheim", r"US/suburban/Trailer", 3, (14, 5)),
    },
    "small": {
        "garage": GARAGE,
        "garage_row": Subtype("Garagenzeile", r"buildings/utility/garage/row_\d+m/|red_white/row_garage", 3, (24, 6)),
        "carport": Subtype("Carport", r"suburban/carport", 2.5, (6, 3)),
        "shed": SHED,
        "shelter": Subtype("Unterstand / Zelt", r"buildings/utility/shelters/", 5, (22, 11)),
        "guard": GUARD,
        "container": CONTAINER,
    },
    "tower": {
        "small": Subtype("Kleiner Tower (bis 20 m)", r"control_towers/small/|European_Airports/towers/", 12, (8, 8)),
        "adjustable": Subtype("Tower, Höhe einstellbar", r"control_towers/adjustable/", 20, (10, 10)),
        "with_base": Subtype("Tower mit Sockelgebäude", r"control_towers/adjustable_with_base/", 25, (25, 20)),
        "modern": Subtype("Moderner Tower", r"Modern_Airports/Control_Towers/", 40, (14, 14)),
        "large": Subtype("Großer Flughafen-Tower", r"control_towers/large/", 50, (16, 16)),
        "classic": Subtype("Klassischer Tower", r"Classic_Airports/Control_Towers/", 25, (12, 12)),
        "military": Subtype("Militär-Tower", r"control_towers/military/", 15, (20, 12)),
        "vintage": Subtype("Historischer Tower mit Halle", r"Vintage_Airports/Control_Towers/", 14, (30, 25)),
        "landmark": Subtype("Tower bekannter Flughäfen", r"_Only/\w*Tower\w*\.(obj|agp)$", 80, (20, 20)),
    },
    "generic": {
        "garage": GARAGE,
        "barracks": Subtype("Kaserne / Unterkunft", r"facades/generic/(low_modern|mid_classic|mid_universal|low_)", 10, (50, 14)),
        "tank": Subtype("Tank / Tanklager", r"Fuel_Storage/(Sing|tank|\d_Tank)|storage_tanks/oiltank", 8, (12, 12)),
        "fuel": Subtype("Flugzeugtankstelle", r"Fueling_Stations/(Small|station|Covered|2_horiz|tank_)", 4, (10, 6)),
        "silo": Subtype("Silo", r"/silos/|storage_tanks/silo", 14, (8, 8)),
        "water_tower": Subtype("Turm: Wasserturm", r"water_towers/|Miscellaneous/Water_Tank_Elev", 30, (12, 12)),
        "radar": Subtype("Turm: Radarturm", r"radars/(ASR|SSR|weather)/\w*tower", 20, (8, 8)),
        "radio": Subtype("Turm: Funkturm / Mast", r"antennas/comm_tower|radars/VHF/tower|commercial/antenna_", 20, (4, 4)),
        "bunker": HARDENED,
        "parking": PARKING,
        "fire": FIRE,
        "guard": GUARD,
        "shed": SHED,
        "container": CONTAINER,
        "greenhouse": Subtype("Gewächshaus", r"suburban/Greenhse", 3, (6, 4)),
        "solar": Subtype("Solaranlage", r"solar_plant/solar_panel", 2, (6, 3)),
    },
}


def get(category: str, subtype: str | None) -> Subtype | None:
    return SUBTYPES.get(category, {}).get(subtype or "")


def for_ui() -> dict:
    return {c: {k: {"label": s.label, "height": s.height} for k, s in subs.items()} for c, subs in SUBTYPES.items()}


# Facade-Familien, bei denen die Breite im Pfad steht
SIZED = {"gabled": r"(?:uni_|gabled/\w+_)(\d+)m", "garage": r"garage/(\d+)m/"}
