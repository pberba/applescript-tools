"""NSURL, NSURLRequest and NSURLConnection. Requests go through the fake Mac's
network (mac/network.py): nothing is fetched."""

from __future__ import annotations

import posixpath

from applescript_decompiler.emulator.core import values as V
from applescript_decompiler.emulator.models.objc.runtime import new


class Network:
    """Mixed into ObjCBridge: `self.emu`, and its helpers (`text`, `path`,
    `string`, `data`, `download`, `read_file`, `write_file`)."""

    # ---- NSURL ---------------------------------------------------------------------

    def c_NSURL_URLWithString_(self, s):
        return new("NSURL", self.text(s), f"NSURL {self.text(s)!r}")

    def init_NSURL_initWithString_(self, obj, s):
        obj.value, obj.label = self.text(s), f"NSURL {self.text(s)!r}"
        return obj

    def c_NSURL_fileURLWithPath_(self, p):
        return new("NSURL", "file://" + self.path(p), f"NSURL file://{self.path(p)}")

    def i_NSURL_absoluteString(self, u):
        return self.string(u.value)

    def i_NSURL_path(self, u):
        from urllib.parse import urlparse

        return self.string(urlparse(u.value).path)

    def i_NSURL_host(self, u):
        from urllib.parse import urlparse

        return self.string(urlparse(u.value).hostname or "")

    def i_NSURL_lastPathComponent(self, u):
        from urllib.parse import urlparse

        return self.string(posixpath.basename(urlparse(u.value).path))

    def c_NSURLRequest_requestWithURL_(self, u):
        return new("NSURLRequest", self.unwrap(u), f"NSURLRequest {self.unwrap(u)}")

    c_NSMutableURLRequest_requestWithURL_ = c_NSURLRequest_requestWithURL_

    def init_NSURLRequest_initWithURL_(self, obj, u):
        obj.value, obj.label = self.unwrap(u), f"NSURLRequest {self.unwrap(u)}"
        return obj

    def i_NSURLRequest_setHTTPMethod_(self, r, method):
        r.state["method"] = self.text(method)
        return V.MISSING

    def i_NSURLRequest_setHTTPBody_(self, r, body):
        r.state["body"] = body
        return V.MISSING

    def i_NSURLRequest_setValue_forHTTPHeaderField_(self, r, value, name):
        r.state.setdefault("headers", {})[self.text(name)] = self.text(value)
        return V.MISSING

    i_NSURLRequest_addValue_forHTTPHeaderField_ = i_NSURLRequest_setValue_forHTTPHeaderField_

    def c_NSURLConnection_sendSynchronousRequest_returningResponse_error_(self, req, resp=None, err=None):
        raw = self.raw_args[0] if self.raw_args else None
        state = raw.state if isinstance(raw, V.ObjCRef) else {}
        url = self.text(req)
        fields = {}
        if state.get("method"):
            fields["method"] = state["method"]
        if state.get("headers"):
            fields["headers"] = [f"{k}: {v}" for k, v in state["headers"].items()]
        if "body" in state:
            body = state["body"]
            fields["data"] = body.decode("utf-8", "replace") if isinstance(body, bytes) else self.text(body)
        reply = self.download(url, "NSURLConnection", **fields)
        return reply if isinstance(reply, V.Unknown) else self.data(reply, f"«NSData from {url}»")
