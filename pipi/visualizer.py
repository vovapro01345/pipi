"""Asynchronous, memory-bounded FFmpeg/FFT audio visualizer."""
from __future__ import annotations

import logging
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .player import find_ffmpeg

log = logging.getLogger(__name__)


class Spectrum:
    BARS = 32
    FRAME_SEC = 0.06
    MAX_SECONDS = 300

    def __init__(self):
        self._cache: dict[str, np.ndarray | None] = {}
        self._pending: set[str] = set()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pipi-fft")

    def _compute(self, path: str) -> np.ndarray | None:
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            return None
        sample_rate = 22050
        try:
            result = subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", path,
                 "-t", str(self.MAX_SECONDS), "-f", "s16le", "-ac", "1", "-ar", str(sample_rate), "pipe:1"],
                capture_output=True, timeout=90, check=False,
            )
            if result.returncode not in (0, 1) or not result.stdout:
                return None
            pcm = np.frombuffer(result.stdout, dtype=np.int16).astype(np.float32) / 32768.0
            frame_size = int(sample_rate * self.FRAME_SEC)
            count = len(pcm) // frame_size
            if count <= 0:
                return None
            pcm = pcm[:count * frame_size].reshape(count, frame_size)
            window = np.hanning(frame_size).astype(np.float32)
            spectrum = np.abs(np.fft.rfft(pcm * window, axis=1))
            frequencies = np.fft.rfftfreq(frame_size, d=1 / sample_rate)
            edges = np.geomspace(45, sample_rate / 2, self.BARS + 1)
            out = np.zeros((count, self.BARS), dtype=np.float32)
            for band in range(self.BARS):
                mask = (frequencies >= edges[band]) & (frequencies < edges[band + 1])
                if mask.any():
                    out[:, band] = np.log1p(spectrum[:, mask].mean(axis=1))
            peak = float(out.max())
            if peak > 0:
                out /= peak
            return out
        except Exception:
            log.exception("Spectrum analysis failed for %s", path)
            return None

    def _worker(self, path: str) -> None:
        try:
            result = self._compute(path)
            with self._lock:
                if len(self._cache) >= 20:
                    self._cache.pop(next(iter(self._cache)))
                self._cache[path] = result
        finally:
            with self._lock:
                self._pending.discard(path)

    def bars_at(self, path: str, position: float, height: int = 6) -> str | None:
        with self._lock:
            if path not in self._cache:
                if path not in self._pending:
                    self._pending.add(path)
                    self._pool.submit(self._worker, path)
                return None
            data = self._cache[path]
        if data is None or height <= 0:
            return None
        index = int(max(0.0, position) / self.FRAME_SEC)
        if index >= len(data):
            return None
        values = data[index]
        chars = " ▁▂▃▄▅▆▇█"
        return " ".join(chars[min(8, int(float(v) * 8 + 0.5))] for v in values)

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
