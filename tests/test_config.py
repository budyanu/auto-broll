import pytest
from auto_broll.config import DENSITY_PRESETS, Density, load_config, ConfigError


def test_presets_values():
    assert DENSITY_PRESETS["aggressive"] == Density(0.60, 0.70, 1.0, 2.0, 2.5)
    assert DENSITY_PRESETS["rare"] == Density(0.15, 0.25, 2.0, 3.0, 3.0)
    assert DENSITY_PRESETS["medium"] == Density(0.35, 0.45, 1.5, 3.0, 3.0)


def test_load_config_defaults_and_env(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    p = tmp_path / "config.yaml"
    p.write_text("{}", encoding="utf-8")
    cfg = load_config(p)
    assert cfg.model == "claude-sonnet-5-5"
    assert cfg.density_name == "aggressive"
    assert cfg.density == DENSITY_PRESETS["aggressive"]
    assert cfg.hook_hold == 1.5 and cfg.outro_hold == 1.5
    assert cfg.api_key == "k"
    assert cfg.fallback_folder == "загальне"
    assert cfg.whisper_model == "large-v3" and cfg.language == "auto"
    assert cfg.root == tmp_path


def test_file_key_wins_over_env(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "env")
    p = tmp_path / "config.yaml"
    p.write_text('anthropic_api_key: "file"\ndensity: rare\n', encoding="utf-8")
    cfg = load_config(p)
    assert cfg.api_key == "file" and cfg.density_name == "rare"


def test_unknown_density_raises(tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text("density: turbo\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(p)
