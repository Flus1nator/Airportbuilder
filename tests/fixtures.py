APT_DAT = """I
1200 Version - data cycle 2026.10, build 20261001, metadata AptXP1200.

1      300 0 0 EDXX Testflugplatz
1302 city Teststadt
1302 datum_lat 50.865000
1302 datum_lon 7.142000
1302 icao_code EDXX
100 45.00 1 0 0.25 1 2 1 14L  50.880000  7.120000    0.00    0.00 2 0 0 0 32R  50.850000  7.160000    0.00    0.00 2 0 0 0
110 1 0.25 0.00 Rollfeld
111  50.86 7.14
113  50.861 7.141
1300 50.862 7.143 90.0 gate jets|turboprops A1
21 50.865 7.141 2 90.0 3.0 14L PAPI

1      100 0 0 EDYY Anderer
100 30.00 1 0 0.25 1 2 1 09 51.0 8.0 0 0 2 0 0 0 27 51.0 8.01 0 0 2 0 0 0

99
"""

LIBRARY_TXT = """A
800
LIBRARY

EXPORT lib/airport/Modern_Airports/Terminal_kit/term_building_Levels_01.fac facades/levels01.fac
EXPORT lib/airport/Modern_Airports/Terminal_kit/term_building_Ground_01.fac facades/ground01.fac
EXPORT lib/airport/Modern_Airports/Terminal_kit/term_bridge_01.fac facades/bridge.fac
EXPORT lib/airport/buildings/hangar_steel_01.fac facades/hangar.fac
EXPORT lib/airport/fences/fence_chainlink.fac facades/fence.fac
EXPORT lib/airport/objects/tower.obj objects/tower.obj
"""


def square(lon, lat, d=0.0005):
    return [
        {"lat": lat, "lon": lon},
        {"lat": lat, "lon": lon + d},
        {"lat": lat + d, "lon": lon + d},
        {"lat": lat + d, "lon": lon},
        {"lat": lat, "lon": lon},
    ]


OVERPASS = {
    "elements": [
        {"type": "way", "id": 1, "tags": {"aeroway": "aerodrome", "icao": "EDXX"},
         "geometry": square(7.10, 50.84, 0.06)},
        {"type": "way", "id": 10, "tags": {"building": "yes", "aeroway": "terminal", "building:levels": "3", "name": "Terminal 1"},
         "geometry": square(7.140, 50.866)},
        {"type": "way", "id": 11, "tags": {"building": "hangar"}, "geometry": square(7.150, 50.860, 0.001)},
        {"type": "way", "id": 12, "tags": {"building": "roof"}, "geometry": square(7.145, 50.861)},
        {"type": "way", "id": 13, "tags": {"building": "house", "height": "9 m"}, "geometry": square(7.30, 50.90)},
        {"type": "relation", "id": 20, "tags": {"building": "industrial", "type": "multipolygon"},
         "members": [
             {"type": "way", "role": "outer", "geometry": [{"lat": 50.85, "lon": 7.13}, {"lat": 50.85, "lon": 7.131}, {"lat": 50.851, "lon": 7.131}]},
             {"type": "way", "role": "outer", "geometry": [{"lat": 50.851, "lon": 7.131}, {"lat": 50.851, "lon": 7.13}, {"lat": 50.85, "lon": 7.13}]},
         ]},
    ]
}
