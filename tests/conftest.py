import pytest


@pytest.fixture(autouse=True)
def strict_models(monkeypatch):
    """In tests, a bug inside an emulator model ends the run (status
    `emulator_error`) instead of being recorded as a `model_error` and
    skipped, so it can't hide behind an unknown value. A test of that
    recording passes `strict_models=False`."""
    from applescript_tools.emulator.core import render
    from applescript_tools.emulator.core.interpreter import Emulator

    monkeypatch.setattr(Emulator, "STRICT_MODELS", True)
    monkeypatch.setattr(render, "STRICT", True)  # and so does a node the printer fails on
