"""Plugin discovery, opt-in loading and lifecycle management."""
from __future__ import annotations

import importlib.util
import logging
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from .plugin_api import BasePlugin, PluginAction, PluginContext

log = logging.getLogger(__name__)
_VALID_ID = re.compile(r"^[a-zA-Z0-9_-]{1,48}$")


class PluginManager:
    def __init__(self, app: Any, plugin_dir: str | Path, enabled: list[str] | None = None):
        self.app = app
        self.plugin_dir = Path(plugin_dir).resolve()
        self.enabled = set(enabled or [])
        self.modules: dict[str, ModuleType] = {}
        self.instances: dict[str, BasePlugin] = {}
        self.errors: dict[str, str] = {}
        self.actions: dict[str, PluginAction] = {}
        self.events: dict[str, list] = {}
        self.subscriptions: dict[str, list[tuple[str, object]]] = {}

    def discover(self) -> list[Path]:
        self.plugin_dir.mkdir(parents=True, exist_ok=True)
        return sorted(
            p for p in self.plugin_dir.glob("*.py")
            if p.is_file() and not p.is_symlink() and not p.name.startswith("_")
        )

    def load_enabled(self) -> tuple[int, int]:
        loaded = failed = 0
        for path in self.discover():
            plugin_id = path.stem
            if plugin_id not in self.enabled:
                continue
            if not _VALID_ID.fullmatch(plugin_id):
                self.errors[plugin_id] = "Invalid plugin file name"
                failed += 1
                continue
            try:
                self._load_file(path, plugin_id)
                loaded += 1
            except Exception as exc:
                self.errors[plugin_id] = f"{type(exc).__name__}: {exc}"
                log.exception("Plugin %s failed to load", plugin_id)
                failed += 1
        return loaded, failed

    def _load_file(self, path: Path, plugin_id: str) -> None:
        module_name = f"pipi_external_plugin_{plugin_id}"
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            raise ImportError("Could not create an import specification")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        instance: BasePlugin | None = None
        try:
            spec.loader.exec_module(module)
            plugin_class = getattr(module, "Plugin", None)
            if not isinstance(plugin_class, type) or not issubclass(plugin_class, BasePlugin):
                raise TypeError("Plugin file must export class Plugin(BasePlugin)")
            instance = plugin_class()
            declared_id = str(getattr(instance, "id", ""))
            if declared_id != plugin_id:
                raise ValueError(f"Plugin class id must match file name ({plugin_id})")
            context = PluginContext(self.app, plugin_id, self.actions, self.events, self.subscriptions)
            instance.on_load(context)
            self.modules[plugin_id] = module
            self.instances[plugin_id] = instance
            self.errors.pop(plugin_id, None)
            log.info("Loaded plugin %s (%s)", plugin_id, getattr(instance, "version", "?"))
        except Exception:
            if instance is not None:
                try:
                    instance.on_unload()
                except Exception:
                    log.exception("Plugin %s cleanup after failed load also failed", plugin_id)
            sys.modules.pop(module_name, None)
            self._remove_plugin_bindings(plugin_id)
            raise

    def _remove_plugin_bindings(self, plugin_id: str) -> None:
        for key in [key for key, action in self.actions.items() if action.plugin_id == plugin_id]:
            self.actions.pop(key, None)
        for event_name, callback in self.subscriptions.pop(plugin_id, []):
            handlers = self.events.get(event_name, [])
            self.events[event_name] = [handler for handler in handlers if handler is not callback]
            if not self.events[event_name]:
                self.events.pop(event_name, None)

    def emit(self, event_name: str, **payload: Any) -> None:
        for callback in list(self.events.get(event_name, [])):
            try:
                callback(**payload)
            except Exception:
                log.exception("Plugin event handler failed: %s", event_name)

    def run_action(self, key: str) -> bool:
        action = self.actions.get(key)
        if not action:
            return False
        try:
            action.callback()
            return True
        except Exception:
            log.exception("Plugin action failed: %s", key)
            return False

    def unload_all(self) -> None:
        for plugin_id, instance in reversed(list(self.instances.items())):
            try:
                instance.on_unload()
            except Exception:
                log.exception("Plugin %s shutdown failed", plugin_id)
            sys.modules.pop(f"pipi_external_plugin_{plugin_id}", None)
        self.instances.clear()
        self.modules.clear()
        self.actions.clear()
        self.events.clear()
        self.subscriptions.clear()

    def status(self) -> list[dict[str, str]]:
        result = []
        for path in self.discover():
            plugin_id = path.stem
            instance = self.instances.get(plugin_id)
            result.append({
                "id": plugin_id,
                "name": str(getattr(instance, "name", plugin_id)),
                "version": str(getattr(instance, "version", "—")),
                "state": "loaded" if instance else ("error" if plugin_id in self.errors else ("enabled" if plugin_id in self.enabled else "disabled")),
                "description": str(getattr(instance, "description", "")),
                "error": self.errors.get(plugin_id, ""),
            })
        return result
