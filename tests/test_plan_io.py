import json
import random
from pathlib import Path

import pytest
from auto_broll.clips import ClipPicker, Piece
from auto_broll.config import load_config
from auto_broll.library import Folder
from auto_broll.validate import PlanError
from auto_broll.plan_io import Plan, PlannedInsert, save_plan, load_plan, resolve_plan


@pytest.fixture
def env(tmp_path):
    (tmp_path / "c.yaml").write_text("{}", encoding="utf-8")
    cfg = load_config(tmp_path / "c.yaml")
    lib = tmp_path / "нарізки"
    folders = {}
    for name in ("подорож", "загальне"):
        clips = []
        for i in range(3):
            p = lib / name / f"кліп{i}.mp4"; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"x")
            clips.append(p)
        folders[name] = Folder(name, "", clips)
    picker = ClipPicker(folders, "загальне", random.Random(1), lambda p: 10.0)
    return cfg, folders, picker


def test_roundtrip_keeps_cyrillic_and_relative_paths(env, tmp_path):
    cfg, folders, _ = env
    clip = folders["подорож"].clips[0]
    plan = Plan(tmp_path / "вхідні" / "відео.mp4", 42, "aggressive",
                [PlannedInsert(2.0, 3.5, "подорож", "переліт", [Piece(clip, 1.0, 2.5, 1.0)])])
    out = tmp_path / "готові" / "plan.json"
    save_plan(plan, out, tmp_path)
    text = out.read_text(encoding="utf-8")
    assert '"нарізки/подорож/кліп0.mp4"' in text and '"вхідні/відео.mp4"' in text
    data = json.loads(text)
    assert data["inserts"][0]["pieces"][0]["from"] == 1.0
    assert load_plan(out, tmp_path) == plan


def test_resolve_fills_only_empty_pieces(env, tmp_path):
    cfg, folders, picker = env
    manual = Piece(folders["подорож"].clips[2], 0.5, 2.0, 1.0)
    plan = Plan(tmp_path / "v.mp4", 1, "aggressive", [
        PlannedInsert(2.0, 3.5, "подорож", "", [manual]),
        PlannedInsert(4.0, 5.0, "подорож", "", [])])
    out = resolve_plan(plan, picker, cfg, 10.0)
    assert out.inserts[0].pieces == [manual]
    assert sum(p.length for p in out.inserts[1].pieces) == pytest.approx(1.0)


def test_resolve_marks_manual_files_used(env, tmp_path):
    cfg, folders, picker = env
    c = folders["подорож"].clips
    plan = Plan(tmp_path / "v.mp4", 1, "aggressive", [
        PlannedInsert(2.0, 3.0, "подорож", "", [Piece(c[0], 0.5, 1.5, 1.0)]),
        PlannedInsert(3.0, 4.0, "подорож", "", [Piece(c[1], 0.5, 1.5, 1.0)]),
        PlannedInsert(5.0, 6.0, "подорож", "", [])])
    out = resolve_plan(plan, picker, cfg, 10.0)
    assert out.inserts[2].pieces[0].file == c[2]


def test_resolve_reclips_manually_moved_insert(env, tmp_path):
    cfg, folders, picker = env
    plan = Plan(tmp_path / "v.mp4", 1, "aggressive", [
        PlannedInsert(0.2, 3.0, "подорож", "", [Piece(folders["подорож"].clips[0], 0.5, 3.3, 1.0)])])
    out = resolve_plan(plan, picker, cfg, 10.0)
    ins = out.inserts[0]
    assert ins.start == 1.5
    assert sum(p.length for p in ins.pieces) == pytest.approx(1.5)


def test_resolve_unknown_folder_raises(env, tmp_path):
    cfg, _, picker = env
    plan = Plan(tmp_path / "v.mp4", 1, "aggressive", [PlannedInsert(2.0, 3.0, "нема", "", [])])
    with pytest.raises(PlanError, match="нема"):
        resolve_plan(plan, picker, cfg, 10.0)


def test_resolve_missing_manual_file_repicks(env, tmp_path):
    cfg, _, picker = env
    plan = Plan(tmp_path / "v.mp4", 1, "aggressive", [
        PlannedInsert(2.0, 3.0, "подорож", "", [Piece(tmp_path / "нема.mp4", 0.0, 1.0, 1.0)])])
    out = resolve_plan(plan, picker, cfg, 10.0)
    assert out.inserts[0].pieces[0].file.exists()
