import random
from pathlib import Path

import pytest
from auto_broll.clips import ClipPicker, Piece
from auto_broll.library import Folder, LibraryError


def lib(spec):
    folders, durs = {}, {}
    for name, clips in spec.items():
        paths = []
        for fn, d in clips:
            p = Path(name) / fn
            paths.append(p); durs[p] = d
        folders[name] = Folder(name, "", paths)
    return folders, durs


def total(pieces):
    return sum((p.to - p.from_) / p.speed for p in pieces)


def test_no_repeats_until_exhausted():
    f, d = lib({"a": [("1", 10), ("2", 10), ("3", 10)], "fb": [("x", 10)]})
    pk = ClipPicker(f, "fb", random.Random(1), d.get)
    files = [pk.pick("a", 1.5)[0].file for _ in range(3)]
    assert len(set(files)) == 3 and all(x.parent.name == "a" for x in files)


def test_piece_respects_edge_margin():
    f, d = lib({"a": [("1", 10)], "fb": [("x", 10)]})
    p = ClipPicker(f, "fb", random.Random(2), d.get).pick("a", 2.0)[0]
    assert p.from_ >= 0.5 and p.to <= 9.5 and p.speed == 1.0
    assert p.to - p.from_ == pytest.approx(2.0)


def test_falls_back_when_folder_exhausted():
    f, d = lib({"a": [("1", 10)], "fb": [("x", 10)]})
    pk = ClipPicker(f, "fb", random.Random(1), d.get)
    pk.pick("a", 1.5)
    assert pk.pick("a", 1.5)[0].file == Path("fb/x")


def test_repeats_when_everything_exhausted():
    f, d = lib({"a": [("1", 10)], "fb": [("x", 10)]})
    pk = ClipPicker(f, "fb", random.Random(1), d.get)
    for _ in range(5):
        assert total(pk.pick("a", 1.5)) == pytest.approx(1.5)


def test_slowdown_within_limit():
    f, d = lib({"a": [("1", 2.5)], "fb": [("x", 10)]})
    ps = ClipPicker(f, "fb", random.Random(1), d.get).pick("a", 1.8)
    assert len(ps) == 1
    assert ps[0].speed == pytest.approx(1.5 / 1.8)
    assert total(ps) == pytest.approx(1.8)


def test_concat_when_too_short():
    f, d = lib({"a": [("1", 1.2), ("2", 1.2), ("3", 1.2)], "fb": [("x", 1.2)]})
    ps = ClipPicker(f, "fb", random.Random(1), d.get).pick("a", 2.5)
    assert len(ps) >= 2
    assert total(ps) == pytest.approx(2.5, abs=1e-3)
    assert all(p.speed >= 0.8 - 1e-9 for p in ps)


def test_broken_clip_skipped():
    f, d = lib({"a": [("bad", 10), ("ok", 10)], "fb": [("x", 10)]})
    d[Path("a/bad")] = None
    pk = ClipPicker(f, "fb", random.Random(0), d.get)
    for _ in range(6):
        assert all(p.file != Path("a/bad") for p in pk.pick("a", 1.0))


def test_no_valid_clips_anywhere_raises():
    f, d = lib({"a": [("bad", 10)], "fb": [("x", 10)]})
    d[Path("a/bad")] = None; d[Path("fb/x")] = None
    with pytest.raises(LibraryError):
        ClipPicker(f, "fb", random.Random(0), d.get).pick("a", 1.0)


def test_deterministic_with_seed():
    f, d = lib({"a": [(str(i), 10) for i in range(6)], "fb": [("x", 10)]})
    run = lambda: [ClipPicker(f, "fb", random.Random(7), d.get).pick("a", 1.3) for _ in range(1)]
    assert run() == run()


def test_mark_used_excludes_file():
    f, d = lib({"a": [("1", 10), ("2", 10)], "fb": [("x", 10)]})
    pk = ClipPicker(f, "fb", random.Random(0), d.get)
    pk.mark_used(Path("a/1"))
    assert pk.pick("a", 1.0)[0].file == Path("a/2")
