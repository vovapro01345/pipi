"""Optional yt-dlp downloader. Uses normal TLS certificate validation."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import urlsplit

from .player import find_ffmpeg

log = logging.getLogger(__name__)


def ytdlp_command() -> list[str] | None:
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
        candidates = [base / "yt-dlp.exe", base / "bin" / "yt-dlp.exe", base / "_internal" / "yt-dlp.exe"]
        for candidate in candidates:
            if candidate.is_file():
                return [str(candidate)]
    exe = shutil.which("yt-dlp")
    if exe:
        return [exe]
    try:
        import yt_dlp  # noqa: F401
        return [sys.executable, "-m", "yt_dlp"]
    except ImportError:
        return None


class Downloader:
    def __init__(self, root_dir: str | os.PathLike[str], normalize: bool = True):
        self.root_dir = Path(root_dir).resolve()
        self.output_dir = self.root_dir / "Downloads"
        self.normalize = normalize

    @staticmethod
    def _validate_remote_url(value: str) -> str:
        url = str(value).strip()
        parsed = urlsplit(url)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Only remote HTTP(S) URLs are supported")
        return url

    @property
    def available(self) -> bool:
        return ytdlp_command() is not None

    def _base_args(self) -> list[str]:
        command = ytdlp_command()
        if not command:
            raise RuntimeError("yt-dlp is not installed. Run: python -m pip install -U yt-dlp")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        ffmpeg = find_ffmpeg()
        args = command + [
            "--ignore-errors", "--no-abort-on-error", "--continue",
            "--retries", "5", "--fragment-retries", "5", "--socket-timeout", "30",
            "--newline", "--embed-metadata", "--embed-thumbnail",
            "-o", str(self.output_dir / "%(playlist_title|Unknown)s" / "%(playlist_index|0)02d - %(title).180B.%(ext)s"),
            "-f", "bestaudio/best",
        ]
        if os.name == "nt":
            args.append("--windows-filenames")
        if ffmpeg:
            args += ["--ffmpeg-location", ffmpeg, "--extract-audio", "--audio-format", "mp3", "--audio-quality", "0"]
            if self.normalize:
                args += ["--postprocessor-args", "ExtractAudio+ffmpeg:-af loudnorm=I=-14:TP=-1.5:LRA=11"]
        return args

    def list_playlists(self, profile_url: str, timeout: int = 90) -> list[str]:
        command = ytdlp_command()
        if not command:
            raise RuntimeError("yt-dlp is not installed")
        profile_url = self._validate_remote_url(profile_url)
        command += ["--flat-playlist", "--print", "%(webpage_url)s", "--no-warnings", profile_url]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
            if result.returncode not in (0, 1):
                log.warning("yt-dlp playlist listing exited with %s: %s", result.returncode, result.stderr[-500:])
            values = [line.strip() for line in result.stdout.splitlines() if line.strip()]
            # A SoundCloud profile exposes both tracks and sets; this action is specifically "download all sets".
            sets = [value for value in values if "/sets/" in value]
            return list(dict.fromkeys(sets or values))
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Playlist listing timed out") from exc

    def download(self, urls: Iterable[str], on_line: Callable[[str], None] | None = None) -> tuple[int, int]:
        report = on_line or (lambda _message: None)
        success = failed = 0
        for url in urls:
            clean_url = str(url).strip()
            if not clean_url:
                continue
            try:
                clean_url = self._validate_remote_url(clean_url)
            except ValueError as exc:
                failed += 1
                report(f"SKIPPED: {exc}")
                continue
            report(f"Starting: {clean_url[:100]}")
            command = self._base_args() + [clean_url]
            try:
                result = subprocess.run(
                    command, capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=3600, check=False,
                )
                output = (result.stdout or "") + "\n" + (result.stderr or "")
                for line in output.splitlines():
                    value = line.strip()
                    if value:
                        report(value[:220])
                has_item_error = any(line.lstrip().startswith("ERROR:") for line in output.splitlines())
                if result.returncode == 0 and not has_item_error:
                    success += 1
                    report(f"Completed: {clean_url[:100]}")
                else:
                    failed += 1
                    report(f"FAILED (exit {result.returncode}): {clean_url[:100]}")
            except subprocess.TimeoutExpired:
                failed += 1
                report(f"Timed out: {clean_url[:100]}")
            except Exception as exc:
                failed += 1
                log.exception("Download failed for %s", clean_url)
                report(f"ERROR: {exc}")
        return success, failed
