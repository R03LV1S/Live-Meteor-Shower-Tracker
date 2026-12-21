from __future__ import annotations

import math
from datetime import datetime
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

_WGS84_A = 6378137.0
_WGS84_F = 1 / 298.257223563
_WGS84_E2 = _WGS84_F * (2 - _WGS84_F)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CameraView(StrictModel):
    """Where a camera is and where it points (pinhole approximation)."""

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    altitude_m: float = Field(default=0.0, ge=-500, le=9000)
    azimuth_deg: float = Field(ge=0, lt=360)
    center_altitude_deg: float = Field(ge=-10, le=90)
    fov_width_deg: float = Field(gt=0, le=180)
    fov_height_deg: float = Field(gt=0, le=180)


class TriangulationRequest(StrictModel):
    event_a: str = Field(min_length=1, max_length=128)
    event_b: str = Field(min_length=1, max_length=128)
    camera_a: CameraView
    camera_b: CameraView


def geodetic_to_ecef(lat_deg: float, lon_deg: float, alt_m: float) -> np.ndarray:
    lat, lon = math.radians(lat_deg), math.radians(lon_deg)
    n = _WGS84_A / math.sqrt(1 - _WGS84_E2 * math.sin(lat) ** 2)
    return np.array(
        [
            (n + alt_m) * math.cos(lat) * math.cos(lon),
            (n + alt_m) * math.cos(lat) * math.sin(lon),
            (n * (1 - _WGS84_E2) + alt_m) * math.sin(lat),
        ]
    )


def enu_basis(lat_deg: float, lon_deg: float) -> np.ndarray:
    """Rows are east, north, up unit vectors in ECEF."""
    lat, lon = math.radians(lat_deg), math.radians(lon_deg)
    east = np.array([-math.sin(lon), math.cos(lon), 0.0])
    north = np.array(
        [-math.sin(lat) * math.cos(lon), -math.sin(lat) * math.sin(lon), math.cos(lat)]
    )
    up = np.array([math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)])
    return np.vstack([east, north, up])


def az_alt_to_enu(az_deg: float, alt_deg: float) -> np.ndarray:
    az, alt = math.radians(az_deg), math.radians(alt_deg)
    return np.array(
        [math.sin(az) * math.cos(alt), math.cos(az) * math.cos(alt), math.sin(alt)]
    )


def pixel_to_az_alt(
    camera: CameraView, x: float, y: float, frame_w: int, frame_h: int
) -> tuple[float, float]:
    """Pinhole mapping: pixel -> azimuth/altitude of the ray."""
    if frame_w <= 0 or frame_h <= 0:
        raise ValueError("frame size must be positive")
    dx_deg = (float(x) / frame_w - 0.5) * camera.fov_width_deg
    dy_deg = (0.5 - float(y) / frame_h) * camera.fov_height_deg
    cos_alt = max(math.cos(math.radians(camera.center_altitude_deg)), 0.1)
    az = (camera.azimuth_deg + dx_deg / cos_alt) % 360.0
    alt = max(-89.0, min(89.9, camera.center_altitude_deg + dy_deg))
    return az, alt


def closest_approach(
    origin_a: np.ndarray, dir_a: np.ndarray, origin_b: np.ndarray, dir_b: np.ndarray
) -> dict[str, Any] | None:
    """Midpoint of the closest points of two rays (None when parallel)."""
    w0 = origin_a - origin_b
    b = float(dir_a @ dir_b)
    d = float(dir_a @ w0)
    e = float(dir_b @ w0)
    denom = 1.0 - b * b
    if denom < 1e-9:
        return None
    s = (b * e - d) / denom
    t = (e - b * d) / denom
    p1 = origin_a + s * dir_a
    p2 = origin_b + t * dir_b
    return {
        "point": (p1 + p2) / 2.0,
        "miss_m": float(np.linalg.norm(p1 - p2)),
        "convergence_deg": math.degrees(math.acos(max(-1.0, min(1.0, b)))),
        "s": float(s),
        "t": float(t),
    }


def triangulate_pair(
    camera_a: CameraView,
    camera_b: CameraView,
    point_a: tuple[float, float],
    point_b: tuple[float, float],
    frame_a: tuple[int, int],
    frame_b: tuple[int, int],
) -> dict[str, Any]:
    """Triangulate one corresponding point seen by two cameras."""
    lat0 = (camera_a.latitude + camera_b.latitude) / 2.0
    lon0 = (camera_a.longitude + camera_b.longitude) / 2.0
    alt0 = (camera_a.altitude_m + camera_b.altitude_m) / 2.0
    ref = enu_basis(lat0, lon0)
    ref_ecef = geodetic_to_ecef(lat0, lon0, alt0)

    def origin(cam: CameraView) -> np.ndarray:
        return ref @ (geodetic_to_ecef(cam.latitude, cam.longitude, cam.altitude_m) - ref_ecef)

    def direction(cam: CameraView, px: tuple[float, float], frame: tuple[int, int]) -> np.ndarray:
        az, alt = pixel_to_az_alt(cam, px[0], px[1], frame[0], frame[1])
        cam_basis = enu_basis(cam.latitude, cam.longitude)
        ecef = cam_basis.T @ az_alt_to_enu(az, alt)
        return ref @ ecef

    o1, o2 = origin(camera_a), origin(camera_b)
    d1 = direction(camera_a, point_a, frame_a)
    d2 = direction(camera_b, point_b, frame_b)
    hit = closest_approach(o1, d1, o2, d2)
    if hit is None:
        raise ValueError("the two rays are parallel")
    if hit["s"] <= 0 or hit["t"] <= 0:
        raise ValueError("the rays meet behind a camera")
    e, n, u = hit["point"]
    lat = lat0 + math.degrees(n / 6371000.0)
    lon = lon0 + math.degrees(e / (6371000.0 * math.cos(math.radians(lat0))))
    return {
        "latitude": round(lat, 6),
        "longitude": round(lon, 6),
        "altitude_m": round(alt0 + u, 1),
        "miss_distance_m": round(hit["miss_m"], 1),
        "convergence_angle_deg": round(hit["convergence_deg"], 2),
        "baseline_m": round(float(np.linalg.norm(o1 - o2)), 1),
    }


def record_points(rec: dict[str, Any]) -> tuple[tuple[float, float], tuple[float, float]]:
    b = rec.get("bbox_or_line")
    if (
        isinstance(b, (list, tuple))
        and len(b) == 2
        and all(isinstance(p, (list, tuple)) and len(p) >= 2 for p in b)
    ):
        return (float(b[0][0]), float(b[0][1])), (float(b[1][0]), float(b[1][1]))
    if isinstance(b, (list, tuple)) and len(b) == 4 and all(
        isinstance(v, (int, float)) for v in b
    ):
        x, y, w, h = (float(v) for v in b)
        return (x, y), (x + w, y + h)
    raise ValueError("event has no usable streak geometry")


def record_frame_size(rec: dict[str, Any]) -> tuple[int, int]:
    vs = (rec.get("raw") or {}).get("video_size")
    if isinstance(vs, (list, tuple)) and len(vs) == 2:
        try:
            w, h = int(vs[0]), int(vs[1])
        except (TypeError, ValueError):
            w = h = 0
        if w > 0 and h > 0:
            return w, h
    raise ValueError("event has no video size")


def _parse_time(rec: dict[str, Any]) -> datetime | None:
    ts = rec.get("occurred_at_utc")
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


def triangulate_events(
    rec_a: dict[str, Any],
    rec_b: dict[str, Any],
    camera_a: CameraView,
    camera_b: CameraView,
) -> dict[str, Any]:
    """Pair two event records and triangulate the streak start and end."""
    start_a, end_a = record_points(rec_a)
    start_b, end_b = record_points(rec_b)
    frame_a, frame_b = record_frame_size(rec_a), record_frame_size(rec_b)
    start = triangulate_pair(camera_a, camera_b, start_a, start_b, frame_a, frame_b)
    end = triangulate_pair(camera_a, camera_b, end_a, end_b, frame_a, frame_b)
    ta, tb = _parse_time(rec_a), _parse_time(rec_b)
    delta = abs((ta - tb).total_seconds()) if ta and tb else None
    length_km = None
    if start and end:
        p1 = geodetic_to_ecef(start["latitude"], start["longitude"], start["altitude_m"])
        p2 = geodetic_to_ecef(end["latitude"], end["longitude"], end["altitude_m"])
        length_km = round(float(np.linalg.norm(p2 - p1)) / 1000.0, 2)
    return {
        "event_a": rec_a.get("event_id"),
        "event_b": rec_b.get("event_id"),
        "time_delta_s": round(delta, 2) if delta is not None else None,
        "start": start,
        "end": end,
        "track_length_km": length_km,
    }
