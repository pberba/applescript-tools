"""Foundation values: NSString, NSData, NSArray, NSDictionary,
NSJSONSerialization, NSDate and NSDateFormatter. They hold real values,
so `… as text` and `as list` give AppleScript text and lists."""

from __future__ import annotations

import base64
import json
import posixpath
import re

from applescript_tools.emulator.core import values as V
from applescript_tools.emulator.models.objc.runtime import ENCODINGS, UNHANDLED, new


class Foundation:
    """Mixed into ObjCBridge: `self.emu`, and its helpers (`text`, `path`,
    `string`, `data`, `download`, `read_file`, `write_file`)."""

    # ---- NSString ----------------------------------------------------------------

    def c_NSString_stringWithString_(self, s):
        return self.string(self.text(s))

    c_NSMutableString_stringWithString_ = c_NSString_stringWithString_

    def c_NSString_stringWithContentsOfFile_encoding_error_(self, path, enc=4, err=None):
        data = self.read_file(self.path(path))
        return data if isinstance(data, V.Unknown) else self.string(data.decode(ENCODINGS.get(enc, "utf-8"), "replace"))

    def c_NSString_stringWithContentsOfURL_encoding_error_(self, url, enc=4, err=None):
        body = self.download(self.text(url), "NSString stringWithContentsOfURL")
        return body if isinstance(body, V.Unknown) else self.string(body.decode(ENCODINGS.get(enc, "utf-8"), "replace"))

    def init_NSString_initWithString_(self, obj, s):
        obj.value = self.text(s)
        return obj

    def init_NSString_initWithData_encoding_(self, obj, data, enc=4):
        data = self.unwrap(data)
        if not isinstance(data, bytes):
            return UNHANDLED
        obj.value = data.decode(ENCODINGS.get(enc, "utf-8"), "replace")
        return obj

    def i_NSString_length(self, s):
        return len(s.value)

    def i_NSString_lowercaseString(self, s):
        return self.string(s.value.lower())

    def i_NSString_uppercaseString(self, s):
        return self.string(s.value.upper())

    def i_NSString_stringByAppendingString_(self, s, other):
        return self.string(s.value + self.text(other))

    def i_NSString_stringByReplacingOccurrencesOfString_withString_(self, s, a, b):
        return self.string(s.value.replace(self.text(a), self.text(b)))

    def i_NSString_componentsSeparatedByString_(self, s, sep):
        return new("NSArray", [self.string(x) for x in s.value.split(self.text(sep))])

    def i_NSString_stringByTrimmingCharactersInSet_(self, s, charset):
        return self.string(s.value.strip())

    def i_NSString_dataUsingEncoding_(self, s, enc=4):
        return self.data(s.value.encode(ENCODINGS.get(enc, "utf-8"), "replace"))

    def i_NSString_containsString_(self, s, other):
        return self.text(other) in s.value

    def i_NSString_hasPrefix_(self, s, other):
        return s.value.startswith(self.text(other))

    def i_NSString_hasSuffix_(self, s, other):
        return s.value.endswith(self.text(other))

    def i_NSString_substringFromIndex_(self, s, i):
        return self.string(s.value[i:])

    def i_NSString_substringToIndex_(self, s, i):
        return self.string(s.value[:i])

    def i_NSString_stringByAppendingPathComponent_(self, s, other):
        return self.string(posixpath.join(s.value, self.text(other)))

    def i_NSString_lastPathComponent(self, s):
        return self.string(posixpath.basename(s.value.rstrip("/")))

    def i_NSString_stringByDeletingLastPathComponent(self, s):
        return self.string(posixpath.dirname(s.value.rstrip("/")))

    def i_NSString_pathExtension(self, s):
        return self.string(posixpath.splitext(s.value)[1].lstrip("."))

    def i_NSString_stringByExpandingTildeInPath(self, s):
        return self.string(self.emu.mac.home + s.value[1:] if s.value.startswith("~") else s.value)

    def i_NSString_UTF8String(self, s):
        return s.value

    def i_NSString_integerValue(self, s):
        try:
            return int(float(s.value.strip() or 0))
        except ValueError:
            return 0

    i_NSString_intValue = i_NSString_integerValue

    def i_NSString_writeToFile_atomically_encoding_error_(self, s, path, atomically=True, enc=4, err=None):
        return self.write_file(self.path(path), s.value.encode(ENCODINGS.get(enc, "utf-8"), "replace"), "NSString writeToFile")

    def i_NSString_writeToFile_atomically_(self, s, path, atomically=True):
        return self.write_file(self.path(path), s.value, "NSString writeToFile")

    # ---- collections ---------------------------------------------------------------------

    def c_NSArray_arrayWithArray_(self, items):
        return new("NSArray", list(items) if isinstance(items, list) else [items])

    c_NSMutableArray_arrayWithArray_ = c_NSArray_arrayWithArray_

    def c_NSMutableArray_array(self):
        return new("NSMutableArray", [])

    def i_NSArray_componentsJoinedByString_(self, a, sep):
        return self.string(self.text(sep).join(self.text(x) for x in a.value))

    i_NSMutableArray_componentsJoinedByString_ = i_NSArray_componentsJoinedByString_

    def i_NSArray_count(self, a):
        return len(a.value)

    i_NSMutableArray_count = i_NSArray_count

    def i_NSArray_objectAtIndex_(self, a, i):
        return a.value[i]

    i_NSMutableArray_objectAtIndex_ = i_NSArray_objectAtIndex_

    def i_NSMutableArray_addObject_(self, a, x):
        a.value.append(x)
        return V.MISSING

    def i_NSArray_sortedArrayUsingSelector_(self, a, sel):
        try:
            return new("NSArray", sorted(a.value, key=lambda x: (isinstance(x, str), x)))
        except TypeError:
            return UNHANDLED

    def c_NSMutableDictionary_dictionary(self):
        return new("NSMutableDictionary", V.Record({}))

    def init_NSDictionary_initWithDictionary_(self, obj, d):
        if not isinstance(d, V.Record):
            return UNHANDLED
        obj.value = V.Record(dict(d.fields))
        return obj

    def c_NSDictionary_dictionaryWithDictionary_(self, d):
        return new("NSDictionary", V.Record(dict(d.fields))) if isinstance(d, V.Record) else UNHANDLED

    c_NSMutableDictionary_dictionaryWithDictionary_ = c_NSDictionary_dictionaryWithDictionary_

    def i_NSDictionary_allKeys(self, d):
        return new("NSArray", [str(k) for k in d.value.fields])

    def i_NSDictionary_allValues(self, d):
        return new("NSArray", list(d.value.fields.values()))

    def i_NSDictionary_count(self, d):
        return len(d.value.fields)

    def i_NSMutableDictionary_setObject_forKey_(self, d, value, key):
        d.value.fields[V.TextKey(self.text(key))] = value
        return V.MISSING

    def i_NSMutableDictionary_objectForKey_(self, d, key):
        return d.value.fields.get(self.text(key), V.MISSING)

    i_NSDictionary_objectForKey_ = i_NSMutableDictionary_objectForKey_
    i_NSMutableDictionary_valueForKey_ = i_NSMutableDictionary_objectForKey_
    i_NSDictionary_valueForKey_ = i_NSMutableDictionary_objectForKey_

    # ---- NSData ----------------------------------------------------------------------

    def c_NSData_dataWithContentsOfURL_(self, u):
        url = self.text(u)
        if url.startswith("file://"):
            data = self.read_file(self.path(url))
        else:
            data = self.download(url, "NSData dataWithContentsOfURL")
        return data if isinstance(data, V.Unknown) else self.data(data, f"«NSData from {url}»")

    def c_NSData_dataWithContentsOfFile_(self, p):
        data = self.read_file(self.path(p))
        return data if isinstance(data, V.Unknown) else self.data(data)

    def init_NSData_initWithBase64EncodedString_options_(self, obj, s, options=0):
        t = self.text(s)
        if "«" in t:  # text the emulator doesn't know (an unanswered download): so is the data
            return UNHANDLED
        if isinstance(options, int) and options & 1:  # NSDataBase64DecodingIgnoreUnknownCharacters
            t = re.sub(r"[^A-Za-z0-9+/=]", "", t)
        t = "".join(t.split())
        try:
            obj.value = base64.b64decode(t + "=" * (-len(t) % 4))
        except ValueError:  # not base64 (binascii.Error), or text that isn't ASCII
            return V.MISSING
        return obj

    def i_NSData_base64EncodedStringWithOptions_(self, d, options=0):
        return self.string(base64.b64encode(d.value).decode())

    def i_NSData_length(self, d):
        return len(d.value)

    def i_NSData_writeToFile_atomically_(self, d, path, atomically=True):
        return self.write_file(self.path(path), d.value, "NSData writeToFile")

    def i_NSData_writeToURL_atomically_(self, d, url, atomically=True):
        return self.write_file(self.path(url), d.value, "NSData writeToURL")

    # ---- NSJSONSerialization ------------------------------------------------------------------

    def _to_json(self, v, depth=0):
        """A JSON value for an AppleScript or ObjC one. Unknown parts are
        written as «…» placeholders so the structure still shows."""
        from applescript_tools.emulator.core.render import is_term_code, term_name

        v = self.unwrap(v)
        if depth > 20:
            return "«…»"
        if isinstance(v, V.ItemRef):
            v = v.get()
        if v is V.MISSING or v is None:
            return None
        if isinstance(v, (bool, int, float, str)):
            return v
        if isinstance(v, V.Record):
            return {(term_name(k) if is_term_code(k) and not isinstance(k, V.TextKey) else k): self._to_json(x, depth + 1)
                    for k, x in v.fields.items()}
        if isinstance(v, list):
            return [self._to_json(x, depth + 1) for x in v]
        if isinstance(v, V.Constant):
            return term_name(v.code)
        if isinstance(v, bytes):
            return "«NSData»"
        if isinstance(v, V.ObjCRef):
            return f"«{v.label}»"
        if V.is_unknown(v):
            return f"«{v.render()}»"
        t = self.emu.as_text(v)
        return t if isinstance(t, str) else f"«{t.render()}»"

    def c_NSJSONSerialization_dataWithJSONObject_options_error_(self, obj, options=0, err=None):
        options = options if isinstance(options, int) else 0
        text = json.dumps(self._to_json(obj), ensure_ascii=False, indent=2 if options & 1 else None,
                          sort_keys=bool(options & 2), separators=None if options & 1 else (",", ":"))
        if not options & 8:
            text = text.replace("/", "\\/")  # Foundation escapes slashes by default
        return self.data(text.encode("utf-8"), "«NSData JSON»")

    def from_json(self, x):
        if isinstance(x, dict):
            return new("NSDictionary", V.Record({V.TextKey(k): self.from_json(v) for k, v in x.items()}))
        if isinstance(x, list):
            return new("NSArray", [self.from_json(v) for v in x])
        return V.MISSING if x is None else x

    def c_NSJSONSerialization_JSONObjectWithData_options_error_(self, data, options=0, err=None):
        if not isinstance(data, (bytes, str)):
            return UNHANDLED
        try:
            return self.from_json(json.loads(data))
        except ValueError:
            return V.MISSING  # not JSON: Foundation returns missing value and an error

    # ---- NSDate / NSDateFormatter ---------------------------------------------------------------

    def c_NSDate_date(self):
        return new("NSDate", V.ASDate(self.emu.mac.clock), "«NSDate»")

    c_NSDate_now = c_NSDate_date

    def i_NSDateFormatter_setDateFormat_(self, f, fmt):
        f.state["format"] = self.text(fmt)
        return V.MISSING

    def i_NSDateFormatter_stringFromDate_(self, f, d):
        if not isinstance(d, V.ASDate):
            return UNHANDLED
        return self.string(format_date_pattern(d.value, f.state.get("format", "yyyy-MM-dd HH:mm:ss")))


_DATE_FIELDS = {
    "yyyy": "%Y", "y": "%Y", "yy": "%y", "MMMM": "%B", "MMM": "%b", "MM": "%m", "dd": "%d", "HH": "%H",
    "hh": "%I", "mm": "%M", "ss": "%S", "a": "%p", "EEEE": "%A", "EEE": "%a", "E": "%a", "Z": "+0000",
    "ZZZZZ": "Z", "zzz": "UTC", "z": "UTC",
}


def format_date_pattern(dt, pattern: str) -> str:
    """An NSDateFormatter pattern (`yyyy-MM-dd HH:mm:ss`) applied to a date."""
    out = []
    for m in re.finditer(r"'([^']*)'|([A-Za-z])\2*|.", pattern, re.S):
        token = m.group(0)
        if m.group(1) is not None:
            out.append(m.group(1) or "'")
        elif m.group(2) is None:
            out.append(token)
        elif token in _DATE_FIELDS:
            out.append(dt.strftime(_DATE_FIELDS[token]) if "%" in _DATE_FIELDS[token] else _DATE_FIELDS[token])
        elif token == "M":
            out.append(str(dt.month))
        elif token == "d":
            out.append(str(dt.day))
        elif token == "H":
            out.append(str(dt.hour))
        elif token == "h":
            out.append(str(dt.hour % 12 or 12))
        elif token[0] == "S":
            out.append(f"{dt.microsecond:06d}"[:len(token)].ljust(len(token), "0"))
        else:
            out.append(token)
    return "".join(out)
