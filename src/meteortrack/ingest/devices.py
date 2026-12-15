from __future__ import annotations

import platform
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class DeviceInfo:
    id: str
    label: str
    format: str
    source: str  # value to pass as StreamConfig.source


def default_device_format() -> str:
    sys = platform.system().lower()
    if "windows" in sys:
        return "dshow"
    if "darwin" in sys:
        return "avfoundation"
    return "v4l2"


def busy_device_guidance(error: Exception | str) -> str | None:
    msg = str(error).lower()
    markers = [
        "busy",
        "in use",
        "already in use",
        "permission denied",
        "could not open video device",
        "device or resource busy",
        "exclusive",
    ]
    if any(m in msg for m in markers):
        return (
            "Camera/device appears busy or inaccessible. If the camera is used by OBS/Zoom/Teams, "
            "close that app or select 'OBS Virtual Camera' as the source (raw sky scene), "
            "or use a network/platform URL source."
        )
    return None


def list_devices() -> list[DeviceInfo]:
    fmt = default_device_format()
    if fmt == "dshow":
        return _list_dshow()
    if fmt == "avfoundation":
        return _list_avfoundation()
    return _list_v4l2()


def _run_ffmpeg(args: list[str], timeout_s: int = 10) -> str:
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    try:
        proc = subprocess.run(
            [ffmpeg, *args],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except Exception:
        return ""
    # ffmpeg device listing writes to stderr
    return (proc.stderr or "") + "\n" + (proc.stdout or "")


def _list_dshow() -> list[DeviceInfo]:
    out = _run_ffmpeg(["-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"])
    devices: list[DeviceInfo] = []
    # Example: [dshow @ ...]  "Integrated Camera" (video)
    for m in re.finditer(r'"([^"]+)"\s+\((video)\)', out, flags=re.IGNORECASE):
        name = m.group(1).strip()
        devices.append(
            DeviceInfo(
                id=f"dshow:{name}",
                label=name,
                format="dshow",
                source=f"video={name}",
            )
        )
    # OBS Virtual Camera commonly appears by this name too.
    return devices


def _list_avfoundation() -> list[DeviceInfo]:
    out = _run_ffmpeg(["-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""])
    devices: list[DeviceInfo] = []
    in_video = False
    for line in out.splitlines():
        if "AVFoundation video devices" in line:
            in_video = True
            continue
        if "AVFoundation audio devices" in line:
            in_video = False
            continue
        if not in_video:
            continue
        m = re.search(r"\[(\d+)\]\s+(.+)$", line.strip())
        if m:
            idx = m.group(1)
            name = m.group(2).strip()
            devices.append(
                DeviceInfo(
                    id=f"avfoundation:{idx}",
                    label=name,
                    format="avfoundation",
                    source=idx,  # "0" or "0:none" depending on use; adapter can normalize
                )
            )
    return devices


def _list_v4l2() -> list[DeviceInfo]:
    devices: list[DeviceInfo] = []
    by_id = Path("/dev")
    for p in sorted(by_id.glob("video*")):
        devices.append(
            DeviceInfo(
                id=f"v4l2:{p.name}",
                label=p.name,
                format="v4l2",
                source=str(p),
            )
        )
    return devices
