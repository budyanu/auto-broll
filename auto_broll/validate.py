"""Validation and auto-repair of Claude's insert plan."""
from __future__ import annotations

from dataclasses import dataclass, replace

from .config import Config
from .library import Folder
from .transcribe import Word

EPS = 1e-6
ADJACENT_GAP = 0.05


class PlanError(Exception):
    pass


@dataclass(frozen=True)
class RawInsert:
    start_word: int
    end_word: int
    folder: str
    reason: str


@dataclass(frozen=True)
class Insert:
    start: float
    end: float
    folder: str
    reason: str


def window(cfg: Config, duration: float) -> tuple[float, float]:
    return cfg.hook_hold, duration - cfg.outro_hold


def clamp_and_dedupe(inserts: list[Insert], cfg: Config, duration: float) -> list[Insert]:
    """Clamp to the [hook, duration-outro] window, sort, and cut overlaps (later insert yields)."""
    lo, hi = window(cfg, duration)
    out: list[Insert] = []
    for ins in sorted(inserts, key=lambda i: (i.start, i.end)):
        s, e = max(ins.start, lo), min(ins.end, hi)
        if out and s < out[-1].end:
            s = out[-1].end
        if e - s > EPS:
            out.append(replace(ins, start=round(s, 3), end=round(e, 3)))
    return out


def _check(raw: list[RawInsert], words: list[Word], folders: dict[str, Folder]) -> None:
    problems = []
    for n, r in enumerate(raw):
        if r.folder not in folders:
            problems.append(f"вставка #{n}: папки '{r.folder}' не існує")
        if not (0 <= r.start_word < len(words)) or not (0 <= r.end_word < len(words)):
            problems.append(f"вставка #{n}: індекси слів {r.start_word}–{r.end_word} поза межами 0–{len(words) - 1}")
        elif r.start_word > r.end_word:
            problems.append(f"вставка #{n}: start_word {r.start_word} > end_word {r.end_word}")
    if problems:
        raise PlanError("; ".join(problems))


def _split(ins: Insert, bounds: list[float], cfg: Config) -> list[Insert]:
    d = cfg.density
    if ins.end - ins.start <= d.len_cap + EPS:
        return [ins]
    parts, cur = [], ins.start
    while ins.end - cur > d.len_cap + EPS:
        cands = [b for b in bounds if cur + d.len_min - EPS <= b <= cur + d.len_max + EPS and b < ins.end - EPS]
        b = max(cands) if cands else round(cur + d.len_max, 3)
        parts.append(replace(ins, start=cur, end=b))
        cur = b
    parts.append(replace(ins, start=cur, end=ins.end))
    return parts


def _extend_short(tagged: list[tuple[int, Insert]], words: list[Word], cfg: Config,
                  duration: float) -> list[tuple[int, Insert]]:
    """Grow too-short inserts to len_min along word boundaries without overlapping neighbours."""
    lo, hi = window(cfg, duration)
    ends = sorted({w.end for w in words})
    starts = sorted({w.start for w in words}, reverse=True)
    out: list[tuple[int, Insert]] = []
    for i, (gid, ins) in enumerate(tagged):
        need = cfg.density.len_min
        if ins.end - ins.start >= need - EPS:
            out.append((gid, ins))
            continue
        prev_end = out[-1][1].end if out else lo
        next_start = tagged[i + 1][1].start if i + 1 < len(tagged) else hi
        s, e = ins.start, ins.end
        for b in ends:
            if e - s >= need - EPS:
                break
            if e < b <= min(next_start, hi) + EPS:
                e = b
        for b in starts:
            if e - s >= need - EPS:
                break
            if max(prev_end, lo) - EPS <= b < s:
                s = b
        if e - s >= need - EPS:
            out.append((gid, replace(ins, start=s, end=e)))
    return out


def fix_plan(raw: list[RawInsert], words: list[Word], folders: dict[str, Folder],
             cfg: Config, duration: float) -> list[Insert]:
    lo, hi = window(cfg, duration)
    if not words or hi - lo <= EPS:
        return []
    _check(raw, words, folders)
    items = [Insert(words[r.start_word].start, words[r.end_word].end, r.folder, r.reason) for r in raw]
    items = clamp_and_dedupe(items, cfg, duration)

    # tag each piece with the id of the Claude insert it came from (split parts share an id)
    bounds = sorted({w.start for w in words} | {w.end for w in words})
    tagged: list[tuple[int, Insert]] = []
    for gid, ins in enumerate(items):
        tagged += [(gid, p) for p in _split(ins, bounds, cfg)]

    result: list[Insert] = []
    prev_gid = None
    for gid, ins in _extend_short(tagged, words, cfg, duration):
        if (result and gid != prev_gid and ins.folder == result[-1].folder
                and ins.folder != cfg.fallback_folder
                and ins.start - result[-1].end < ADJACENT_GAP):
            ins = replace(ins, folder=cfg.fallback_folder)
        result.append(ins)
        prev_gid = gid
    return result
