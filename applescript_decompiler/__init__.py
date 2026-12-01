"""The old name of `applescript_tools`, kept so existing imports work:
`applescript_decompiler.ast` is `applescript_tools.ast`, and so on for every
module. New code should import `applescript_tools`."""

from applescript_tools._compat import install as _install

_install()

from applescript_tools import NaiveStringAnalyzer, OSAMinerDecryptAnalyzer  # noqa: E402,F401
