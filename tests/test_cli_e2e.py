import json
from pathlib import Path
from types import SimpleNamespace as NS

from auto_broll.cli import main
from auto_broll.media import probe


class FakeClient:
    def __init__(self, inp):
        self.inp, self.calls = inp, 0
        self.messages = self

    def create(self, **kw):
        self.calls += 1
        return NS(content=[NS(type="tool_use", id="t", name="submit_plan", input=self.inp)])


def engine(video, model, lang):
    return [(f"слово{i}", i * 0.5, i * 0.5 + 0.5) for i in range(24)]


def test_e2e_run_then_rerender(tmp_path, make_video):
    root = tmp_path / "Clode Video"
    make_video(root / "вхідні" / "моє відео.mp4", 12, 540, 960)
    for i in range(3):
        make_video(root / "нарізки" / "подорож" / f"п{i}.mp4", 3, 960, 540, color="red", audio=False)
        make_video(root / "нарізки" / "гроші" / f"г{i}.mp4", 3, 540, 960, color="green", audio=False)
        make_video(root / "нарізки" / "загальне" / f"з{i}.mp4", 3, 540, 960, color="blue", audio=False)
    (root / "нарізки" / "подорож" / "опис.txt").write_text("літаки", encoding="utf-8")
    cfg = root / "config.yaml"
    cfg.write_text('anthropic_api_key: "x"\n', encoding="utf-8")
    client = FakeClient({"inserts": [
        {"start_word": 4, "end_word": 6, "folder": "подорож", "reason": "a"},
        {"start_word": 8, "end_word": 10, "folder": "гроші", "reason": "b"},
        {"start_word": 12, "end_word": 15, "folder": "загальне", "reason": "c"}]})

    assert main(["run", "--config", str(cfg)], client=client, engine=engine) == 0
    out_dir = root / "готові" / "моє відео"
    mp4, plan_path = out_dir / "моє відео.mp4", out_dir / "plan.json"
    assert mp4.exists() and plan_path.exists() and (out_dir / "transcript.json").exists()
    assert abs(probe(mp4).duration - 12) < 0.15
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert len(plan["inserts"]) == 3 and all(i["pieces"] for i in plan["inserts"])

    plan["inserts"][0]["folder"] = "гроші"
    plan["inserts"][0]["pieces"] = []
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    assert main(["render", str(plan_path), "--config", str(cfg)], client=client, engine=engine) == 0
    new = json.loads(plan_path.read_text(encoding="utf-8"))
    assert all("нарізки/гроші/" in p["file"] for p in new["inserts"][0]["pieces"])
    assert new["inserts"][0]["pieces"]

    calls = client.calls
    assert main(["run", "--config", str(cfg)], client=client, engine=engine) == 0
    assert client.calls == calls  # skipped, no API call


def test_run_continues_after_failure(tmp_path, make_video):
    root = tmp_path / "r"
    (root / "вхідні").mkdir(parents=True)
    (root / "вхідні" / "битий.mp4").write_text("nope")
    make_video(root / "нарізки" / "загальне" / "з.mp4", 2, 320, 240, audio=False)
    cfg = root / "config.yaml"; cfg.write_text('anthropic_api_key: "x"\n', encoding="utf-8")
    assert main(["run", "--config", str(cfg)], client=FakeClient({"inserts": []}), engine=engine) == 1


def test_missing_api_key_message(tmp_path, make_video, monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    root = tmp_path / "r"
    make_video(root / "вхідні" / "v.mp4", 4, 320, 240)
    make_video(root / "нарізки" / "загальне" / "з.mp4", 2, 320, 240, audio=False)
    cfg = root / "config.yaml"; cfg.write_text("{}", encoding="utf-8")
    assert main(["run", "--config", str(cfg)], engine=engine) == 1
    assert "API" in capsys.readouterr().out
