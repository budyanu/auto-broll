import subprocess
from pathlib import Path

import pytest
from auto_broll.clips import Piece
from auto_broll.media import probe
from auto_broll.plan_io import Plan, PlannedInsert
from auto_broll.render import render


def pixel(video, t):
    out = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1",
                          "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    return tuple(out[:3])


@pytest.fixture
def scene(tmp_path, make_video):
    root = tmp_path / "Рабочий стол" / "Clode Video"
    main = make_video(root / "вхідні" / "моє відео.mp4", 6, 1080, 1920, color="gray")
    red = make_video(root / "нарізки" / "подорож і море" / "червоний кліп.mp4", 4, 1920, 1080,
                     color="red", audio=False)
    blue = make_video(root / "нарізки" / "загальне" / "b.mp4", 1.0, 720, 1280, color="blue", audio=False)
    return root, main, red, blue


def test_render_overlays_at_right_time(scene, tmp_path):
    root, main, red, _ = scene
    plan = Plan(main, 1, "aggressive", [PlannedInsert(2.0, 3.5, "подорож і море", "", [Piece(red, 0.5, 2.0, 1.0)])])
    out = root / "готові" / "моє відео" / "моє відео.mp4"
    render(plan, root, out, tmp_path / "work")
    info = probe(out)
    assert (info.width, info.height) == (1080, 1920)
    assert abs(info.duration - 6) < 0.1 and info.has_audio
    r, g, b = pixel(out, 2.7)
    assert r > 200 and g < 60
    r, g, b = pixel(out, 1.0)
    assert abs(r - g) < 20 and 90 < r < 160
    r, g, b = pixel(out, 4.2)
    assert abs(r - g) < 20


def test_render_square_main_video(tmp_path, make_video):
    main = make_video(tmp_path / "sq.mp4", 4, 1080, 1080)
    clip = make_video(tmp_path / "c.mp4", 3, 720, 1280, color="red", audio=False)
    plan = Plan(main, 1, "aggressive", [PlannedInsert(1.5, 2.5, "x", "", [Piece(clip, 0.5, 1.5, 1.0)])])
    out = tmp_path / "o.mp4"
    render(plan, tmp_path, out, tmp_path / "w")
    info = probe(out)
    assert (info.width, info.height) == (1080, 1080)


def test_render_empty_plan(scene, tmp_path):
    root, main, _, _ = scene
    out = tmp_path / "o.mp4"
    render(Plan(main, 1, "aggressive", []), root, out, tmp_path / "w")
    assert abs(probe(out).duration - 6) < 0.1


def test_render_slowed_and_concat_pieces(scene, tmp_path):
    root, main, red, blue = scene
    # blue: 0.8s at speed 0.8 -> 1.0s timeline; red 0.5s -> total 1.5
    plan = Plan(main, 1, "aggressive", [PlannedInsert(2.0, 3.5, "x", "", [
        Piece(blue, 0.0, 0.8, 0.8), Piece(red, 0.5, 1.0, 1.0)])])
    out = tmp_path / "o.mp4"
    render(plan, root, out, tmp_path / "w")
    assert abs(probe(out).duration - 6) < 0.1
    r, g, b = pixel(out, 2.5); assert b > 200 and r < 60
    r, g, b = pixel(out, 3.3); assert r > 200 and b < 60
    r, g, b = pixel(out, 3.8); assert abs(r - b) < 20
