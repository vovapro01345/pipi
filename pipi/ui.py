"""Textual interface for PIPI."""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Header, Input, Label, ListItem, ListView, ProgressBar, Select, Static

from . import __version__
from .cover import CoverCache
from .downloader import Downloader
from .library import Library, Track, format_duration, load_track
from .plugin_manager import PluginManager
from .player import Player
from .visualizer import Spectrum

log = logging.getLogger(__name__)

THEMES = {
    "dracula": {"bg": "#282a36", "fg": "#f8f8f2", "primary": "#bd93f9", "accent": "#ff79c6", "dim": "#6272a4"},
    "nord": {"bg": "#2e3440", "fg": "#d8dee9", "primary": "#88c0d0", "accent": "#b48ead", "dim": "#4c566a"},
    "gruvbox": {"bg": "#282828", "fg": "#ebdbb2", "primary": "#d79921", "accent": "#b8bb26", "dim": "#504945"},
    "tokyo": {"bg": "#1a1b26", "fg": "#c0caf5", "primary": "#7aa2f7", "accent": "#bb9af7", "dim": "#414868"},
    "solarized": {"bg": "#002b36", "fg": "#839496", "primary": "#268bd2", "accent": "#2aa198", "dim": "#586e75"},
    "monokai": {"bg": "#272822", "fg": "#f8f8f2", "primary": "#f92672", "accent": "#a6e22e", "dim": "#75715e"},
}


def theme_css(name: str) -> str:
    theme = THEMES.get(name, THEMES["dracula"])
    return f"""
    Screen {{ background: {theme['bg']}; color: {theme['fg']}; }}
    #left, #center, #right {{ border: solid {theme['primary']}; }}
    #left:focus-within, #center:focus-within {{ border: solid {theme['accent']}; }}
    .panel-title {{ color: {theme['accent']}; text-style: bold; padding: 0 1; }}
    #desc {{ color: {theme['dim']}; }}
    #player-bar {{ background: {theme['bg']}; height: 3; }}
    #status {{ width: 31%; }}
    #progress {{ width: 54%; }}
    #vol {{ width: 15%; text-align: right; }}
    #cover {{ height: 18; content-align: center middle; }}
    #spectrum {{ height: 5; content-align: center middle; color: {theme['accent']}; }}
    #info {{ height: auto; padding: 1 1; }}
    #desc {{ height: auto; padding: 0 1; }}
    #left {{ width: 25%; }}
    #center {{ width: 46%; }}
    #right {{ width: 29%; }}
    #settings, #help-screen, #plugin-screen {{ padding: 1 2; }}
    .modal-title {{ text-style: bold; color: {theme['accent']}; padding-bottom: 1; }}
    """


class TrackList(DataTable):
    class Highlighted(Message):
        def __init__(self, index: int):
            super().__init__()
            self.index = index

    class Selected(Message):
        def __init__(self, index: int):
            super().__init__()
            self.index = index

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self.post_message(self.Highlighted(event.cursor_row))

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.post_message(self.Selected(event.cursor_row))


class InputScreen(ModalScreen[str | None]):
    def __init__(self, prompt: str, initial: str = ""):
        super().__init__()
        self.prompt = prompt
        self.initial = initial

    def compose(self) -> ComposeResult:
        with Vertical(id="settings"):
            yield Label(self.prompt, classes="modal-title")
            yield Input(value=self.initial, id="value")
            with Horizontal():
                yield Button("OK", id="ok", variant="primary")
                yield Button("Отмена", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#value", Input).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self.dismiss(self.query_one("#value", Input).value)
        else:
            self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)


class SettingsScreen(ModalScreen[bool]):
    def __init__(self, app: "PipiApp"):
        super().__init__()
        self.app_ref = app

    def compose(self) -> ComposeResult:
        store = self.app_ref.store
        with VerticalScroll(id="settings"):
            yield Label("⚙ Настройки PIPI", classes="modal-title")
            yield Label("Тема")
            yield Select([(name, name) for name in THEMES], value=store.get("theme", "dracula"), allow_blank=False, id="theme")
            yield Label("Качество обложек")
            yield Select([(f"{v}%", v) for v in (40, 60, 80, 100)], value=store.get("cover_quality", 80), allow_blank=False, id="quality")
            yield Label("Визуализатор")
            yield Select([("Выкл", "off"), ("Вкл", "on")], value="on" if store.get("visualizer", True) else "off", allow_blank=False, id="visualizer")
            yield Label("Вращение обложки")
            yield Select([("Выкл", "off"), ("Вкл", "on")], value="on" if store.get("spin_enabled", True) else "off", allow_blank=False, id="spin")
            yield Label("Скорость воспроизведения")
            speed = float(store.get("speed", 1.0))
            yield Select([(f"{v:.2f}×", v) for v in (0.50, 0.75, 1.00, 1.25, 1.50, 1.75, 2.00)], value=speed, allow_blank=False, id="speed")
            yield Label("Повтор")
            yield Select([("Выкл", "off"), ("Трек", "one"), ("Плейлист", "all")], value=store.get("repeat", "off"), allow_blank=False, id="repeat")
            yield Label("Нормализация громкости при загрузке")
            yield Select([("Выкл", "off"), ("Вкл", "on")], value="on" if store.get("normalize", True) else "off", allow_blank=False, id="normalize")
            with Horizontal():
                yield Button("Сохранить", id="save", variant="primary")
                yield Button("Закрыть", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close":
            self.dismiss(False)
            return
        if event.button.id != "save":
            return
        store = self.app_ref.store
        store.set("theme", self.query_one("#theme", Select).value)
        store.set("cover_quality", self.query_one("#quality", Select).value)
        store.set("visualizer", self.query_one("#visualizer", Select).value == "on")
        store.set("spin_enabled", self.query_one("#spin", Select).value == "on")
        store.set("normalize", self.query_one("#normalize", Select).value == "on")
        store.set("speed", float(self.query_one("#speed", Select).value))
        store.set("repeat", str(self.query_one("#repeat", Select).value))
        self.app_ref.apply_settings()
        self.dismiss(True)


class HelpScreen(ModalScreen[None]):
    TEXT = """PIPI — горячие клавиши

Навигация
  ↑ / ↓             выбор элемента
  Tab / Shift+Tab   переключение панелей
  Enter             открыть список / играть трек
  Esc               перейти к спискам

Воспроизведение
  Space             пауза / продолжить
  N / P             следующий / предыдущий трек
  , / .             перемотка −/+ 5 секунд
  + / -             громкость
  V                 вращение обложки
  F                 избранное
  Q                 добавить в очередь

Библиотека
  Ctrl+Q            очередь
  Ctrl+H            недавно прослушанные
  Ctrl+T            топ треков
  Ctrl+N            новый плейлист
  Ctrl+A            добавить трек в плейлист
  Ctrl+D            удалить трек из текущего плейлиста
  /                 фильтр текущего списка
  Ctrl+F            поиск по всей библиотеке
  Ctrl+S            сменить сортировку
  R                 пересканировать библиотеку
  E                 экспорт M3U
  D                 скачать плейлисты профиля (yt-dlp)

Прочее
  S                 настройки
  Ctrl+P            плагины
  F11               полноэкранный режим
  ?                 эта справка
  Ctrl+C            выход
"""

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="help-screen"):
            yield Static(self.TEXT)
            yield Button("Закрыть", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)


class PluginScreen(ModalScreen[None]):
    def __init__(self, manager: PluginManager):
        super().__init__()
        self.manager = manager
        self._keys: list[str] = []

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="plugin-screen"):
            yield Label("🧩 Плагины", classes="modal-title")
            statuses = self.manager.status()
            if not statuses:
                yield Static("Папка plugins пуста. Добавь туда файл плагина.")
            for item in statuses:
                state = item["state"]
                details = f"{item['name']}  v{item['version']}  [{state}]\n{item['description']}"
                if item["error"]:
                    details += f"\nОшибка: {item['error']}"
                yield Static(Text(details))
            if self.manager.actions:
                yield Label("Действия плагинов", classes="modal-title")
                for key, action in self.manager.actions.items():
                    index = len(self._keys)
                    self._keys.append(key)
                    yield Button(f"{action.title}  ({action.plugin_id})", id=f"plugin-action-{index}")
            yield Static("\nВключение и отключение: список plugins.enabled в config.json.")
            yield Button("Закрыть", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id or ""
        if button_id == "close":
            self.dismiss(None)
            return
        if button_id.startswith("plugin-action-"):
            try:
                index = int(button_id.rsplit("-", 1)[1])
                key = self._keys[index]
            except (ValueError, IndexError):
                return
            if not self.manager.run_action(key):
                self.app.notify("Действие плагина завершилось с ошибкой", severity="error")


class PipiApp(App):
    CSS = theme_css("dracula")
    TITLE = "PIPI"
    BINDINGS = [
        Binding("space", "toggle_play", "Play/Pause"),
        Binding("n", "next_track", "Next"),
        Binding("p", "prev_track", "Prev"),
        Binding("enter", "play_selected", "Play"),
        Binding("comma", "seek_back", "−5s"),
        Binding("period", "seek_forward", "+5s"),
        Binding("f", "toggle_fav", "Favorite"),
        Binding("q", "add_queue", "Queue"),
        Binding("c", "custom_cover", "Custom cover"),
        Binding("ctrl+q", "show_queue", "Queue list"),
        Binding("ctrl+h", "show_recent", "Recent"),
        Binding("ctrl+t", "show_top", "Top"),
        Binding("ctrl+n", "new_playlist", "New playlist"),
        Binding("ctrl+a", "add_to_playlist", "Add to playlist"),
        Binding("ctrl+d", "remove_from_playlist", "Remove from playlist"),
        Binding("ctrl+f", "global_search", "Search"),
        Binding("slash", "local_search", "Filter"),
        Binding("ctrl+s", "cycle_sort", "Sort"),
        Binding("s", "open_settings", "Settings"),
        Binding("v", "toggle_spin", "Cover spin"),
        Binding("f11", "toggle_fullscreen", "Fullscreen"),
        Binding("d", "download_all", "Download"),
        Binding("e", "export_m3u", "Export M3U"),
        Binding("r", "rescan", "Rescan"),
        Binding("ctrl+p", "open_plugins", "Plugins"),
        Binding("question_mark", "open_help", "Help"),
        Binding("plus,equal", "vol_up", "+Volume"),
        Binding("minus", "vol_down", "−Volume"),
        Binding("tab", "focus_next", "Next panel", show=False),
        Binding("shift+tab", "focus_prev", "Previous panel", show=False),
        Binding("escape", "focus_playlists", "Back", show=False),
        Binding("ctrl+c", "quit", "Quit"),
    ]

    def __init__(self, store, library: Library, player: Player, downloader: Downloader, plugins: PluginManager, config: dict):
        super().__init__()
        self.store = store
        self.library = library
        self.player = player
        self.downloader = downloader
        self.plugins = plugins
        self.config = config
        self.current_playlist: tuple[str, str] | None = None
        self.current_paths: list[str] = []
        self.displayed_paths: list[str] = []
        self.current_idx = -1
        self.queue: list[str] = []
        self.search_query = ""
        self.sort_mode = "name"
        self.fullscreen = False
        self.downloading = False
        self._last_progress = -1
        self._cover_angle = 0.0
        self._cover_started = time.monotonic()
        self._current_track: Track | None = None
        self.cover: CoverCache | None = None
        self.spectrum = Spectrum()
        self._scan_lock = threading.Lock()
        self._scan_thread: threading.Thread | None = None
        self._download_thread: threading.Thread | None = None
        self._closing = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal():
            with Vertical(id="left"):
                yield Label("📂 Плейлисты", classes="panel-title")
                yield ListView(id="playlists")
            with Vertical(id="center"):
                yield Label("🎵 Треки", classes="panel-title")
                yield TrackList(id="tracks", cursor_type="row", zebra_stripes=True)
            with VerticalScroll(id="right"):
                yield Static("", id="cover")
                yield Static("", id="spectrum")
                yield Static("Выбери трек", id="info")
                yield Static("", id="desc")
        with Horizontal(id="player-bar"):
            yield Static("⏹ STOPPED", id="status")
            yield ProgressBar(total=100, show_eta=False, id="progress")
            yield Static("🔊 80%", id="vol")
        yield Footer()

    def on_mount(self) -> None:
        self.title = f"PIPI v{__version__}"
        self.sub_title = "Open-source terminal music player"
        self.cover = CoverCache(Path(self.config["root_dir"]) / ".covers", int(self.store.get("cover_quality", 80)))
        self.apply_settings()
        self._build_playlist_list()
        if not self.player.available:
            self.notify(f"Аудиоустройство недоступно: {self.player.error}", severity="warning", timeout=8)
        self.set_interval(0.5, self._tick)
        self.set_interval(1 / 12, self._cover_tick)
        self._start_scan(initial=True)

    def on_unmount(self) -> None:
        self._closing = True
        # main() joins the scanner after App.run returns, before closing SQLite.
        # Do not block the Textual event loop here: call_from_thread may be waiting
        # for the event loop to dispatch a callback.
        self.spectrum.close()
        self.plugins.unload_all()
        self.player.close()

    def _post_from_worker(self, callback, *args, **kwargs) -> None:
        if self._closing:
            return
        try:
            self.call_from_thread(callback, *args, **kwargs)
        except RuntimeError:
            # Textual may already be shutting down when a background task ends.
            log.debug("Skipped UI callback after shutdown", exc_info=True)

    def apply_settings(self) -> None:
        # Textual App.stylesheet is a Stylesheet object, not a CSS string.
        # Replacing it breaks the next stylesheet update; use one named source
        # that can be replaced safely whenever the user changes themes.
        self.stylesheet.add_source(
            theme_css(str(self.store.get("theme", "dracula"))),
            read_from=("", "pipi-runtime-theme"),
            tie_breaker=100,
        )
        self.stylesheet.reparse()
        self.refresh_css(animate=False)
        self.refresh(layout=True)
        if self.cover:
            self.cover.set_quality(int(self.store.get("cover_quality", 80)))
        self.player.set_volume(float(self.store.get("volume", 0.8)))
        self.player.set_speed(float(self.store.get("speed", 1.0)))
        self.player.set_repeat(str(self.store.get("repeat", "off")))
        self.downloader.normalize = bool(self.store.get("normalize", True))
        if self.is_running:
            self._update_volume()

    def _start_scan(self, initial: bool = False) -> None:
        if self._closing:
            return
        if not self._scan_lock.acquire(blocking=False):
            if not initial:
                self.notify("Сканирование уже выполняется")
            return

        def worker() -> None:
            try:
                indexed, removed = self.library.scan(remove_missing=True)
                self._post_from_worker(self._after_scan, indexed, removed, initial)
            except Exception as exc:
                log.exception("Library scan failed")
                self._post_from_worker(self.notify, f"Ошибка сканирования: {exc}", severity="error")
            finally:
                self._scan_lock.release()

        self._scan_thread = threading.Thread(target=worker, name="pipi-library-scan", daemon=True)
        self._scan_thread.start()

    def _after_scan(self, indexed: int, removed: int, initial: bool) -> None:
        self._build_playlist_list()
        self._load_playlist("__all__", "")
        if not initial:
            self.notify(f"Сканирование завершено: {indexed} файлов, удалено записей: {removed}")
        elif indexed:
            self.notify(f"Библиотека: найдено {indexed} аудиофайлов")

    def _build_playlist_list(self) -> None:
        if not self.is_mounted:
            return
        view = self.query_one("#playlists", ListView)
        view.clear()
        entries = [
            ("__all__", f"🎵 Все треки ({len(self.store.all_paths())})"),
            ("__fav__", f"⭐ Избранное ({len(self.store.favs())})"),
            ("__queue__", f"▶ Очередь ({len(self.queue)})"),
            ("__recent__", "🕐 Недавно прослушанные"),
            ("__top__", "🔥 Топ прослушиваний"),
            ("__smart__", "✨ Ещё не слушал"),
        ]
        for key, label in entries:
            item = ListItem(Label(Text(label)))
            item.data = (key, "")
            view.append(item)
        for name in self.store.my_playlists():
            item = ListItem(Label(Text(f"📁 {name}")))
            item.data = (f"__mypl__:{name}", "")
            view.append(item)
        if view.children:
            view.index = 0

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if not event.item or not hasattr(event.item, "data"):
            return
        key, path = event.item.data
        self.current_playlist = (key, path)
        self._load_playlist(key, path)

    def _paths_for(self, key: str) -> list[str]:
        if key == "__all__":
            return self.store.all_paths()
        if key == "__fav__":
            return self.store.favs()
        if key == "__queue__":
            return list(self.queue)
        if key == "__recent__":
            return self.store.recent(300)
        if key == "__top__":
            return self.store.top(300)
        if key == "__smart__":
            return [path for path in self.store.all_paths() if self.store.plays(path) == 0]
        if key.startswith("__mypl__:"):
            return self.store.get_mypl(key.split(":", 1)[1])
        return []

    def _load_playlist(self, key: str, path: str) -> None:
        if key.startswith("__"):
            paths = self._paths_for(key)
        else:
            paths = []
        self.current_paths = [p for p in paths if os.path.isfile(p)]
        self.search_query = ""
        self._populate_tracks()

    def _populate_tracks(self) -> None:
        paths = list(self.current_paths)
        if self.search_query:
            query = self.search_query.casefold()
            def matches(path: str) -> bool:
                meta = self.store.track_meta(path) or (Path(path).stem, "", 0)
                return query in Path(path).name.casefold() or query in str(meta[0]).casefold() or query in str(meta[1]).casefold()
            paths = [path for path in paths if matches(path)]
        if self.sort_mode == "name":
            paths.sort(key=lambda p: (self.store.track_meta(p) or (Path(p).stem, "", 0))[0].casefold())
        elif self.sort_mode == "artist":
            paths.sort(key=lambda p: (str((self.store.track_meta(p) or ("", "", 0))[1]).casefold(), Path(p).name.casefold()))
        elif self.sort_mode == "duration":
            paths.sort(key=lambda p: -(self.store.track_meta(p) or ("", "", 0))[2])
        elif self.sort_mode == "date":
            paths.sort(key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0, reverse=True)
        self.displayed_paths = paths
        table = self.query_one("#tracks", TrackList)
        table.clear(columns=True)
        table.add_columns("★", "#", "Название", "Исполнитель", "Время")
        for index, path in enumerate(paths):
            meta = self.store.track_meta(path) or (Path(path).stem, "", 0.0)
            title, artist, duration = meta
            # Text objects disable Rich markup parsing for untrusted file tags.
            table.add_row(
                Text("★" if self.store.is_fav(path) else "·"),
                Text(str(index + 1)),
                Text(str(title)[:56]),
                Text(str(artist or "—")[:28]),
                Text(format_duration(duration)),
                key=str(index),
            )
        if paths:
            table.move_cursor(row=0)
            self._show_track(0)
        else:
            self.current_idx = -1
            self.query_one("#cover", Static).update("")
            self.query_one("#info", Static).update("Список пуст. Нажми R для сканирования.")
            self.query_one("#desc", Static).update("")
        table.focus()

    def on_track_list_highlighted(self, message: TrackList.Highlighted) -> None:
        self._show_track(message.index)

    def on_track_list_selected(self, message: TrackList.Selected) -> None:
        self._play_index(message.index)

    def _show_track(self, index: int) -> None:
        self.current_idx = index
        if not (0 <= index < len(self.displayed_paths)):
            return
        path = self.displayed_paths[index]
        track = load_track(path)
        self._current_track = track
        self._show_cover(path, track)
        fav = "★ " if self.store.is_fav(path) else ""
        info = Text()
        info.append(f"{fav}{track.title}\n", style="bold")
        info.append(f"{track.artist or '—'}\n", style="cyan")
        info.append(f"{format_duration(track.duration)} · ▶ {self.store.plays(path)}", style="dim")
        self.query_one("#info", Static).update(info)
        self.query_one("#desc", Static).update(Text(track.description[:1000] if track.description else "", style="dim italic"))
        self.plugins.emit("track_selected", path=path, track=track)

    def _show_cover(self, path: str, track: Track) -> None:
        if not self.cover:
            return
        angle = self._cover_angle if self.store.get("spin_enabled", True) else 0.0
        try:
            self.query_one("#cover", Static).update(self.cover.render(path, track.title, track.artist, angle=angle))
        except Exception:
            log.debug("Cover widget update failed", exc_info=True)

    def _cover_tick(self) -> None:
        if not self.store.get("spin_enabled", True):
            return
        if not (0 <= self.current_idx < len(self.displayed_paths)):
            return
        self._cover_angle = ((time.monotonic() - self._cover_started) * float(self.config.get("spin_speed", 45))) % 360
        path = self.displayed_paths[self.current_idx]
        if self._current_track is not None and self._current_track.path == path:
            self._show_cover(path, self._current_track)

    def _show_detached_track(self, path: str, track: Track) -> None:
        """Update now-playing details for a queue track outside the current list."""
        self._current_track = track
        self._show_cover(path, track)
        info = Text()
        info.append(f"{track.title}\n", style="bold")
        info.append(f"{track.artist or '—'}\n", style="cyan")
        info.append(f"{format_duration(track.duration)} · ▶ {self.store.plays(path)}", style="dim")
        self.query_one("#info", Static).update(info)
        self.query_one("#desc", Static).update(Text(track.description[:1000] if track.description else "", style="dim italic"))

    def _play_detached(self, path: str) -> bool:
        if not os.path.isfile(path):
            return False
        track = load_track(path)
        if not self.player.play(path, track.duration):
            return False
        if path in self.displayed_paths:
            self.current_idx = self.displayed_paths.index(path)
            self._show_track(self.current_idx)
        else:
            self._show_detached_track(path, track)
        self._update_status()
        self._update_volume()
        self.plugins.emit("track_changed", path=path, track=track)
        return True

    def _play_index(self, index: int) -> None:
        if not (0 <= index < len(self.displayed_paths)):
            return
        path = self.displayed_paths[index]
        if self._play_detached(path):
            self.current_idx = index
        else:
            self.notify("Не удалось воспроизвести файл. Проверь формат и FFmpeg.", severity="error")

    def _play_next(self) -> None:
        while self.queue:
            candidate = self.queue.pop(0)
            if self._play_detached(candidate):
                self._build_playlist_list()
                self.notify(f"Из очереди: {Path(candidate).name}")
                return
        next_index = self.current_idx + 1
        if next_index < len(self.displayed_paths):
            self._play_index(next_index)
        elif self.player.repeat() == "all" and self.displayed_paths:
            self._play_index(0)
        else:
            self.player.stop()
            self._update_status()

    def action_play_selected(self) -> None:
        self._play_index(self.current_idx)

    def action_toggle_play(self) -> None:
        if self.player.state == "stopped":
            self._play_index(self.current_idx)
        else:
            self.player.toggle_pause()
            self._update_status()

    def action_next_track(self) -> None:
        self._play_next()

    def action_prev_track(self) -> None:
        if self.player.position() > 3:
            self.player.seek(0)
        elif self.current_idx > 0:
            self._play_index(self.current_idx - 1)

    def action_seek_back(self) -> None:
        self.player.seek_rel(-int(self.config.get("seek_step", 5)))

    def action_seek_forward(self) -> None:
        self.player.seek_rel(int(self.config.get("seek_step", 5)))

    def action_vol_up(self) -> None:
        self.player.set_volume(self.player.volume() + 0.05)
        self._update_volume()

    def action_vol_down(self) -> None:
        self.player.set_volume(self.player.volume() - 0.05)
        self._update_volume()

    def _update_volume(self) -> None:
        if self.is_mounted:
            value = self.player.volume()
            self.query_one("#vol", Static).update(f"🔊 {round(value * 100)}%")

    def _update_status(self) -> None:
        state = self.player.state
        icon = {"playing": "▶", "paused": "⏸", "stopped": "⏹"}.get(state, "⏹")
        self.query_one("#status", Static).update(f"{icon} {state.upper()}")

    def _tick(self) -> None:
        if self.player.is_finished():
            repeat = self.player.repeat()
            old_path = self.player.path
            self.player.stop(record=True)
            if repeat == "one" and old_path:
                if old_path in self.displayed_paths:
                    self._play_index(self.displayed_paths.index(old_path))
                elif not self._play_detached(old_path):
                    self._play_next()
            else:
                self._play_next()
            return
        if self.player.path and self.player.duration > 0:
            pos = self.player.position()
            progress = self.query_one("#progress", ProgressBar)
            progress.update(total=max(1, self.player.duration), progress=min(pos, self.player.duration))
            icon = "▶" if self.player.state == "playing" else "⏸"
            self.query_one("#status", Static).update(f"{icon} {format_duration(pos)} / {format_duration(self.player.duration)}")
            if self.store.get("visualizer", True) and self.player.state == "playing":
                bars = self.spectrum.bars_at(self.player.path, pos)
                if bars:
                    self.query_one("#spectrum", Static).update(bars)

    def action_toggle_fav(self) -> None:
        if not (0 <= self.current_idx < len(self.displayed_paths)):
            return
        path = self.displayed_paths[self.current_idx]
        added = self.store.toggle_fav(path)
        self.notify(Text(("Добавлено в избранное: " if added else "Удалено из избранного: ") + Path(path).name))
        self._build_playlist_list()
        self._populate_tracks()

    def action_add_queue(self) -> None:
        if not (0 <= self.current_idx < len(self.displayed_paths)):
            return
        path = self.displayed_paths[self.current_idx]
        self.queue.append(path)
        self._build_playlist_list()
        self.notify(Text(f"Добавлено в очередь: {Path(path).name}"))

    def action_custom_cover(self) -> None:
        if self.cover is None or not (0 <= self.current_idx < len(self.displayed_paths)):
            self.notify("Сначала выбери трек", severity="warning")
            return
        path = self.displayed_paths[self.current_idx]
        def callback(value: str | None) -> None:
            if value is None:
                return
            if self.cover and self.cover.set_custom_cover(path, value.strip()):
                self._show_track(self.current_idx)
                self.notify("Своя обложка сохранена" if value.strip() else "Своя обложка удалена")
            else:
                self.notify("Не удалось открыть изображение", severity="error")
        self.push_screen(InputScreen("Путь к изображению (пусто — удалить свою обложку):"), callback)

    def action_show_queue(self) -> None:
        self.current_playlist = ("__queue__", "")
        self._load_playlist("__queue__", "")

    def action_show_recent(self) -> None:
        self.current_playlist = ("__recent__", "")
        self._load_playlist("__recent__", "")

    def action_show_top(self) -> None:
        self.current_playlist = ("__top__", "")
        self._load_playlist("__top__", "")

    def action_new_playlist(self) -> None:
        def callback(name: str | None) -> None:
            if name and name.strip():
                try:
                    self.store.save_mypl(name.strip(), [])
                    self._build_playlist_list()
                    self.notify(Text(f"Создан плейлист: {name.strip()}"))
                except ValueError as exc:
                    self.notify(str(exc), severity="warning")
        self.push_screen(InputScreen("Название нового плейлиста:"), callback)

    def action_add_to_playlist(self) -> None:
        if not (0 <= self.current_idx < len(self.displayed_paths)):
            return
        path = self.displayed_paths[self.current_idx]
        playlists = self.store.my_playlists()
        if not playlists:
            self.notify("Сначала создай плейлист: Ctrl+N", severity="warning")
            return
        def callback(name: str | None) -> None:
            if not name:
                return
            target = name.strip()
            if target not in playlists:
                self.notify("Плейлист с таким именем не найден", severity="warning")
                return
            tracks = self.store.get_mypl(target)
            if path not in tracks:
                tracks.append(path)
                self.store.save_mypl(target, tracks)
                self.notify(Text(f"Добавлено в «{target}»"))
                self._build_playlist_list()
        self.push_screen(InputScreen("Введи точное имя плейлиста:", playlists[0]), callback)

    def action_remove_from_playlist(self) -> None:
        if not (0 <= self.current_idx < len(self.displayed_paths)):
            return
        if not self.current_playlist or not self.current_playlist[0].startswith("__mypl__:"):
            self.notify("Открой пользовательский плейлист перед удалением", severity="warning")
            return
        name = self.current_playlist[0].split(":", 1)[1]
        path = self.displayed_paths[self.current_idx]
        self.store.save_mypl(name, [p for p in self.store.get_mypl(name) if p != path])
        self._load_playlist(self.current_playlist[0], "")
        self.notify("Трек удалён из плейлиста")

    def action_local_search(self) -> None:
        def callback(query: str | None) -> None:
            self.search_query = (query or "").strip()
            self._populate_tracks()
        self.push_screen(InputScreen("Фильтр текущего списка:"), callback)

    def action_global_search(self) -> None:
        def callback(query: str | None) -> None:
            if query and query.strip():
                self.current_paths = self.store.search(query.strip())
                self.current_playlist = ("__search__", "")
                self.search_query = ""
                self._populate_tracks()
                self.notify(f"Найдено: {len(self.current_paths)}")
        self.push_screen(InputScreen("Поиск по библиотеке:"), callback)

    def action_cycle_sort(self) -> None:
        modes = ["name", "artist", "date", "duration"]
        self.sort_mode = modes[(modes.index(self.sort_mode) + 1) % len(modes)]
        self._populate_tracks()
        self.notify(f"Сортировка: {self.sort_mode}")

    def action_focus_next(self) -> None:
        playlists = self.query_one("#playlists", ListView)
        tracks = self.query_one("#tracks", TrackList)
        (tracks if self.focused is playlists else playlists).focus()

    def action_focus_prev(self) -> None:
        playlists = self.query_one("#playlists", ListView)
        tracks = self.query_one("#tracks", TrackList)
        (playlists if self.focused is tracks else tracks).focus()

    def action_focus_playlists(self) -> None:
        self.query_one("#playlists", ListView).focus()

    def action_toggle_spin(self) -> None:
        enabled = not self.store.get("spin_enabled", True)
        self.store.set("spin_enabled", enabled)
        self.notify("Вращение включено" if enabled else "Вращение выключено")

    def action_toggle_fullscreen(self) -> None:
        self.fullscreen = not self.fullscreen
        self.query_one("#left").styles.display = "none" if self.fullscreen else "block"
        self.query_one("#center").styles.display = "none" if self.fullscreen else "block"
        self.query_one("#right").styles.width = "100%" if self.fullscreen else "29%"

    def action_open_settings(self) -> None:
        self.push_screen(SettingsScreen(self))

    def action_open_help(self) -> None:
        self.push_screen(HelpScreen())

    def action_open_plugins(self) -> None:
        self.push_screen(PluginScreen(self.plugins))

    def action_download_all(self) -> None:
        if self.downloading:
            self.notify("Загрузка уже выполняется")
            return
        if not self.downloader.available:
            self.notify("yt-dlp не найден. Установи зависимости из requirements.txt", severity="warning")
            return
        profile = str(self.store.get("profile_url", self.config.get("profile_url", ""))).strip()
        if not profile:
            self.notify("Укажи profile_url в config.json", severity="warning")
            return
        self.downloading = True
        self.notify("Получаю список плейлистов…")

        def worker() -> None:
            try:
                urls = self.downloader.list_playlists(profile)
                if not urls:
                    self._post_from_worker(self.notify, "Плейлисты не найдены или источник недоступен", severity="warning")
                else:
                    success, failed = self.downloader.download(urls, lambda message: log.info("yt-dlp: %s", message))
                    self._post_from_worker(self.notify, f"Загрузка завершена: {success} успешно, {failed} с ошибками")
                if not self._closing:
                    self._post_from_worker(self._start_scan, False)
            except Exception as exc:
                log.exception("Download task failed")
                self._post_from_worker(self.notify, f"Ошибка загрузки: {exc}", severity="error")
            finally:
                self.downloading = False
        self._download_thread = threading.Thread(target=worker, name="pipi-download", daemon=True)
        self._download_thread.start()

    def action_export_m3u(self) -> None:
        if not self.displayed_paths:
            self.notify("Список пуст", severity="warning")
            return
        export_dir = Path(self.config["root_dir"]) / "Playlists"
        export_dir.mkdir(parents=True, exist_ok=True)
        label = self.current_playlist[0] if self.current_playlist else "playlist"
        safe_name = "".join(c for c in label.replace("__", "") if c.isalnum() or c in "-_ ").strip() or "playlist"
        target = export_dir / f"{safe_name}.m3u8"
        try:
            with target.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write("#EXTM3U\n")
                for path in self.displayed_paths:
                    track = load_track(path)
                    artist = (track.artist or "").replace("\r", " ").replace("\n", " ")
                    title = (track.title or Path(path).stem).replace("\r", " ").replace("\n", " ")
                    handle.write(f"#EXTINF:{int(track.duration)},{artist} - {title}\n")
                    handle.write(path + "\n")
            self.notify(f"Плейлист сохранён: {target}")
        except OSError as exc:
            self.notify(f"Не удалось экспортировать: {exc}", severity="error")

    def action_rescan(self) -> None:
        self.notify("Сканирую музыкальную библиотеку…")
        self._start_scan(initial=False)

