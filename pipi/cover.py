"""Album-art extraction and compact terminal rendering."""
from __future__ import annotations

import hashlib
import io
import logging
import os
from pathlib import Path

from rich.style import Style
from rich.text import Text

log = logging.getLogger(__name__)


def _image_from_tags(path: str):
    try:
        from mutagen import File as MutagenFile
        from mutagen.id3 import APIC
        audio = MutagenFile(path)
        tags = getattr(audio, "tags", None) if audio else None
        if tags:
            for tag in tags.values():
                if isinstance(tag, APIC):
                    from PIL import Image
                    return Image.open(io.BytesIO(tag.data)).convert("RGB")
            covr = tags.get("covr") if hasattr(tags, "get") else None
            if covr:
                from PIL import Image
                return Image.open(io.BytesIO(bytes(covr[0]))).convert("RGB")
    except Exception as exc:
        log.debug("Embedded cover extraction failed for %s: %s", path, exc)
    folder = Path(path).parent
    for name in ("cover.jpg", "folder.jpg", "album.jpg", "front.jpg", "cover.png"):
        candidate = folder / name
        if candidate.is_file():
            try:
                from PIL import Image
                with Image.open(candidate) as image:
                    return image.convert("RGB")
            except Exception:
                continue
    return None


def _placeholder(title: str, artist: str, size: int = 256):
    from PIL import Image, ImageDraw
    digest = hashlib.sha256(f"{title}|{artist}".encode("utf-8", errors="replace")).digest()
    c1 = (35 + digest[0] % 80, 35 + digest[1] % 80, 45 + digest[2] % 90)
    c2 = (digest[3] % 50, 70 + digest[4] % 100, 100 + digest[5] % 100)
    image = Image.new("RGB", (size, size))
    pixels = image.load()
    for y in range(size):
        ratio = y / max(1, size - 1)
        color = tuple(int(c1[i] * (1 - ratio) + c2[i] * ratio) for i in range(3))
        for x in range(size):
            pixels[x, y] = color
    draw = ImageDraw.Draw(image)
    draw.ellipse((size * .20, size * .20, size * .80, size * .80), outline=(185, 190, 210), width=3)
    draw.ellipse((size * .43, size * .43, size * .57, size * .57), fill=(200, 200, 210))
    return image


class CoverCache:
    def __init__(self, cache_dir: str | os.PathLike[str], quality: int = 80):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.quality = max(40, min(100, int(quality)))
        self.memory: dict[str, object] = {}

    def set_quality(self, quality: int) -> None:
        value = max(40, min(100, int(quality)))
        if value != self.quality:
            self.quality = value
            self.memory.clear()

    def _custom_path(self, path: str) -> Path:
        digest = hashlib.sha256(str(Path(path).resolve()).encode("utf-8", errors="replace")).hexdigest()
        return self.cache_dir / f"custom-{digest}.jpg"

    def set_custom_cover(self, track_path: str, image_path: str) -> bool:
        try:
            from PIL import Image
            target = self._custom_path(track_path)
            if not image_path.strip():
                target.unlink(missing_ok=True)
            else:
                with Image.open(image_path) as source:
                    image = source.convert("RGB")
                    image.thumbnail((600, 600), Image.Resampling.LANCZOS)
                    image.save(target, "JPEG", quality=92, optimize=True)
            prefix = str(Path(track_path).resolve()) + "|"
            for key in [key for key in self.memory if key.startswith(prefix)]:
                self.memory.pop(key, None)
            return True
        except Exception as exc:
            log.warning("Custom cover update failed: %s", exc)
            return False

    def _cache_path(self, path: str) -> Path:
        try:
            stat = os.stat(path)
            identity = f"{Path(path).resolve()}|{stat.st_mtime_ns}|{stat.st_size}|{self.quality}"
        except OSError:
            identity = f"{Path(path).resolve()}|missing|{self.quality}"
        digest = hashlib.sha256(identity.encode("utf-8", errors="replace")).hexdigest()
        return self.cache_dir / f"{digest}.jpg"

    def get(self, path: str, title: str = "", artist: str = ""):
        normalized = str(Path(path).resolve())
        try:
            stat = os.stat(path)
            signature = f"{stat.st_mtime_ns}|{stat.st_size}"
        except OSError:
            signature = "missing"
        key = f"{normalized}|{signature}|{self.quality}"
        if key in self.memory:
            return self.memory[key]
        from PIL import Image
        custom = self._custom_path(path)
        cached = custom if custom.is_file() else self._cache_path(path)
        image = None
        if cached.is_file():
            try:
                with Image.open(cached) as source:
                    image = source.convert("RGB")
            except Exception:
                try:
                    cached.unlink()
                except OSError:
                    pass
        if image is None:
            image = _image_from_tags(path) or _placeholder(title or Path(path).stem, artist)
            image.thumbnail((180 + self.quality * 2, 180 + self.quality * 2), Image.Resampling.LANCZOS)
            try:
                image.save(cached, "JPEG", quality=self.quality, optimize=True)
            except OSError as exc:
                log.debug("Could not cache cover: %s", exc)
        self.memory[key] = image
        if len(self.memory) > 80:
            self.memory.pop(next(iter(self.memory)))
        return image

    def render(self, path: str, title: str = "", artist: str = "", width: int = 32, height: int = 14, angle: float = 0.0) -> Text:
        from PIL import Image
        text = Text()
        try:
            image = self.get(path, title, artist).copy()
            if angle:
                # Small perspective-like tilt: rotate and crop into a fixed preview area.
                image = image.rotate(float(angle) * 0.22, resample=Image.Resampling.BICUBIC)
            image = image.resize((width, height * 2), Image.Resampling.LANCZOS)
            px = image.load()
            for y in range(0, height * 2, 2):
                for x in range(width):
                    top = px[x, y]
                    bottom = px[x, y + 1]
                    style = Style(color=f"rgb({top[0]},{top[1]},{top[2]})", bgcolor=f"rgb({bottom[0]},{bottom[1]},{bottom[2]})")
                    text.append("▀", style=style)
                if y + 2 < height * 2:
                    text.append("\n")
        except Exception as exc:
            log.debug("Cover render failed for %s: %s", path, exc)
            return Text("\n  [ обложка недоступна ]\n", style="dim")
        return text
