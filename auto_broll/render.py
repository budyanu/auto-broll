"""ffmpeg rendering: normalise each insert into a segment, then overlay onto the main video."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .media import probe
from .plan_io import Plan, PlannedInsert


class RenderError(Exception):
    pass


FINAL_VIDEO_ARGS = ["-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p"]
SEGMENT_VIDEO_ARGS = ["-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-pix_fmt", "yuv420p"]


def _ffmpeg(args: list[str]) -> None:
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError as e:
        raise RenderError("ffmpeg не знайдено. Встанови ffmpeg і додай його в PATH.") from e
    if res.returncode != 0:
        tail = "\n".join(res.stderr.strip().splitlines()[-20:])
        raise RenderError(f"ffmpeg завершився з помилкою:\n{tail}")


def _segment(ins: PlannedInsert, w: int, h: int, fps: float, out: Path) -> None:
    length = round(ins.end - ins.start, 3)
    inputs, chains, labels = [], [], []
    for k, p in enumerate(ins.pieces):
        inputs += ["-ss", f"{p.from_:.3f}", "-to", f"{p.to:.3f}", "-i", str(p.file)]
        chains.append(
            f"[{k}:v]setpts=(PTS-STARTPTS)/{p.speed:.6f},"
            f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
            f"fps={fps:.6f},setsar=1,format=yuv420p[p{k}]"
        )
        labels.append(f"[p{k}]")
    graph = ";".join(chains) + ";" + "".join(labels) + (
        f"concat=n={len(labels)}:v=1:a=0,tpad=stop_mode=clone:stop_duration={length:.3f},"
        f"trim=duration={length:.3f},setpts=PTS-STARTPTS[v]"
    )
    _ffmpeg([*inputs, "-filter_complex", graph, "-map", "[v]", "-an", *SEGMENT_VIDEO_ARGS, str(out)])


def render(plan: Plan, root: Path, out: Path, workdir: Path) -> None:
    info = probe(plan.source)
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        segs: list[tuple[PlannedInsert, Path]] = []
        for n, ins in enumerate(i for i in plan.inserts if i.pieces):
            seg = workdir / f"seg_{n:03d}.mp4"
            _segment(ins, info.width, info.height, info.fps, seg)
            segs.append((ins, seg))

        args = ["-i", str(plan.source)]
        for _, seg in segs:
            args += ["-i", str(seg)]
        audio = ["-map", "0:a?", "-c:a", "aac", "-b:a", "192k"]
        tmp_out = out.with_name(out.stem + ".rendering" + out.suffix)
        if not segs:
            args += ["-map", "0:v", *audio]
        else:
            chains, base = [], "[0:v]"
            for k, (ins, _) in enumerate(segs, start=1):
                chains.append(f"[{k}:v]setpts=PTS-STARTPTS+{ins.start:.3f}/TB[s{k}]")
                chains.append(f"{base}[s{k}]overlay=eof_action=pass:"
                              f"enable='between(t,{ins.start:.3f},{ins.end:.3f})'[o{k}]")
                base = f"[o{k}]"
            graph = ";".join(chains)
            args += ["-filter_complex", graph, "-map", base, *audio]
        _ffmpeg([*args, *FINAL_VIDEO_ARGS, "-movflags", "+faststart", str(tmp_out)])
        try:
            tmp_out.replace(out)
        except PermissionError as e:
            raise RenderError(f"Не можу перезаписати {out.name}: файл відкритий у плеєрі або іншій програмі. "
                              f"Закрий його і запусти ще раз.") from e
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
        tmp_out_path = out.with_name(out.stem + ".rendering" + out.suffix)
        tmp_out_path.unlink(missing_ok=True)
