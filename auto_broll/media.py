"""ffprobe wrapper."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path


class MediaError(Exception):
    pass


@dataclass(frozen=True)
class MediaInfo:
    width: int
    height: int
    fps: float
    duration: float
    has_audio: bool


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def probe(path: Path) -> MediaInfo:
    path = Path(path)
    try:
        res = _run(["ffprobe", "-v", "error", "-print_format", "json",
                    "-show_streams", "-show_format", str(path)])
    except FileNotFoundError as e:
        raise MediaError("ffprobe не знайдено. Встанови ffmpeg і додай його в PATH.") from e
    if res.returncode != 0:
        raise MediaError(f"Не вдалося прочитати {path.name}: {res.stderr.strip()[:300]}")
    data = json.loads(res.stdout or "{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise MediaError(f"У файлі {path.name} нема відеопотоку")
    fps = 0.0
    for key in ("avg_frame_rate", "r_frame_rate"):
        try:
            fr = Fraction(video.get(key, "0/1"))
        except (ValueError, ZeroDivisionError):
            continue
        if fr > 0:
            fps = float(fr)
            break
    dur = data.get("format", {}).get("duration") or video.get("duration")
    try:
        duration = float(dur)
    except (TypeError, ValueError) as e:
        raise MediaError(f"Не вдалося визначити тривалість {path.name}") from e
    # Respect rotation metadata (phones often store portrait as rotated landscape)
    w, h = int(video["width"]), int(video["height"])
    rot = 0
    for sd in video.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(float(sd["rotation"]))
    rot = int(video.get("tags", {}).get("rotate", rot) or rot)
    if abs(rot) % 180 == 90:
        w, h = h, w
    return MediaInfo(w, h, fps or 30.0, duration,
                     any(s.get("codec_type") == "audio" for s in streams))
