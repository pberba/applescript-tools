"""Any application without a model: its commands are recorded and their
results are unknown, unless the answers file's [apps] answers them."""

from __future__ import annotations

from applescript_decompiler.emulator.models.apps.base import App


class GenericApp(App):
    pass
