"""Music library scanning and metadata extraction."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .database import Store

log = logging.getLogger(__name__)
AUDIO_EXTS = {".mp3", ".m4a", ".opus", ".ogg", ".flac", ".wav", ".aac", ".wma", ".aiff", ".ape", ".webm"}
SKIP_DIRS = {".covers", ".themes", "plugins", "__pycache__", ".git"}


@dataclass(slots=True)
class Track:
    path: str
    title: str
    artist: str = ""
    album: str = ""
    duration: float = 0.0
    description: str = ""
    mtime: float = 0.0


def is_audio(path: str | os.PathLike[str]) -> bool:
    return Path(path).suffix.lower() in AUDIO_EXTS


def format_duration(seconds: float) -> str:
    total = max(0, int(seconds or 0))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def load_track(path: str | os.PathLike[str]) -> Track:
    file_path = Path(path).resolve()
    title = file_path.stem
    artist = album = description = ""
    duration = 0.0
    try:
        from mutagen import File as MutagenFile
        audio = MutagenFile(str(file_path), easy=True)
        if audio is not None:
            tags = audio.tags or {}
            def tag(*keys: str) -> str:
                for key in keys:
                    value = tags.get(key)
                    if value:
                        if isinstance(value, (list, tuple)):
                            return str(value[0])
                        return str(value)
                return ""
            title = tag("title") or title
            artist = tag("artist", "albumartist")
            album = tag("album")
            description = tag("comment", "description")
            duration = float(getattr(getattr(audio, "info", None), "length", 0) or 0)
    except Exception as exc:
        log.debug("Metadata read failed for %s: %s", file_path, exc)
    try:
        mtime = file_path.stat().st_mtime
    except OSError:
        mtime = 0.0
    return Track(str(file_path), title, artist, album, max(0.0, duration), description, mtime)


def iter_audio_files(root: str | os.PathLike[str], onerror=None) -> Iterator[Path]:
    root_path = Path(root).expanduser().resolve()
    if not root_path.exists():
        return
    for current, dirs, files in os.walk(root_path, followlinks=False, onerror=onerror):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for name in files:
            path = Path(current, name)
            if is_audio(path):
                yield path


class Library:
    def __init__(self, root: str | os.PathLike[str], store: Store):
        self.root = Path(root).expanduser().resolve()
        self.store = store
        self.root.mkdir(parents=True, exist_ok=True)

    def scan(self, remove_missing: bool = True) -> tuple[int, int]:
        """Index all supported audio files. Returns (indexed, removed)."""
        if not self.root.is_dir():
            raise FileNotFoundError(f"Music directory is unavailable: {self.root}")
        found: list[Track] = []
        walk_errors: list[OSError] = []
        for path in iter_audio_files(self.root, onerror=walk_errors.append):
            try:
                found.append(load_track(path))
            except Exception:
                log.exception("Failed to inspect %s", path)
        indexed = self.store.upsert_tracks(
            (t.path, t.title, t.artist, t.album, t.duration, t.mtime) for t in found
        )
        # os.walk otherwise skips unreadable directories silently. Deleting stale
        # rows after a partial scan would make tracks disappear from the library.
        if walk_errors:
            for error in walk_errors:
                log.warning("Could not scan directory: %s", error)
        removed = self.store.remove_missing({t.path for t in found}) if remove_missing and not walk_errors else 0
        log.info("Library scan complete: %d indexed, %d removed", indexed, removed)
        return indexed, removed

    def tracks(self) -> list[Track]:
        result: list[Track] = []
        for path in self.store.all_paths():
            if os.path.isfile(path):
                result.append(load_track(path))
        return result
