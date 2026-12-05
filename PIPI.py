#!/usr/bin/env python3
"""
PIPI 10.1 — terminal music player
A single-file, Windows/Linux/macOS-friendly local music library player.

Run: python PIPI.py [--config PATH]
Plugin commands: --list-plugins, --enable-plugin ID, --disable-plugin ID
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import os
import sqlite3
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

VERSION = "10.1.0"
AUDIO_EXTS = {".mp3", ".m4a", ".opus", ".ogg", ".flac", ".wav", ".aac", ".wma"}
APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = APP_DIR / "config.json"
DEFAULTS: dict[str, Any] = {
    "music_dir": str(Path.home() / "Music"),
    "data_dir": str(Path.home() / ".pipi"),
    "plugins": {"enabled": []},
    "volume": 0.7,
    "recursive_scan": True,
}
log = logging.getLogger("pipi")


def atomic_json_write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    temp.replace(path)


def load_config(path: Path) -> dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULTS))
    if not path.exists():
        atomic_json_write(path, cfg)
        return cfg
    try:
        with path.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            raise ValueError("config root must be a JSON object")
        for key in ("music_dir", "data_dir", "volume", "recursive_scan"):
            if key in raw:
                cfg[key] = raw[key]
        plugins = raw.get("plugins", {})
        if isinstance(plugins, dict) and isinstance(plugins.get("enabled", []), list):
            cfg["plugins"]["enabled"] = [str(x) for x in plugins["enabled"] if isinstance(x, str)]
        volume = float(cfg["volume"])
        cfg["volume"] = min(1.0, max(0.0, volume))
        cfg["music_dir"] = str(Path(cfg["music_dir"]).expanduser())
        cfg["data_dir"] = str(Path(cfg["data_dir"]).expanduser())
        cfg["recursive_scan"] = bool(cfg["recursive_scan"])
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        log.warning("Config invalid; defaults used (%s)", exc)
        cfg = json.loads(json.dumps(DEFAULTS))
    return cfg


@dataclass(frozen=True)
class Track:
    path: str
    title: str
    artist: str = ""
    album: str = ""
    duration: float = 0.0
    modified: float = 0.0


def read_track(path: Path) -> Track:
    title, artist, album, duration = path.stem, "", "", 0.0
    try:
        from mutagen import File as MutagenFile
        audio = MutagenFile(str(path), easy=True)
        if audio:
            def tag(name: str) -> str:
                value = audio.get(name, "")
                if isinstance(value, (list, tuple)):
                    return str(value[0]) if value else ""
                return str(value or "")
            title = tag("title") or title
            artist = tag("artist") or tag("albumartist")
            album = tag("album")
            duration = float(getattr(getattr(audio, "info", None), "length", 0) or 0)
    except Exception:
        pass
    try:
        modified = path.stat().st_mtime
    except OSError:
        modified = 0.0
    return Track(str(path.resolve()), title, artist, album, duration, modified)


class Library:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(db_path), check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS tracks(
            path TEXT PRIMARY KEY, title TEXT NOT NULL, artist TEXT NOT NULL,
            album TEXT NOT NULL, duration REAL NOT NULL, modified REAL NOT NULL)""")
        self.db.execute("CREATE TABLE IF NOT EXISTS favorites(path TEXT PRIMARY KEY)")
        self.db.commit()

    def upsert(self, track: Track) -> None:
        with self.lock, self.db:
            self.db.execute("""INSERT INTO tracks VALUES(?,?,?,?,?,?)
                ON CONFLICT(path) DO UPDATE SET title=excluded.title,
                artist=excluded.artist, album=excluded.album,
                duration=excluded.duration, modified=excluded.modified""",
                (track.path, track.title, track.artist, track.album, track.duration, track.modified))

    def scan(self, root: Path, recursive: bool = True) -> tuple[int, int]:
        if not root.is_dir():
            raise FileNotFoundError(f"Music folder does not exist: {root}")
        count = errors = 0
        iterator = root.rglob("*") if recursive else root.iterdir()
        for path in iterator:
            try:
                if path.is_file() and path.suffix.lower() in AUDIO_EXTS:
                    self.upsert(read_track(path))
                    count += 1
            except (OSError, PermissionError) as exc:
                errors += 1
                log.debug("Skipped %s: %s", path, exc)
        return count, errors

    def all(self) -> list[Track]:
        with self.lock:
            rows = self.db.execute("SELECT path,title,artist,album,duration,modified FROM tracks ORDER BY artist,title").fetchall()
        return [Track(*row) for row in rows if Path(row[0]).is_file()]

    def search(self, query: str) -> list[Track]:
        pattern = "%" + query.replace("%", "\\%").replace("_", "\\_") + "%"
        with self.lock:
            rows = self.db.execute("""SELECT path,title,artist,album,duration,modified FROM tracks
                WHERE title LIKE ? ESCAPE '\\' OR artist LIKE ? ESCAPE '\\' OR album LIKE ? ESCAPE '\\'
                ORDER BY artist,title""", (pattern, pattern, pattern)).fetchall()
        return [Track(*row) for row in rows if Path(row[0]).is_file()]

    def toggle_favorite(self, path: str) -> bool:
        with self.lock, self.db:
            found = self.db.execute("SELECT 1 FROM favorites WHERE path=?", (path,)).fetchone()
            if found:
                self.db.execute("DELETE FROM favorites WHERE path=?", (path,))
                return False
            self.db.execute("INSERT OR IGNORE INTO favorites(path) VALUES(?)", (path,))
            return True

    def favorites(self) -> set[str]:
        with self.lock:
            return {row[0] for row in self.db.execute("SELECT path FROM favorites")}

    def close(self) -> None:
        with self.lock:
            self.db.close()


class PluginAPI:
    """Small stable interface exposed to trusted Python plugins."""
    def __init__(self, app: "PipiApp"):
        self._app = app

    def notify(self, message: str) -> None:
        self._app.notify(str(message))

    def tracks(self) -> list[Track]:
        return self._app.library.all()

    def register_command(self, name: str, callback: Callable[[], None]) -> None:
        if not name or not name.replace("-", "").isalnum():
            raise ValueError("command name must contain only letters, digits, and hyphens")
        self._app.plugin_commands[name] = callback


class PluginManager:
    def __init__(self, directory: Path, enabled: list[str], api: PluginAPI):
        self.directory, self.enabled, self.api = directory, set(enabled), api
        self.loaded: dict[str, Any] = {}
        self.errors: dict[str, str] = {}

    def discover(self) -> list[Path]:
        self.directory.mkdir(parents=True, exist_ok=True)
        return sorted(p for p in self.directory.glob("*.py") if p.name != "__init__.py" and not p.name.startswith("_"))

    def load_enabled(self) -> None:
        for path in self.discover():
            plugin_id = path.stem
            if plugin_id not in self.enabled:
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"pipi_plugin_{plugin_id}", path)
                if spec is None or spec.loader is None:
                    raise ImportError("could not create plugin loader")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                register = getattr(module, "register", None)
                if not callable(register):
                    raise TypeError("plugin must define register(api)")
                register(self.api)
                self.loaded[plugin_id] = module
            except Exception as exc:
                self.errors[plugin_id] = str(exc)
                log.exception("Plugin %s failed to load", plugin_id)

    def set_enabled(self, plugin_id: str, enabled: bool, config: dict[str, Any], config_path: Path) -> None:
        available = {p.stem for p in self.discover()}
        if plugin_id not in available:
            raise ValueError(f"Plugin not found: {plugin_id}")
        ids = set(config.get("plugins", {}).get("enabled", []))
        ids.add(plugin_id) if enabled else ids.discard(plugin_id)
        config.setdefault("plugins", {})["enabled"] = sorted(ids)
        atomic_json_write(config_path, config)


class PipiApp:
    def __init__(self, library: Library, config: dict[str, Any], config_path: Path):
        self.library, self.config, self.config_path = library, config, config_path
        self.plugin_commands: dict[str, Callable[[], None]] = {}
        self.plugins = PluginManager(Path(config["data_dir"]) / "plugins",
                                     config["plugins"]["enabled"], PluginAPI(self))
        self.plugins.load_enabled()
        self.player = None
        self.current: Track | None = None

    def notify(self, message: str) -> None:
        print(f"\n[PIPI] {message}")

    def play(self, track: Track) -> None:
        try:
            import pygame
            if self.player is None:
                pygame.mixer.init()
                pygame.mixer.music.set_volume(float(self.config["volume"]))
                self.player = pygame
            self.player.mixer.music.load(track.path)
            self.player.mixer.music.play()
            self.current = track
            self.notify(f"Playing: {track.artist + ' — ' if track.artist else ''}{track.title}")
        except Exception as exc:
            self.notify(f"Playback failed: {exc}")

    def run(self) -> None:
        tracks = self.library.all()
        print(f"PIPI {VERSION} | {len(tracks)} tracks | type 'help' for commands")
        while True:
            try:
                command = input("pipi> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not command:
                continue
            parts = command.split(maxsplit=1)
            name, arg = parts[0].lower(), parts[1] if len(parts) > 1 else ""
            try:
                if name in {"quit", "exit"}:
                    break
                elif name == "help":
                    print("list | search TEXT | play NUMBER | pause | stop | fav NUMBER | favorites | scan | plugins | quit")
                elif name == "list":
                    self.print_tracks(self.library.all())
                elif name == "search":
                    self.print_tracks(self.library.search(arg))
                elif name == "play":
                    all_tracks = self.library.all()
                    idx = int(arg) - 1
                    if not 0 <= idx < len(all_tracks):
                        raise ValueError("track number is out of range")
                    self.play(all_tracks[idx])
                elif name == "pause":
                    if self.player: self.player.mixer.music.pause()
                elif name == "stop":
                    if self.player: self.player.mixer.music.stop()
                elif name == "fav":
                    all_tracks = self.library.all()
                    idx = int(arg) - 1
                    if not 0 <= idx < len(all_tracks): raise ValueError("track number is out of range")
                    enabled = self.library.toggle_favorite(all_tracks[idx].path)
                    self.notify("Added to favorites" if enabled else "Removed from favorites")
                elif name == "favorites":
                    favs = self.library.favorites()
                    self.print_tracks([t for t in self.library.all() if t.path in favs])
                elif name == "scan":
                    count, errors = self.library.scan(Path(self.config["music_dir"]), self.config["recursive_scan"])
                    self.notify(f"Scan complete: {count} audio files, {errors} skipped")
                elif name == "plugins":
                    for p in self.plugins.discover():
                        state = "enabled" if p.stem in self.plugins.enabled else "disabled"
                        print(f"{p.stem}: {state}")
                elif name in self.plugin_commands:
                    self.plugin_commands[name]()
                else:
                    print("Unknown command. Type 'help'.")
            except (ValueError, OSError) as exc:
                self.notify(str(exc))
        if self.player:
            try: self.player.mixer.music.stop(); self.player.mixer.quit()
            except Exception: pass

    @staticmethod
    def print_tracks(tracks: list[Track]) -> None:
        if not tracks:
            print("No tracks found.")
            return
        for i, track in enumerate(tracks, 1):
            artist = f"{track.artist} — " if track.artist else ""
            mins, secs = divmod(int(track.duration), 60)
            print(f"{i:4}. {artist}{track.title} [{mins}:{secs:02d}]  {track.path}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PIPI terminal music player")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--scan-only", action="store_true", help="scan the configured music folder and exit")
    parser.add_argument("--list-plugins", action="store_true", help="list discovered plugins")
    parser.add_argument("--enable-plugin", metavar="ID")
    parser.add_argument("--disable-plugin", metavar="ID")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    config_path = args.config.expanduser().resolve()
    config = load_config(config_path)
    data_dir = Path(config["data_dir"])
    library = Library(data_dir / "pipi.sqlite3")
    manager = PluginManager(data_dir / "plugins", config["plugins"]["enabled"], api=None)  # discovery only
    try:
        if args.list_plugins:
            for path in manager.discover():
                print(f"{path.stem}: {'enabled' if path.stem in manager.enabled else 'disabled'}")
            return 0
        if args.enable_plugin or args.disable_plugin:
            plugin_id = args.enable_plugin or args.disable_plugin
            manager.set_enabled(plugin_id, bool(args.enable_plugin), config, config_path)
            print(f"Plugin {plugin_id} {'enabled' if args.enable_plugin else 'disabled'}.")
            return 0
        if args.scan_only:
            count, errors = library.scan(Path(config["music_dir"]), config["recursive_scan"])
            print(f"Scan complete: {count} audio files, {errors} skipped.")
            return 0
        library.scan(Path(config["music_dir"]), config["recursive_scan"])
        PipiApp(library, config, config_path).run()
        return 0
    finally:
        library.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
