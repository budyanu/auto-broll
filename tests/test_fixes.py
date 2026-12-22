"""Tests reproducing final-review findings."""
import json
from pathlib import Path
from types import SimpleNamespace as NS

try:
    import httpx
except ImportError:  # newer anthropic SDKs ship httpx2
    import httpx2 as httpx
import anthropic
import pytest

from auto_broll import transcribe as tr
from auto_broll.cli import main
from auto_broll.config import load_config
from auto_broll.library import Folder, scan_library
from auto_broll.planner import plan_inserts
from auto_broll.transcribe import Word
from auto_broll.validate import PlanError


def test_no_audio_main_video_renders_without_inserts(tmp_path, make_video):
    root = tmp_path / "r"
    make_video(root / "вхідні" / "тихе.mp4", 5, 320, 568, audio=False)
    make_video(root / "нарізки" / "загальне" / "з.mp4", 2, 320, 240, audio=False)
    cfg = root / "config.yaml"; cfg.write_text('anthropic_api_key: "x"\n', encoding="utf-8")

    def engine(*a):
        raise RuntimeError("whisper must not run on a silent file")
    assert main(["run", "--config", str(cfg)], client=object(), engine=engine) == 0
    plan = json.loads((root / "готові" / "тихе" / "plan.json").read_text(encoding="utf-8"))
    assert plan["inserts"] == []


def test_whisper_falls_back_to_cpu_when_cuda_fails(monkeypatch, tmp_path):
    attempts = []

    def fake_run(video, model_name, language, device, compute_type):
        attempts.append(device)
        if device == "cuda":
            raise RuntimeError("Library cublas64_12.dll is not found")
        return [("ok", 0.0, 0.5)]
    monkeypatch.setattr(tr, "_cuda_available", lambda: True)
    monkeypatch.setattr(tr, "_run_whisper", fake_run)
    assert tr.whisper_engine(tmp_path / "v.mp4", "tiny", "auto") == [("ok", 0.0, 0.5)]
    assert attempts == ["cuda", "cpu"]


def test_transcript_cache_invalidated_on_language_or_model_change(tmp_path):
    v = tmp_path / "v.mp4"; v.write_bytes(b"abc")
    cache = tmp_path / "t.json"
    calls = []
    eng = lambda *a: calls.append(a) or [("a", 0.0, 0.5)]
    tr.transcribe(v, cache, "large-v3", "auto", engine=eng)
    tr.transcribe(v, cache, "large-v3", "ru", engine=eng)
    tr.transcribe(v, cache, "medium", "ru", engine=eng)
    tr.transcribe(v, cache, "medium", "ru", engine=eng)
    assert len(calls) == 3


def test_api_error_becomes_plan_error_with_hint(tmp_path):
    (tmp_path / "c.yaml").write_text("{}", encoding="utf-8")
    cfg = load_config(tmp_path / "c.yaml")
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")

    class C:
        messages = NS(create=lambda **kw: (_ for _ in ()).throw(
            anthropic.AuthenticationError("invalid x-api-key", response=httpx.Response(401, request=req), body=None)))
    words = [Word(i, "w", i * 0.5, i * 0.5 + 0.5) for i in range(20)]
    folders = {"загальне": Folder("загальне", "", [Path("a.mp4")])}
    with pytest.raises(PlanError, match="ключ"):
        plan_inserts(words, folders, cfg, 10.0, C())


def test_cp1251_config_and_description(tmp_path):
    (tmp_path / "config.yaml").write_bytes("fallback_folder: загальне\n# коментар\n".encode("cp1251"))
    cfg = load_config(tmp_path / "config.yaml")
    assert cfg.fallback_folder == "загальне"
    d = tmp_path / "нарізки" / "загальне"; d.mkdir(parents=True)
    (d / "a.mp4").write_bytes(b"x")
    (d / "опис.txt").write_bytes("міста вночі".encode("cp1251"))
    assert scan_library(tmp_path, "загальне")["загальне"].description == "міста вночі"


def test_locked_output_gives_clear_error(tmp_path, make_video, monkeypatch):
    from auto_broll import render as rmod
    from auto_broll.plan_io import Plan
    main_v = make_video(tmp_path / "m.mp4", 2, 320, 240)
    out = tmp_path / "out.mp4"
    real_replace = Path.replace

    def locked(self, target):
        if Path(target) == out:
            raise PermissionError(32, "The process cannot access the file")
        return real_replace(self, target)
    monkeypatch.setattr(Path, "replace", locked)
    with pytest.raises(rmod.RenderError, match="плеєр"):
        rmod.render(Plan(main_v, 1, "aggressive", []), tmp_path, out, tmp_path / "w")
    assert not list(tmp_path.glob("*.rendering*"))
