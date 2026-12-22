import pytest
from pathlib import Path
from auto_broll.config import load_config, DENSITY_PRESETS
from auto_broll.library import Folder
from auto_broll.transcribe import Word
from auto_broll.validate import RawInsert, Insert, PlanError, fix_plan, clamp_and_dedupe

WORDS = [Word(i, f"w{i}", i * 0.5, i * 0.5 + 0.5) for i in range(20)]
DUR = 10.0
FOLDERS = {n: Folder(n, "", [Path(f"{n}.mp4")]) for n in ("подорож", "гроші", "загальне")}


@pytest.fixture
def cfg(tmp_path):
    p = tmp_path / "c.yaml"; p.write_text("{}", encoding="utf-8")
    return load_config(p)


def test_unknown_folder_raises(cfg):
    with pytest.raises(PlanError, match="нема"):
        fix_plan([RawInsert(4, 6, "нема", "")], WORDS, FOLDERS, cfg, DUR)


def test_bad_indices_raise(cfg):
    with pytest.raises(PlanError):
        fix_plan([RawInsert(4, 99, "гроші", "")], WORDS, FOLDERS, cfg, DUR)
    with pytest.raises(PlanError):
        fix_plan([RawInsert(6, 4, "гроші", "")], WORDS, FOLDERS, cfg, DUR)


def test_word_indices_to_seconds(cfg):
    out = fix_plan([RawInsert(4, 6, "гроші", "r")], WORDS, FOLDERS, cfg, DUR)
    assert out == [Insert(2.0, 3.5, "гроші", "r")]


def test_clipped_to_hook_and_outro(cfg):
    out = fix_plan([RawInsert(0, 5, "гроші", ""), RawInsert(15, 19, "подорож", "")],
                   WORDS, FOLDERS, cfg, DUR)
    assert out[0].start == 1.5 and out[0].end == 3.0
    assert out[-1].end == 8.5


def test_overlap_resolved(cfg):
    out = fix_plan([RawInsert(4, 7, "гроші", ""), RawInsert(6, 9, "подорож", "")],
                   WORDS, FOLDERS, cfg, DUR)
    assert out[0].end <= out[1].start
    assert out[1].start == 4.0


def test_long_insert_split(cfg):
    out = fix_plan([RawInsert(4, 11, "гроші", "")], WORDS, FOLDERS, cfg, DUR)  # 2.0–6.0
    assert len(out) >= 2
    bounds = {w.start for w in WORDS} | {w.end for w in WORDS}
    for ins in out:
        assert ins.end - ins.start <= 2.0 + 1e-9
        assert ins.start in bounds and ins.end in bounds
        assert ins.folder == "гроші"
    assert out[0].start == 2.0 and out[-1].end == 6.0


def test_short_insert_extended_or_dropped(cfg):
    out = fix_plan([RawInsert(4, 4, "гроші", "")], WORDS, FOLDERS, cfg, DUR)  # 0.5s
    assert len(out) == 1 and out[0].end - out[0].start >= 1.0
    # wedged between two inserts with no room -> dropped
    out = fix_plan([RawInsert(3, 5, "гроші", ""), RawInsert(6, 6, "подорож", ""),
                    RawInsert(7, 9, "гроші", "")], WORDS, FOLDERS, cfg, DUR)
    assert [i.folder for i in out] == ["гроші", "гроші"]


def test_same_folder_adjacent_gets_fallback(cfg):
    out = fix_plan([RawInsert(4, 6, "гроші", ""), RawInsert(7, 9, "гроші", "")],
                   WORDS, FOLDERS, cfg, DUR)
    assert [i.folder for i in out] == ["гроші", "загальне"]


def test_empty_words_returns_empty(cfg):
    assert fix_plan([], [], FOLDERS, cfg, DUR) == []


def test_video_shorter_than_holds_returns_empty(cfg):
    w = [Word(0, "a", 0.0, 0.5), Word(1, "b", 0.5, 1.0)]
    assert fix_plan([RawInsert(0, 1, "гроші", "")], w, FOLDERS, cfg, 2.5) == []


def test_clamp_and_dedupe_seconds(cfg):
    out = clamp_and_dedupe([Insert(0.2, 2.5, "a", ""), Insert(2.0, 3.0, "b", ""),
                            Insert(9.0, 9.9, "c", "")], cfg, DUR)
    assert [(i.start, i.end) for i in out] == [(1.5, 2.5), (2.5, 3.0)]
