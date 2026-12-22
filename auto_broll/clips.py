"""Choosing concrete clip segments for each insert."""
from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .library import Folder, LibraryError

log = logging.getLogger(__name__)

EDGE_MARGIN = 0.5
MIN_SPEED = 0.8
MIN_USABLE = 0.1  # clips shorter than this are treated as unusable


@dataclass(frozen=True)
class Piece:
    file: Path
    from_: float
    to: float
    speed: float

    @property
    def length(self) -> float:
        return (self.to - self.from_) / self.speed


class ClipPicker:
    def __init__(self, folders: dict[str, Folder], fallback: str, rng: random.Random,
                 duration_of: Callable[[Path], float | None]):
        self.folders = folders
        self.fallback = fallback
        self.rng = rng
        self._duration_of = duration_of
        self._durations: dict[Path, float | None] = {}
        self.used: set[Path] = set()

    def duration(self, clip: Path) -> float | None:
        if clip not in self._durations:
            d = self._duration_of(clip)
            if d is None or d < MIN_USABLE:
                log.warning("Пропускаю кліп, який не вдалося прочитати: %s", clip)
                d = None
            self._durations[clip] = d
        return self._durations[clip]

    def mark_used(self, clip: Path) -> None:
        self.used.add(clip)

    def _valid(self, folder: str) -> list[Path]:
        f = self.folders.get(folder)
        return [c for c in (f.clips if f else []) if self.duration(c) is not None]

    def _candidates(self, folder: str) -> list[Path]:
        for name, unused_only in ((folder, True), (self.fallback, True),
                                  (folder, False), (self.fallback, False)):
            pool = [c for c in self._valid(name) if not (unused_only and c in self.used)]
            if pool:
                return pool
        raise LibraryError(f"Нема жодного придатного кліпу ні в '{folder}', ні в '{self.fallback}'")

    def pick(self, folder: str, length: float) -> list[Piece]:
        pieces: list[Piece] = []
        remaining = length
        while remaining > 1e-6:
            clip = self.rng.choice(self._candidates(folder))
            self.used.add(clip)
            dur = self.duration(clip)
            margin = EDGE_MARGIN if dur > 2 * EDGE_MARGIN else 0.0
            avail = dur - 2 * margin
            if avail >= remaining:
                start = round(self.rng.uniform(margin, dur - margin - remaining), 3)
                pieces.append(Piece(clip, start, round(start + remaining, 3), 1.0))
                remaining = 0.0
            elif avail >= remaining * MIN_SPEED:
                pieces.append(Piece(clip, margin, round(margin + avail, 3), avail / remaining))
                remaining = 0.0
            else:
                pieces.append(Piece(clip, margin, round(margin + avail, 3), 1.0))
                remaining -= avail
        return pieces
