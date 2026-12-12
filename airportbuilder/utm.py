"""UTM <-> WGS84 (ETRS89 = WGS84 auf Meterebene), Krüger-Reihen nach Karney, ohne Abhängigkeiten."""

from __future__ import annotations

import math

_A = 6378137.0
_F = 1 / 298.257222101  # GRS80
_K0 = 0.9996
_N = _F / (2 - _F)
_AA = _A / (1 + _N) * (1 + _N**2 / 4 + _N**4 / 64)
_ALPHA = (None, _N / 2 - 2 * _N**2 / 3 + 5 * _N**3 / 16, 13 * _N**2 / 48 - 3 * _N**3 / 5, 61 * _N**3 / 240)
_BETA = (None, _N / 2 - 2 * _N**2 / 3 + 37 * _N**3 / 96, _N**2 / 48 + _N**3 / 15, 17 * _N**3 / 480)
_DELTA = (None, 2 * _N - 2 * _N**2 / 3 - 2 * _N**3, 7 * _N**2 / 3 - 8 * _N**3 / 5, 56 * _N**3 / 15)


def _lon0(zone: int) -> float:
    return math.radians((zone - 1) * 6 - 180 + 3)


def ll_to_utm(lat: float, lon: float, zone: int = 32) -> tuple[float, float]:
    phi, lam = math.radians(lat), math.radians(lon) - _lon0(zone)
    c = 2 * math.sqrt(_N) / (1 + _N)
    t = math.sinh(math.atanh(math.sin(phi)) - c * math.atanh(c * math.sin(phi)))
    xi = math.atan2(t, math.cos(lam))
    eta = math.atanh(math.sin(lam) / math.sqrt(1 + t * t))
    e = eta + sum(_ALPHA[j] * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j in (1, 2, 3))
    n = xi + sum(_ALPHA[j] * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j in (1, 2, 3))
    return 500000 + _K0 * _AA * e, _K0 * _AA * n


def utm_to_ll(easting: float, northing: float, zone: int = 32) -> tuple[float, float]:
    xi = northing / (_K0 * _AA)
    eta = (easting - 500000) / (_K0 * _AA)
    xi_ = xi - sum(_BETA[j] * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j in (1, 2, 3))
    eta_ = eta - sum(_BETA[j] * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j in (1, 2, 3))
    chi = math.asin(math.sin(xi_) / math.cosh(eta_))
    phi = chi + sum(_DELTA[j] * math.sin(2 * j * chi) for j in (1, 2, 3))
    lam = math.atan2(math.sinh(eta_), math.cos(xi_))
    return math.degrees(phi), math.degrees(lam + _lon0(zone))
