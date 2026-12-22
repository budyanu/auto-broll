"""Scanning the B-roll library (нарізки/<папка>/...)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .config import read_text_any

VIDEO_EXTS: frozenset[str] = frozenset({".mp4", ".mov", ".mkv", ".webm", ".m4v"})
LIBRARY_DIR = "нарізки"
DESCRIPTION_FILE = "опис.txt"


class LibraryError(Exception):
    pass


@dataclass
class Folder:
    name: str
    description: str
    clips: list[Path] = field(default_factory=list)


def is_video(p: Path) -> bool:
    return p.is_file() and p.suffix.lower() in VIDEO_EXTS and not p.name.startswith(".")


def scan_library(root: Path, fallback: str) -> dict[str, Folder]:
    lib_dir = Path(root) / LIBRARY_DIR
    if not lib_dir.is_dir():
        raise LibraryError(f"Не знайдено папку з нарізками: {lib_dir}")
    folders: dict[str, Folder] = {}
    for d in sorted(p for p in lib_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
        desc_file = d / DESCRIPTION_FILE
        desc = read_text_any(desc_file).strip() if desc_file.is_file() else ""
        clips = sorted((p for p in d.iterdir() if is_video(p)), key=lambda p: p.name.lower())
        folders[d.name] = Folder(d.name, desc, clips)
    fb = folders.get(fallback)
    if fb is None or not fb.clips:
        raise LibraryError(
            f"Запасна папка '{fallback}' відсутня або порожня в {lib_dir}. Додай туди хоча б кілька кліпів."
        )
    return folders
