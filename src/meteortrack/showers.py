from __future__ import annotations

from datetime import date
from typing import Any

# Major showers from the IMO working list. Dates are typical activity
# windows (month, day); years are intentionally omitted so the calendar
# repeats. ZHR is the peak zenithal hourly rate.
SHOWERS: tuple[dict[str, Any], ...] = (
    {"code": "QUA", "name": "Quadrantids", "start": (12, 28), "peak": (1, 3), "end": (1, 12), "zhr": 120},
    {"code": "LYR", "name": "Lyrids", "start": (4, 16), "peak": (4, 22), "end": (4, 25), "zhr": 18},
    {"code": "ETA", "name": "Eta Aquariids", "start": (4, 19), "peak": (5, 5), "end": (5, 28), "zhr": 50},
    {"code": "JBO", "name": "June Bootids", "start": (6, 22), "peak": (6, 27), "end": (7, 2), "zhr": 10},
    {"code": "SDA", "name": "Southern Delta Aquariids", "start": (7, 12), "peak": (7, 30), "end": (8, 23), "zhr": 25},
    {"code": "CAP", "name": "Alpha Capricornids", "start": (7, 3), "peak": (7, 30), "end": (8, 15), "zhr": 5},
    {"code": "PER", "name": "Perseids", "start": (7, 17), "peak": (8, 12), "end": (8, 24), "zhr": 100},
    {"code": "KCG", "name": "Kappa Cygnids", "start": (8, 3), "peak": (8, 17), "end": (8, 25), "zhr": 3},
    {"code": "AUR", "name": "Aurigids", "start": (8, 28), "peak": (8, 31), "end": (9, 5), "zhr": 6},
    {"code": "SPE", "name": "September Epsilon Perseids", "start": (9, 5), "peak": (9, 9), "end": (9, 21), "zhr": 5},
    {"code": "ORI", "name": "Orionids", "start": (10, 2), "peak": (10, 21), "end": (11, 7), "zhr": 20},
    {"code": "STA", "name": "Southern Taurids", "start": (9, 20), "peak": (11, 5), "end": (11, 20), "zhr": 5},
    {"code": "NTA", "name": "Northern Taurids", "start": (10, 13), "peak": (11, 12), "end": (12, 2), "zhr": 5},
    {"code": "LEO", "name": "Leonids", "start": (11, 6), "peak": (11, 17), "end": (11, 30), "zhr": 15},
    {"code": "GEM", "name": "Geminids", "start": (12, 4), "peak": (12, 14), "end": (12, 17), "zhr": 150},
    {"code": "URS", "name": "Ursids", "start": (12, 17), "peak": (12, 22), "end": (12, 26), "zhr": 10},
)


# Approximate geocentric radiant (RA, Dec in degrees) at peak.
RADIANTS: dict[str, tuple[float, float]] = {
    "QUA": (230.0, 49.0),
    "LYR": (271.0, 34.0),
    "ETA": (338.0, -1.0),
    "JBO": (224.0, 48.0),
    "SDA": (340.0, -16.0),
    "CAP": (307.0, -10.0),
    "PER": (48.0, 58.0),
    "KCG": (286.0, 59.0),
    "AUR": (91.0, 39.0),
    "SPE": (48.0, 40.0),
    "ORI": (95.0, 16.0),
    "STA": (52.0, 15.0),
    "NTA": (58.0, 22.0),
    "LEO": (152.0, 22.0),
    "GEM": (112.0, 33.0),
    "URS": (217.0, 76.0),
}


def _md(day: date) -> tuple[int, int]:
    return day.month, day.day


def _in_window(day: date, start: tuple[int, int], end: tuple[int, int]) -> bool:
    md = _md(day)
    if start <= end:
        return start <= md <= end
    return md >= start or md <= end  # activity window wraps over New Year


def _days_to_peak(day: date, peak: tuple[int, int]) -> int:
    best = 10**9
    for year in (day.year - 1, day.year, day.year + 1):
        try:
            p = date(year, peak[0], peak[1])
        except ValueError:  # Feb 29 peak (none currently)
            continue
        best = min(best, abs((p - day).days))
    return best


def _public(shower: dict[str, Any], day: date) -> dict[str, Any]:
    ra, dec = RADIANTS.get(shower["code"], (None, None))
    return {
        "code": shower["code"],
        "name": shower["name"],
        "zhr": shower["zhr"],
        "peak": f"{shower['peak'][0]:02d}-{shower['peak'][1]:02d}",
        "days_to_peak": _days_to_peak(day, shower["peak"]),
        "radiant_ra_deg": ra,
        "radiant_dec_deg": dec,
    }


def active_showers(day: date) -> list[dict[str, Any]]:
    """Showers active on `day`, strongest first."""
    out = [_public(s, day) for s in SHOWERS if _in_window(day, s["start"], s["end"])]
    return sorted(out, key=lambda s: (-s["zhr"], s["days_to_peak"]))


def best_shower(day: date) -> dict[str, Any] | None:
    """The strongest active shower (used to tag a session), or None."""
    active = active_showers(day)
    return active[0] if active else None
