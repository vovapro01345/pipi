"""Configuration loading and validation for PIPI."""
from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    "root_dir": str(Path.home() / "Music" / "PIPI"),
    "profile_url": "https://soundcloud.com/",
    "seek_step": 5,
    "log_level": "INFO",
    "volume": 0.8,
    "speed": 1.0,
    "repeat": "off",
    "theme": "dracula",
    "visualizer": True,
    "spin_enabled": True,
    "spin_speed": 45.0,
    "cover_quality": 80,
    "normalize": True,
    "plugins": {"enabled": ["example_tools"]},
}


def _clamp_number(value: Any, default: float, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not (number == number and abs(number) != float("inf")):
        return default
    return max(low, min(high, number))


def validate_config(raw: Any) -> dict[str, Any]:
    cfg = dict(DEFAULTS)
    if isinstance(raw, dict):
        for key in DEFAULTS:
            if key in raw:
                cfg[key] = raw[key]

    root = cfg.get("root_dir")
    if not isinstance(root, str) or not root.strip():
        root = DEFAULTS["root_dir"]
    cfg["root_dir"] = str(Path(os.path.expandvars(os.path.expanduser(root))).resolve())

    cfg["profile_url"] = cfg.get("profile_url") if isinstance(cfg.get("profile_url"), str) else DEFAULTS["profile_url"]
    cfg["seek_step"] = int(_clamp_number(cfg.get("seek_step"), 5, 1, 60))
    cfg["volume"] = _clamp_number(cfg.get("volume"), 0.8, 0.0, 1.0)
    cfg["speed"] = _clamp_number(cfg.get("speed"), 1.0, 0.5, 2.0)
    cfg["spin_speed"] = _clamp_number(cfg.get("spin_speed"), 45.0, 1.0, 180.0)
    cfg["cover_quality"] = int(_clamp_number(cfg.get("cover_quality"), 80, 40, 100))
    repeat = cfg.get("repeat")
    cfg["repeat"] = repeat if isinstance(repeat, str) and repeat in {"off", "one", "all"} else "off"
    allowed_themes = {"dracula", "nord", "gruvbox", "tokyo", "solarized", "monokai"}
    theme = cfg.get("theme")
    cfg["theme"] = theme if isinstance(theme, str) and theme in allowed_themes else "dracula"
    cfg["log_level"] = str(cfg.get("log_level", "INFO")).upper()
    if cfg["log_level"] not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        cfg["log_level"] = "INFO"
    for key in ("visualizer", "spin_enabled", "normalize"):
        value = cfg.get(key)
        cfg[key] = value if isinstance(value, bool) else DEFAULTS[key]

    plugins = cfg.get("plugins")
    if not isinstance(plugins, dict):
        plugins = {}
    enabled = plugins.get("enabled", ["example_tools"])
    if not isinstance(enabled, list):
        enabled = ["example_tools"]
    cfg["plugins"] = {"enabled": sorted({str(x) for x in enabled if isinstance(x, str) and x.strip()})}
    return cfg


def load_config(path: str | os.PathLike[str]) -> dict[str, Any]:
    config_path = Path(path)
    if not config_path.exists():
        cfg = validate_config({})
        save_config(config_path, cfg)
        return cfg

    try:
        with config_path.open("r", encoding="utf-8") as handle:
            return validate_config(json.load(handle))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        backup = config_path.with_suffix(config_path.suffix + ".broken")
        try:
            if config_path.exists() and not backup.exists():
                config_path.replace(backup)
        except OSError:
            log.exception("Could not back up invalid config")
        log.error("Config %s is invalid (%s); defaults are being used", config_path, exc)
        cfg = validate_config({})
        save_config(config_path, cfg)
        return cfg


def save_config(path: str | os.PathLike[str], config: dict[str, Any]) -> None:
    config_path = Path(path)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    safe = validate_config(config)
    fd, temp_name = tempfile.mkstemp(prefix=".pipi-config-", suffix=".tmp", dir=str(config_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(safe, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, config_path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise
