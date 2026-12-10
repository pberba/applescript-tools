"""Optional, read-only observations from the AppleScript emulator."""

from typing import Literal, Protocol

from applescript_tools import ast as A

BranchOutcome = Literal["taken", "assumed", "forced"]


class EmulationObserver(Protocol):
    """Collect execution facts using the AST objects the emulator visits.

    Treat the AST as read-only. `emulate_file` uses the same observer
    across all exploration attempts.
    """

    def script_loaded(self, script: A.Script, name: str) -> None:
        """The input script or a nested script whose AST became available."""
        ...

    def branch_taken(self, statement: A.IfStatement, taken: bool, outcome: BranchOutcome) -> None:
        """The chosen side of an if, after applying assumptions or overrides."""
        ...

    def handler_called(self, call: A.HandlerCall, handler: A.Handler | None) -> None:
        """A call site was reached. A second notification gives its local handler when resolved."""
        ...
