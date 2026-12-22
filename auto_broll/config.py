"""Loading config.yaml and density presets."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml


class ConfigError(Exception):
    pass


def read_text_any(path: Path) -> str:
    """Read a user-edited text file: UTF-8 (with or without BOM), falling back to Windows cp1251."""
    raw = Path(path).read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1251", errors="replace")


@dataclass(frozen=True)
class Density:
    share_min: float
    share_max: float
    len_min: float
    len_max: float
    len_cap: float


DENSITY_PRESETS: dict[str, Density] = {
    "rare": Density(0.15, 0.25, 2.0, 3.0, 3.0),
    "medium": Density(0.35, 0.45, 1.5, 3.0, 3.0),
    "aggressive": Density(0.60, 0.70, 1.0, 2.0, 2.5),
}


@dataclass
class Config:
    root: Path
    api_key: str
    model: str
    whisper_model: str
    language: str
    density: Density
    density_name: str
    fallback_folder: str
    hook_hold: float
    outro_hold: float


def load_config(path: Path) -> Config:
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"Не знайдено конфіг: {path}")
    data = yaml.safe_load(read_text_any(path)) or {}
    if not isinstance(data, dict):
        raise ConfigError("config.yaml має бути словником ключ: значення")
    density_name = str(data.get("density", "aggressive"))
    if density_name not in DENSITY_PRESETS:
        raise ConfigError(
            f"Невідомий density '{density_name}'. Доступні: {', '.join(DENSITY_PRESETS)}"
        )
    api_key = str(data.get("anthropic_api_key") or "") or os.environ.get("ANTHROPIC_API_KEY", "")
    return Config(
        root=path.resolve().parent,
        api_key=api_key,
        model=str(data.get("model", "claude-sonnet-5-5")),
        whisper_model=str(data.get("whisper_model", "large-v3")),
        language=str(data.get("language", "auto")),
        density=DENSITY_PRESETS[density_name],
        density_name=density_name,
        fallback_folder=str(data.get("fallback_folder", "загальне")),
        hook_hold=float(data.get("hook_hold", 1.5)),
        outro_hold=float(data.get("outro_hold", 1.5)),
    )
