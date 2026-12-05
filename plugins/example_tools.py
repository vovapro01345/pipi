"""Example plugin: adds a command that displays the current track path."""
from pipi.plugin_api import BasePlugin, PluginContext


class Plugin(BasePlugin):
    id = "example_tools"
    name = "Example tools"
    version = "1.0.0"
    description = "Пример плагина: показывает путь к текущему треку."

    def on_load(self, context: PluginContext) -> None:
        self.context = context
        context.register_action("show_track_path", "Показать путь текущего трека", self.show_track_path)
        context.subscribe("track_changed", self.on_track_changed)

    def show_track_path(self) -> None:
        path = self.context.player.path
        self.context.app.notify(path or "Сейчас ничего не играет")

    def on_track_changed(self, path: str | None = None, **_kwargs) -> None:
        self.context.logger.info("Track changed: %s", path or "none")
