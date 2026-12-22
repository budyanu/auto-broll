from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from auto_broll.config import load_config
from auto_broll.library import Folder
from auto_broll.transcribe import Word
from auto_broll.validate import PlanError, Insert
from auto_broll.planner import build_prompt, plan_inserts

WORDS = [Word(i, f"слово{i}", i * 0.5, i * 0.5 + 0.5) for i in range(20)]
FOLDERS = {"подорож": Folder("подорож", "літаки і пляжі опис", [Path("a.mp4")]),
           "загальне": Folder("загальне", "", [Path("b.mp4")])}


@pytest.fixture
def cfg(tmp_path):
    p = tmp_path / "c.yaml"; p.write_text("{}", encoding="utf-8")
    return load_config(p)


class FakeClient:
    def __init__(self, *inputs):
        self.inputs = list(inputs)
        self.calls = []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        inp = self.inputs.pop(0)
        if inp is None:
            return NS(content=[NS(type="text", text="не знаю")])
        return NS(content=[NS(type="tool_use", id=f"t{len(self.calls)}", name="submit_plan", input=inp)])


def _prompt_text(call):
    return "\n".join(m["content"] if isinstance(m["content"], str) else str(m["content"])
                     for m in call["messages"]) + call.get("system", "")


def test_prompt_contains_folders_words_and_share(cfg):
    p = build_prompt(WORDS, FOLDERS, cfg, 10.0)
    assert "літаки і пляжі опис" in p and "[3] слово3" in p and "60" in p and "70" in p
    assert "загальне" in p and "1.5" in p


def test_tool_schema_enum_is_folder_names(cfg):
    c = FakeClient({"inserts": []})
    plan_inserts(WORDS, FOLDERS, cfg, 10.0, c)
    call = c.calls[0]
    tool = call["tools"][0]
    enum = tool["input_schema"]["properties"]["inserts"]["items"]["properties"]["folder"]["enum"]
    assert sorted(enum) == sorted(FOLDERS)
    assert call["tool_choice"] == {"type": "tool", "name": "submit_plan"}
    assert call["model"] == "claude-sonnet-5-5"


def test_valid_response_returns_inserts(cfg):
    c = FakeClient({"inserts": [{"start_word": 4, "end_word": 6, "folder": "подорож", "reason": "r"}]})
    assert plan_inserts(WORDS, FOLDERS, cfg, 10.0, c) == [Insert(2.0, 3.5, "подорож", "r")]


def test_retry_once_on_bad_folder(cfg):
    c = FakeClient({"inserts": [{"start_word": 4, "end_word": 6, "folder": "нема", "reason": ""}]},
                   {"inserts": [{"start_word": 4, "end_word": 6, "folder": "подорож", "reason": ""}]})
    out = plan_inserts(WORDS, FOLDERS, cfg, 10.0, c)
    assert len(c.calls) == 2 and out[0].folder == "подорож"
    assert "нема" in str(c.calls[1]["messages"][-1]["content"])


def test_retry_on_missing_tool_use(cfg):
    c = FakeClient(None, {"inserts": []})
    assert plan_inserts(WORDS, FOLDERS, cfg, 10.0, c) == []
    assert len(c.calls) == 2


def test_second_failure_raises(cfg):
    bad = {"inserts": [{"start_word": 4, "end_word": 6, "folder": "нема", "reason": ""}]}
    with pytest.raises(PlanError):
        plan_inserts(WORDS, FOLDERS, cfg, 10.0, FakeClient(bad, bad))


def test_no_words_skips_api(cfg):
    c = FakeClient()
    assert plan_inserts([], FOLDERS, cfg, 10.0, c) == [] and c.calls == []
