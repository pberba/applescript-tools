"""Routes Apple events and property gets to the application's model (by
name or bundle id), or to GenericApp. The answers file's [apps] section
comes first, so an analyst's answer always wins over a model."""

from __future__ import annotations

from typing import Dict

from applescript_decompiler.emulator.models.apps.base import App
from applescript_decompiler.emulator.models.apps.finder import Finder
from applescript_decompiler.emulator.models.apps.generic import GenericApp
from applescript_decompiler.emulator.models.apps.system_events import SystemEvents
from applescript_decompiler.emulator.models.apps.terminal import Terminal

MODELS = (Finder, SystemEvents, Terminal)


class AppRouter:
    def __init__(self, emu):
        self.emu = emu
        self._by_name = {name.lower(): model for model in MODELS for name in model.names}
        self._apps: Dict[str, App] = {}

    def app(self, name: str) -> App:
        """The model of the application called (or with the bundle id) `name`."""
        key = name.strip().lower()
        if key not in self._apps:
            model = self._by_name.get(key, GenericApp)
            self._apps[key] = model(self.emu, name)
        return self._apps[key]

    def command(self, app: str, code: str, d, params: dict, seq: int, src: str):
        """The reply to a command sent to `app`, whose `apple_event` is `seq`."""
        found, value = self.emu.answers.app_get(app, src)
        if found:
            self.emu.update_event(seq, answered_by="answers", value=value)
            return _from_json(value)
        return self.app(app).command(code, d, params, seq, src)

    def get(self, app: str, src: str, node):
        """(found, value, answered_by) for `get <src>` sent to `app`."""
        found, value = self.emu.answers.app_get(app, src)
        if found:
            return True, value, "answers"
        return self.app(app).get(src, node)


def _from_json(value):
    from applescript_decompiler.emulator.core.interpreter import _from_json as convert

    return convert(value)
