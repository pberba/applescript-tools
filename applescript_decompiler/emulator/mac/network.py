"""The fake Mac's network. Nothing is fetched: a download's body comes from
the answers file's [[urls]], from the fake Mac for public-IP and
geolocation lookups, or from the -i prompt; otherwise it stays unknown and
the URL is a question. curl, wget and the ObjC URL classes all come here."""

from __future__ import annotations

import json
from typing import Optional, Tuple
from urllib.parse import urlparse

# public-IP and geolocation services: host -> response format
IP_SERVICES = {
    "api.ipify.org": "ip", "api64.ipify.org": "ip", "ifconfig.me": "ip", "ifconfig.co": "ip",
    "icanhazip.com": "ip", "ipv4.icanhazip.com": "ip", "checkip.amazonaws.com": "ip", "ipecho.net": "ip",
    "ident.me": "ip", "v4.ident.me": "ip", "wtfismyip.com": "ip", "myexternalip.com": "ip", "ipinfo.io": "ipinfo",
    "ip-api.com": "ip-api", "ipapi.co": "ipapi", "freeipapi.com": "ipapi",
}


def download(emu, url: str, seq: int, via: str) -> Tuple[Optional[bytes], str]:
    """(body, answered_by) for a request to `url` whose `network` event is
    `seq`; body is None when nothing answers (the URL is then a question)."""
    answers = emu.answers
    body = answers.url(url)
    if body is not None:
        emu.update_event(seq, answered_by="answers", size=len(body))
        return body, "answers"
    profile_reply = ip_service_reply(url, answers.profile) if emu.profile_defaults else None
    if profile_reply is not None and not answers.wants("url"):
        body = profile_reply.encode()
        emu.update_event(seq, answered_by="profile", size=len(body))
        return body, "profile"
    found, typed = answers.ask("url", url, default=profile_reply or "",
                               context=[f"downloaded by {via}"]
                               + (["default: the fake profile's answer"] if profile_reply else []))
    if found:
        body = typed.encode("utf-8")
        emu.update_event(seq, answered_by="interactive", size=len(body))
        return body, "interactive"
    answers.note_unanswered("url", url)
    emu.update_event(seq, answered_by="unanswered")
    return None, "unanswered"


def ip_service_reply(url: str, profile: dict):
    """The body a public-IP / geolocation service would return, or None."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    kind = IP_SERVICES.get(host)
    if kind is None:
        return None
    ip = profile["public_ip"]
    geo = {"ip": ip, "city": profile["city"], "region": profile["region"], "country": profile["country"],
           "timezone": profile["timezone"]}
    if kind == "ip" or (kind == "ipinfo" and parsed.path.rstrip("/") == "/ip"):
        return ip + "\n"
    if kind == "ipinfo":
        if parsed.path.rstrip("/") == "/country":
            return profile["country"] + "\n"
        return json.dumps(dict(geo, org="AS0 Example ISP"), indent=2)
    if kind == "ip-api":
        return json.dumps({"status": "success", "query": ip, "countryCode": profile["country"],
                           "regionName": profile["region"], "city": profile["city"], "timezone": profile["timezone"]})
    return json.dumps({"ip": ip, "country_code": profile["country"], "region": profile["region"],
                       "city": profile["city"], "timezone": profile["timezone"]})
