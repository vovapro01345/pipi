"""Audio playback wrapper with guarded optional dependencies."""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

from .database import Store

log = logging.getLogger(__name__)


def find_ffmpeg() -> str | None:
    env_path = os.environ.get("PIPI_FFMPEG")
    if env_path and Path(env_path).is_file():
        return env_path
    try:
        import imageio_ffmpeg
        candidate = imageio_ffmpeg.get_ffmpeg_exe()
        if candidate and Path(candidate).is_file():
            return candidate
    except Exception:
        pass
    return shutil.which("ffmpeg")


class Player:
    def __init__(self, store: Store):
        self.store = store
        self._lock = threading.RLock()
        self.path: str | None = None
        self.duration = 0.0
        self.state = "stopped"
        self._seek_base = 0.0
        self._started_at = 0.0
        self._played_sec = 0.0
        self._speed = self._clamp_speed(store.get("speed", 1.0))
        self._volume = self._clamp_volume(store.get("volume", 0.8))
        self._repeat = store.get("repeat", "off")
        self._tmp_path: str | None = None
        self._pygame = None
        self._init_error: str | None = None
        try:
            import pygame
            pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=1024)
            pygame.mixer.music.set_volume(self._volume)
            self._pygame = pygame
        except Exception as exc:
            self._init_error = str(exc)
            log.exception("Audio device initialization failed")

    @staticmethod
    def _clamp_volume(value: object) -> float:
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = 0.8
        return max(0.0, min(1.0, v))

    @staticmethod
    def _clamp_speed(value: object) -> float:
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = 1.0
        return max(0.5, min(2.0, v))

    @property
    def available(self) -> bool:
        return self._pygame is not None

    @property
    def error(self) -> str | None:
        return self._init_error

    @staticmethod
    def _needs_conversion(path: str) -> bool:
        # SDL_mixer support differs between platforms; these formats are the
        # most consistently supported by pygame.mixer.music.
        return Path(path).suffix.lower() not in {".mp3", ".ogg", ".wav"}

    def _prepare_speed_file(self, path: str) -> str:
        change_speed = abs(self._speed - 1.0) >= 0.001
        if not change_speed and not self._needs_conversion(path):
            return path
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("FFmpeg is required for playback speed changes")
        digest = hashlib.sha256(f"{Path(path).resolve()}|{self._speed}".encode("utf-8")).hexdigest()[:14]
        fd, output = tempfile.mkstemp(prefix=f"pipi-{digest}-", suffix=".mp3")
        os.close(fd)
        # atempo supports 0.5..2.0 in the configured range.
        try:
            command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", path, "-vn"]
            if change_speed:
                command += ["-filter:a", f"atempo={self._speed:.3f}"]
            command += ["-b:a", "192k", output]
            subprocess.run(command, capture_output=True, timeout=180, check=True)
            self._tmp_path = output
            return output
        except Exception:
            try:
                os.remove(output)
            except OSError:
                pass
            raise

    def _cleanup_temp(self) -> None:
        old = self._tmp_path
        self._tmp_path = None
        if old:
            try:
                os.remove(old)
            except OSError:
                # On Windows SDL may keep the file handle for a short time.
                log.debug("Temporary audio file will be cleaned later: %s", old)

    def play(self, path: str, duration: float = 0.0, *, record_previous: bool = True) -> bool:
        if not self.available:
            log.error("Cannot play audio: %s", self._init_error)
            return False
        file_path = str(Path(path).resolve())
        if not os.path.isfile(file_path):
            log.warning("Track no longer exists: %s", file_path)
            return False
        with self._lock:
            try:
                if record_previous and self.path:
                    old_path = self.path
                    played = self._total_played()
                    if played >= 5.0:
                        try:
                            self.store.record_play(old_path, played)
                        except Exception:
                            log.exception("Could not save listening statistics for previous track")
                self._pygame.mixer.music.stop()
                self._cleanup_temp()
                playback_path = self._prepare_speed_file(file_path)
                self._pygame.mixer.music.load(playback_path)
                self._pygame.mixer.music.set_volume(self._volume)
                self._pygame.mixer.music.play()
                self.path = file_path
                self.duration = max(0.0, float(duration or 0.0))
                self._seek_base = 0.0
                self._started_at = time.monotonic()
                self._played_sec = 0.0
                self.state = "playing"
                return True
            except Exception as exc:
                self.state = "stopped"
                self.path = None
                log.exception("Could not play %s: %s", file_path, exc)
                return False

    def _total_played(self) -> float:
        """Return media seconds actually listened to, excluding seek offsets and pauses."""
        total = self._played_sec
        if self.state == "playing":
            total += max(0.0, time.monotonic() - self._started_at) * self._speed
        return min(total, self.duration) if self.duration > 0 else total

    def position(self) -> float:
        with self._lock:
            if not self.path or self.state == "stopped":
                return 0.0
            if self.state == "paused":
                return min(self._seek_base, self.duration) if self.duration else self._seek_base
            try:
                elapsed = max(0.0, time.monotonic() - self._started_at)
                current = self._seek_base + elapsed * self._speed
                return min(current, self.duration) if self.duration else current
            except Exception:
                return self._seek_base

    def seek(self, seconds: float) -> bool:
        with self._lock:
            if not self.path or self.duration <= 0 or not self.available:
                return False
            target = max(0.0, min(float(seconds), max(0.0, self.duration - 0.1)))
            was_paused = self.state == "paused"
            try:
                if self.state == "playing":
                    self._played_sec = self._total_played()
                self._pygame.mixer.music.play(start=target / self._speed)
                self._seek_base = target
                self._started_at = time.monotonic()
                if was_paused:
                    self._pygame.mixer.music.pause()
                    self.state = "paused"
                else:
                    self.state = "playing"
                return True
            except Exception as exc:
                log.warning("Seek failed: %s", exc)
                return False

    def seek_rel(self, seconds: float) -> bool:
        return self.seek(self.position() + seconds)

    def toggle_pause(self) -> None:
        with self._lock:
            if not self.available:
                return
            if self.state == "playing":
                self._seek_base = self.position()
                self._played_sec = self._total_played()
                self._pygame.mixer.music.pause()
                self.state = "paused"
            elif self.state == "paused":
                self._pygame.mixer.music.unpause()
                self._started_at = time.monotonic()
                self.state = "playing"

    def is_finished(self) -> bool:
        with self._lock:
            if self.state != "playing" or not self.path or not self.available:
                return False
            try:
                finished = not self._pygame.mixer.music.get_busy()
            except Exception:
                return False
            return finished

    def stop(self, record: bool = True) -> None:
        with self._lock:
            old_path = self.path
            played = self._total_played() if old_path else 0.0
            if self.available:
                try:
                    self._pygame.mixer.music.stop()
                except Exception:
                    log.debug("mixer stop failed", exc_info=True)
            if record and old_path and played >= 5.0:
                try:
                    self.store.record_play(old_path, played)
                except Exception:
                    log.exception("Could not save listening statistics")
            self.state = "stopped"
            self.path = None
            self.duration = 0.0
            self._seek_base = 0.0
            self._played_sec = 0.0
            self._cleanup_temp()

    def set_volume(self, value: float) -> float:
        self._volume = self._clamp_volume(value)
        if self.available:
            self._pygame.mixer.music.set_volume(self._volume)
        self.store.set("volume", self._volume)
        return self._volume

    def volume(self) -> float:
        return self._volume

    def set_speed(self, value: float) -> float:
        new_speed = self._clamp_speed(value)
        if abs(new_speed - self._speed) < 0.001:
            return self._speed
        current_path = self.path
        current_duration = self.duration
        current_pos = self.position()
        listened = self._total_played()
        was_paused = self.state == "paused"
        self._speed = new_speed
        self.store.set("speed", new_speed)
        if current_path and self.available:
            if self.play(current_path, current_duration, record_previous=False):
                self._played_sec = listened
                self.seek(current_pos)
                if was_paused:
                    self.toggle_pause()
        return self._speed

    def speed(self) -> float:
        return self._speed

    def set_repeat(self, value: str) -> str:
        self._repeat = value if value in {"off", "one", "all"} else "off"
        self.store.set("repeat", self._repeat)
        return self._repeat

    def repeat(self) -> str:
        return self._repeat

    def close(self) -> None:
        self.stop(record=True)
        if self.available:
            try:
                self._pygame.mixer.quit()
            except Exception:
                pass
