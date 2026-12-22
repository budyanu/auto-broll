import pytest
from auto_broll.media import probe, MediaError


def test_probe_reads_generated_video(tmp_path, make_video):
    v = make_video(tmp_path / "в і.mp4", 2, 1080, 1920)
    info = probe(v)
    assert (info.width, info.height) == (1080, 1920)
    assert abs(info.duration - 2) < 0.1
    assert abs(info.fps - 30) < 0.01
    assert info.has_audio


def test_probe_no_audio(tmp_path, make_video):
    v = make_video(tmp_path / "a.mp4", 1, 320, 240, audio=False)
    assert probe(v).has_audio is False


def test_probe_bad_file_raises(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_text("not a video")
    with pytest.raises(MediaError):
        probe(bad)
