import pytest
from auto_broll.transcribe import transcribe, Word


def _engine(calls):
    def eng(video, model, lang):
        calls.append((video, model, lang))
        return [("привіт", 0.0, 0.4), ("світ", 0.5, 0.9)]
    return eng


def test_transcribe_uses_engine_and_writes_cache(tmp_path):
    v = tmp_path / "v.mp4"; v.write_bytes(b"abc")
    cache = tmp_path / "out" / "transcript.json"
    calls = []
    words = transcribe(v, cache, "large-v3", "auto", engine=_engine(calls))
    assert words == [Word(0, "привіт", 0.0, 0.4), Word(1, "світ", 0.5, 0.9)]
    assert cache.exists() and len(calls) == 1
    assert "привіт" in cache.read_text(encoding="utf-8")


def test_transcribe_cache_hit_skips_engine(tmp_path):
    v = tmp_path / "v.mp4"; v.write_bytes(b"abc")
    cache = tmp_path / "transcript.json"
    first = transcribe(v, cache, "m", "auto", engine=_engine([]))

    def boom(*a):
        raise AssertionError("engine must not be called")
    assert transcribe(v, cache, "m", "auto", engine=boom) == first


def test_transcribe_cache_invalidated_on_change(tmp_path):
    v = tmp_path / "v.mp4"; v.write_bytes(b"abc")
    cache = tmp_path / "transcript.json"
    transcribe(v, cache, "m", "auto", engine=_engine([]))
    v.write_bytes(b"abcd")
    calls = []
    transcribe(v, cache, "m", "auto", engine=_engine(calls))
    assert len(calls) == 1


def test_strips_whitespace_and_drops_empty(tmp_path):
    v = tmp_path / "v.mp4"; v.write_bytes(b"abc")
    eng = lambda *a: [(" так,", 0.0, 0.2), ("  ", 0.2, 0.3), ("ні", 0.3, 0.5)]
    words = transcribe(v, tmp_path / "t.json", "m", "auto", engine=eng)
    assert [w.text for w in words] == ["так,", "ні"]
    assert [w.index for w in words] == [0, 1]
