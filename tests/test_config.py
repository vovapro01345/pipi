from pipi.config import validate_config


def test_config_keeps_zero_volume_and_clamps_speed():
    config = validate_config({"volume": 0, "speed": 99, "seek_step": -5})
    assert config["volume"] == 0.0
    assert config["speed"] == 2.0
    assert config["seek_step"] == 1


def test_invalid_plugins_config_is_safe():
    config = validate_config({"plugins": {"enabled": "not-a-list"}})
    assert config["plugins"]["enabled"] == ["example_tools"]


def test_unknown_theme_falls_back_to_safe_default():
    config = validate_config({"theme": "<bad css>"})
    assert config["theme"] == "dracula"


def test_malformed_types_fall_back_instead_of_crashing():
    config = validate_config({"repeat": [], "theme": {}, "visualizer": "false", "normalize": None})
    assert config["repeat"] == "off"
    assert config["theme"] == "dracula"
    assert config["visualizer"] is True
    assert config["normalize"] is True


def test_invalid_utf8_config_is_backed_up(tmp_path):
    from pipi.config import load_config

    path = tmp_path / "config.json"
    path.write_bytes(b"\xff\xfeinvalid")
    config = load_config(path)
    assert config["theme"] == "dracula"
    assert path.with_suffix(".json.broken").exists()
