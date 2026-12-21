from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from meteortrack.astronomy import equatorial_altitude


def estimate_zhr(
    *,
    count: int,
    hours: float | None,
    radiant_alt_deg: float | None,
    limiting_mag: float | None,
    population_index: float = 2.5,
) -> float | None:
    """Zenithal Hourly Rate: ZHR = N / T / sin(h) * r^(6.5 - lm)."""
    if limiting_mag is None or hours is None or radiant_alt_deg is None:
        return None
    if count < 0 or hours <= 0:
        return None
    sin_h = math.sin(math.radians(radiant_alt_deg))
    if sin_h <= 0.05:  # radiant at/below the horizon: no meaningful rate
        return None
    return round(
        count / hours / sin_h * population_index ** (6.5 - float(limiting_mag)),
        1,
    )


def estimate_for_records(
    records: list[dict[str, Any]],
    *,
    shower: dict[str, Any] | None = None,
    observer: dict[str, Any] | None = None,
    population_index: float = 2.5,
) -> dict[str, Any]:
    observer = observer or {}
    times = sorted(
        datetime.fromisoformat(str(r["occurred_at_utc"]).replace("Z", "+00:00"))
        for r in records
        if r.get("occurred_at_utc")
    )
    hours = None
    if len(times) >= 2:
        hours = max((times[-1] - times[0]).total_seconds() / 3600.0, 1.0 / 60.0)

    altitude = None
    if shower and shower.get("radiant_ra_deg") is not None and times:
        lat, lon = observer.get("latitude"), observer.get("longitude")
        if lat is not None and lon is not None:
            mid = times[0] + (times[-1] - times[0]) / 2 if len(times) >= 2 else times[0]
            altitude = equatorial_altitude(
                mid,
                float(shower["radiant_ra_deg"]),
                float(shower["radiant_dec_deg"]),
                float(lat),
                float(lon),
            )

    limiting = observer.get("limiting_magnitude")
    zhr = estimate_zhr(
        count=len(records),
        hours=hours,
        radiant_alt_deg=altitude,
        limiting_mag=limiting,
        population_index=population_index,
    )
    return {
        "count": len(records),
        "effective_hours": round(hours, 3) if hours is not None else None,
        "radiant_altitude_deg": round(altitude, 1) if altitude is not None else None,
        "limiting_magnitude": limiting,
        "population_index": population_index,
        "zhr": zhr,
        "shower": shower,
    }
