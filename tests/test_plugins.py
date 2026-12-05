from pathlib import Path
from types import SimpleNamespace

from pipi.plugin_manager import PluginManager


class FakeApp:
    def __init__(self):
        self.store = object()
        self.player = SimpleNamespace(path="song.mp3")
        self.library = object()
        self.messages = []

    def notify(self, message):
        self.messages.append(message)


def test_plugin_load_and_action(tmp_path: Path):
    plugin_dir = tmp_path / "plugins"
    plugin_dir.mkdir()
    (plugin_dir / "test_plugin.py").write_text(
        "from pipi.plugin_api import BasePlugin\n"
        "class Plugin(BasePlugin):\n"
        " id='test_plugin'\n"
        " name='Test plugin'\n"
        " def on_load(self, context):\n"
        "  context.register_action('hello', 'Say hello', lambda: context.app.notify('hello'))\n",
        encoding="utf-8",
    )
    app = FakeApp()
    manager = PluginManager(app, plugin_dir, ["test_plugin"])
    loaded, failed = manager.load_enabled()

    assert (loaded, failed) == (1, 0)
    assert manager.run_action("test_plugin:hello") is True
    assert app.messages == ["hello"]
    manager.unload_all()


def test_failed_plugin_load_cleans_up_events_and_actions(tmp_path: Path):
    plugin_dir = tmp_path / "plugins"
    plugin_dir.mkdir()
    (plugin_dir / "broken_plugin.py").write_text(
        "from pipi.plugin_api import BasePlugin\n"
        "class Plugin(BasePlugin):\n"
        " id='broken_plugin'\n"
        " def on_load(self, context):\n"
        "  context.subscribe('track_changed', lambda **kw: None)\n"
        "  context.register_action('oops', 'Oops', lambda: None)\n"
        "  raise RuntimeError('load failed')\n",
        encoding="utf-8",
    )
    manager = PluginManager(FakeApp(), plugin_dir, ["broken_plugin"])
    loaded, failed = manager.load_enabled()
    assert (loaded, failed) == (0, 1)
    assert manager.events == {}
    assert manager.actions == {}
    assert manager.subscriptions == {}
