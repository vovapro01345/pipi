"""Small, documented API exposed to PIPI extensions."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable

EventHandler = Callable[..., None]
ActionHandler = Callable[[], Any]


class BasePlugin:
    id = "unnamed"
    name = "Unnamed plugin"
    version = "0.0.0"
    description = ""

    def on_load(self, context: "PluginContext") -> None:
        """Called once after the plugin has been imported."""

    def on_unload(self) -> None:
        """Called before the application exits."""


@dataclass(slots=True)
class PluginAction:
    plugin_id: str
    action_id: str
    title: str
    callback: ActionHandler


class PluginContext:
    def __init__(self, app: Any, plugin_id: str, action_sink: dict[str, PluginAction], event_sink: dict[str, list[EventHandler]], subscription_sink: dict[str, list[tuple[str, EventHandler]]]):
        self.app = app
        self.store = app.store
        self.player = app.player
        self.library = app.library
        self.plugin_id = plugin_id
        self._actions = action_sink
        self._events = event_sink
        self._subscriptions = subscription_sink
        self.logger = logging.getLogger(f"pipi.plugin.{plugin_id}")

    def register_action(self, action_id: str, title: str, callback: ActionHandler) -> None:
        if not action_id or not action_id.replace("_", "").isalnum():
            raise ValueError("action_id must contain only letters, digits and underscores")
        key = f"{self.plugin_id}:{action_id}"
        if key in self._actions:
            raise ValueError(f"Action already registered: {key}")
        self._actions[key] = PluginAction(self.plugin_id, action_id, str(title), callback)

    def subscribe(self, event_name: str, callback: EventHandler) -> None:
        if not event_name or not callable(callback):
            raise ValueError("A valid event name and callback are required")
        self._events.setdefault(event_name, []).append(callback)
        self._subscriptions.setdefault(self.plugin_id, []).append((event_name, callback))

    def emit(self, event_name: str, **payload: Any) -> None:
        for callback in list(self._events.get(event_name, [])):
            try:
                callback(**payload)
            except Exception:
                self.logger.exception("Event callback failed: %s", event_name)
