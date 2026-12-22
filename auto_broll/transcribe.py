"""Speech-to-text with word timestamps, cached by file hash."""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

Engine = Callable[[Path, str, str], list[tuple[str, float, float]]]


@dataclass(frozen=True)
class Word:
    index: int
    text: str
    start: float
    end: float


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


_MODELS: dict[tuple[str, str, str], object] = {}


def _cuda_available() -> bool:
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def _run_whisper(video: Path, model_name: str, language: str, device: str,
                 compute_type: str) -> list[tuple[str, float, float]]:
    from faster_whisper import WhisperModel  # lazy: heavy import
    key = (model_name, device, compute_type)
    if key not in _MODELS:  # reuse the loaded model across videos in one batch
        _MODELS[key] = WhisperModel(model_name, device=device, compute_type=compute_type)
    segments, _ = _MODELS[key].transcribe(str(video), language=None if language == "auto" else language,
                                          word_timestamps=True, vad_filter=True)
    out = []
    for seg in segments:  # generator: decoding errors surface here, inside the try below
        for w in seg.words or []:
            out.append((w.word, float(w.start), float(w.end)))
    return out


def whisper_engine(video: Path, model_name: str, language: str) -> list[tuple[str, float, float]]:
    if _cuda_available():
        try:
            return _run_whisper(video, model_name, language, "cuda", "float16")
        except Exception as e:  # driver present but CUDA 12 / cuDNN 9 runtime missing, etc.
            log.warning("GPU недоступна для Whisper (%s) — працюю на процесорі", str(e).splitlines()[0][:120])
    return _run_whisper(video, model_name, language, "cpu", "int8")


def transcribe(video: Path, cache: Path, model_name: str, language: str,
               engine: Engine | None = None) -> list[Word]:
    video, cache = Path(video), Path(cache)
    digest = f"{file_sha256(video)}|{model_name}|{language}"
    if cache.is_file():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if data.get("sha256") == digest:
                return [Word(**w) for w in data["words"]]
        except (ValueError, KeyError, TypeError):
            pass
    raw = (engine or whisper_engine)(video, model_name, language)
    words: list[Word] = []
    for text, start, end in raw:
        text = text.strip()
        if not text:
            continue
        words.append(Word(len(words), text, round(float(start), 3), round(float(end), 3)))
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"sha256": digest, "words": [asdict(w) for w in words]},
                                ensure_ascii=False, indent=1), encoding="utf-8")
    return words
