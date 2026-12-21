from __future__ import annotations

import math
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

_DEG = math.pi / 180.0
_J2000 = 2451545.0
_HORIZON = -0.833  # standard sunrise/sunset altitude (refraction + solar radius)
_ASTRO = -18.0


def _jd(dt: datetime) -> float:
    return dt.timestamp() / 86400.0 + 2440587.5


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _sun_equatorial(jd: float) -> tuple[float, float, float]:
    """Return (RA degrees, declination degrees, equation of time minutes) for the Sun."""
    n = jd - _J2000
    t = n / 36525.0
    l0 = (280.46646 + t * (36000.76983 + t * 0.0003032)) % 360.0
    m = 357.52911 + t * (35999.05029 - 0.0001537 * t)
    e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
    mr = m * _DEG
    c = (
        math.sin(mr) * (1.914602 - t * (0.004817 + 0.000014 * t))
        + math.sin(2 * mr) * (0.019993 - 0.000101 * t)
        + math.sin(3 * mr) * 0.000289
    )
    true_long = l0 + c
    omega = 125.04 - 1934.136 * t
    app_long = true_long - 0.00569 - 0.00478 * math.sin(omega * _DEG)
    mean_obliq = 23.0 + (26.0 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60.0) / 60.0
    obliq = mean_obliq + 0.00256 * math.cos(omega * _DEG)
    decl = math.asin(math.sin(obliq * _DEG) * math.sin(app_long * _DEG)) / _DEG
    ra = (
        math.atan2(
            math.cos(obliq * _DEG) * math.sin(app_long * _DEG), math.cos(app_long * _DEG)
        )
        / _DEG
    ) % 360.0
    y = math.tan((obliq / 2.0) * _DEG) ** 2
    eqtime = (
        4.0
        * (
            y * math.sin(2 * l0 * _DEG)
            - 2 * e * math.sin(mr)
            + 4 * e * y * math.sin(mr) * math.cos(2 * l0 * _DEG)
            - 0.5 * y * y * math.sin(4 * l0 * _DEG)
            - 1.25 * e * e * math.sin(2 * mr)
        )
        / _DEG
    )
    return ra, decl, eqtime


def _solar_event(
    day: date, lat: float, lon: float, altitude: float, rising: bool
) -> datetime | None:
    """One solar crossing (rise or set) for the given altitude, or None."""
    if abs(lat) > 89.999:
        return None
    noon_dt = datetime.combine(day, time(12, tzinfo=UTC))
    decl, eqtime = _sun_equatorial(_jd(noon_dt))[1:]
    lat_r, dec_r = lat * _DEG, decl * _DEG
    denom = math.cos(lat_r) * math.cos(dec_r)
    if abs(denom) < 1e-12:
        return None
    cos_h = (math.sin(altitude * _DEG) - math.sin(lat_r) * math.sin(dec_r)) / denom
    if cos_h < -1.0 or cos_h > 1.0:
        return None
    h = math.acos(cos_h) / _DEG
    solar_noon_min = 720.0 - 4.0 * lon - eqtime
    minutes = solar_noon_min + (-4.0 * h if rising else 4.0 * h)
    return datetime.combine(day, time(0, tzinfo=UTC)) + timedelta(minutes=minutes)


def sun_times(day: date, lat: float, lon: float) -> dict[str, datetime | None]:
    return {
        "sunrise": _solar_event(day, lat, lon, _HORIZON, True),
        "sunset": _solar_event(day, lat, lon, _HORIZON, False),
        "dawn_astro": _solar_event(day, lat, lon, _ASTRO, True),
        "dusk_astro": _solar_event(day, lat, lon, _ASTRO, False),
    }


def sun_altitude(dt: datetime, lat: float, lon: float) -> float:
    """The Sun's altitude in degrees at an instant (handles polar day/night)."""
    jd = _jd(dt)
    ra, decl, _ = _sun_equatorial(jd)
    gmst = (280.46061837 + 360.98564736629 * (jd - _J2000)) % 360.0
    hour_angle = (gmst + lon - ra) * _DEG
    sin_alt = math.sin(lat * _DEG) * math.sin(decl * _DEG) + math.cos(lat * _DEG) * math.cos(
        decl * _DEG
    ) * math.cos(hour_angle)
    return math.degrees(math.asin(max(-1.0, min(1.0, sin_alt))))


def is_astronomically_dark(dt: datetime, lat: float, lon: float) -> bool:
    """True when the Sun is below -18 degrees (full astronomical darkness)."""
    return sun_altitude(dt, lat, lon) <= _ASTRO


def equatorial_altitude(
    dt: datetime, ra_deg: float, dec_deg: float, lat: float, lon: float
) -> float:
    """Altitude in degrees of a fixed equatorial position (radiant, star, ...)."""
    jd = _jd(dt)
    gmst = (280.46061837 + 360.98564736629 * (jd - _J2000)) % 360.0
    hour_angle = (gmst + lon - ra_deg) * _DEG
    sin_alt = math.sin(lat * _DEG) * math.sin(dec_deg * _DEG) + math.cos(lat * _DEG) * math.cos(
        dec_deg * _DEG
    ) * math.cos(hour_angle)
    return math.degrees(math.asin(max(-1.0, min(1.0, sin_alt))))


def _moon_equatorial(dt: datetime) -> tuple[float, float, float]:
    """Low-precision Moon: (RA degrees, Dec degrees, illuminated fraction 0..1)."""
    d = _jd(dt) - _J2000
    moon_long = (218.316 + 13.176396 * d) % 360.0
    anomaly = (134.963 + 13.064993 * d) % 360.0
    arg_lat = (93.272 + 13.229350 * d) % 360.0
    lam = (moon_long + 6.289 * math.sin(anomaly * _DEG)) % 360.0
    beta = 5.128 * math.sin(arg_lat * _DEG)
    eps = 23.4397 * _DEG
    lam_r, beta_r = lam * _DEG, beta * _DEG
    sin_dec = math.sin(beta_r) * math.cos(eps) + math.cos(beta_r) * math.sin(eps) * math.sin(
        lam_r
    )
    dec = math.asin(max(-1.0, min(1.0, sin_dec)))
    ra = math.atan2(
        math.sin(lam_r) * math.cos(eps) - math.tan(beta_r) * math.sin(eps), math.cos(lam_r)
    )
    # Sun's ecliptic longitude (low precision) for the elongation / phase.
    g = (357.529 + 0.98560028 * d) % 360.0
    q = (280.459 + 0.98564736 * d) % 360.0
    sun_long = (q + 1.915 * math.sin(g * _DEG) + 0.020 * math.sin(2 * g * _DEG)) % 360.0
    cos_elong = math.cos(beta_r) * math.cos((lam - sun_long) * _DEG)
    illum = (1.0 - cos_elong) / 2.0
    return math.degrees(ra) % 360.0, math.degrees(dec), max(0.0, min(1.0, illum))


def _moon_altitude(dt: datetime, lat: float, lon: float) -> float:
    ra, dec, _ = _moon_equatorial(dt)
    d = _jd(dt) - _J2000
    gmst = (280.46061837 + 360.98564736629 * d) % 360.0
    hour_angle = (gmst + lon - ra) * _DEG
    sin_alt = math.sin(lat * _DEG) * math.sin(dec * _DEG) + math.cos(lat * _DEG) * math.cos(
        dec * _DEG
    ) * math.cos(hour_angle)
    return math.degrees(math.asin(max(-1.0, min(1.0, sin_alt))))


def _moon_rise_set(
    start: datetime, end: datetime, lat: float, lon: float
) -> tuple[datetime | None, datetime | None]:
    if end <= start:
        return None, None
    step = timedelta(minutes=10)
    rise: datetime | None = None
    setting: datetime | None = None
    prev_t = start
    prev_alt = _moon_altitude(start, lat, lon)
    cur = start + step
    while cur <= end:
        alt = _moon_altitude(cur, lat, lon)
        if prev_alt < 0.0 <= alt and rise is None:
            frac = -prev_alt / (alt - prev_alt) if alt != prev_alt else 0.0
            rise = prev_t + frac * step
        elif prev_alt >= 0.0 > alt and setting is None:
            frac = prev_alt / (prev_alt - alt) if alt != prev_alt else 0.0
            setting = prev_t + frac * step
        prev_t, prev_alt = cur, alt
        cur += step
    return rise, setting


def night_info(day: date, lat: float, lon: float) -> dict[str, Any]:
    """Sun/moon/darkness summary for the night that starts on `day` (all UTC)."""
    tonight = sun_times(day, lat, lon)
    tomorrow = sun_times(day + timedelta(days=1), lat, lon)
    dark_start = tonight["dusk_astro"]
    dark_end = tomorrow["dawn_astro"]
    dark_hours = None
    if dark_start and dark_end and dark_end > dark_start:
        dark_hours = round((dark_end - dark_start).total_seconds() / 3600.0, 2)

    window_start = dark_start or tonight["sunset"] or datetime.combine(day, time(18), UTC)
    window_end = dark_end or tomorrow["sunrise"] or datetime.combine(
        day + timedelta(days=1), time(6), UTC
    )
    moonrise, moonset = _moon_rise_set(window_start, window_end, lat, lon)
    midpoint = window_start + (window_end - window_start) / 2
    _, _, illum = _moon_equatorial(midpoint)

    return {
        "date": day.isoformat(),
        "latitude": lat,
        "longitude": lon,
        "sunset": _iso(tonight["sunset"]),
        "sunrise": _iso(tomorrow["sunrise"]),
        "dark_start": _iso(dark_start),
        "dark_end": _iso(dark_end),
        "dark_hours": dark_hours,
        "moon_illumination": round(illum, 4),
        "moonrise": _iso(moonrise),
        "moonset": _iso(moonset),
    }
