"""What the ObjC models share: the result for selectors that aren't
modelled (UNHANDLED), encodings, constants of `current application`, and
`new()` for an object of a class."""

from __future__ import annotations

from typing import Any

from applescript_tools.emulator.core import values as V

CURRENT_APP = V.ObjCRef("current application")  # no cls: not a Cocoa class

UNHANDLED = object()

ENCODINGS = {1: "ascii", 4: "utf-8", 5: "latin-1", 10: "utf-16", 30: "mac_roman", 2: "euc_jp", 8: "shift_jis"}

CONSTANTS = {
    "NSUTF8StringEncoding": 4, "NSASCIIStringEncoding": 1, "NSISOLatin1StringEncoding": 5,
    "NSUnicodeStringEncoding": 10, "NSMacOSRomanStringEncoding": 30,
    "NSPasteboardTypeString": "public.utf8-plain-text", "NSStringPboardType": "NSStringPboardType",
    "NSDataBase64EncodingEndLineWithLineFeed": 16, "NSDataBase64DecodingIgnoreUnknownCharacters": 1,
    "NSUTF16StringEncoding": 10,
    "NSNotFound": 9223372036854775807, "NSCaseInsensitiveSearch": 1, "NSLiteralSearch": 2,
    "NSRegularExpressionSearch": 1024,
    "NSJSONWritingPrettyPrinted": 1, "NSJSONWritingSortedKeys": 2, "NSJSONWritingFragmentsAllowed": 4,
    "NSJSONWritingWithoutEscapingSlashes": 8, "NSJSONReadingMutableContainers": 1,
    "NSJSONReadingMutableLeaves": 2, "NSJSONReadingFragmentsAllowed": 4,
}

# mutable subclasses answer their base class's selectors
BASE_CLASSES = {"NSMutableString": "NSString", "NSMutableArray": "NSArray", "NSMutableDictionary": "NSDictionary",
         "NSMutableURLRequest": "NSURLRequest", "NSMutableData": "NSData"}

# functions callable as `current application's NSHomeDirectory()`
FUNCTIONS = {"NSHomeDirectory", "NSUserName", "NSFullUserName", "NSTemporaryDirectory"}


def new(cls: str, value: Any = None, label: str = "", **state) -> V.ObjCRef:
    ref = V.ObjCRef(label or f"«{cls}»", cls=cls, value=value)
    ref.state.update(state)
    return ref
