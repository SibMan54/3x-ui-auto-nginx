"""VLESS REALITY TCP Vision link parser and Xray outbound builder."""
from __future__ import annotations

import re
import uuid
from urllib.parse import parse_qs, urlsplit

FLOW = "xtls-rprx-vision"
TRANSPORT = "vless-reality-tcp-vision"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")


class OutboundError(ValueError):
    """Fixed, non-secret validation error code."""


def _fail(code):
    raise OutboundError(code)


def parse_vless_link(link):
    """Parse exactly one VLESS REALITY/TCP/Vision URI.

    The original URI is never included in exceptions or return values.
    """
    if not isinstance(link, str) or not link or len(link) > 8192:
        _fail("malformed_link")
    try:
        parsed = urlsplit(link.strip())
        if parsed.scheme.lower() != "vless":
            _fail("wrong_scheme")
        try:
            identity = str(uuid.UUID(parsed.username or ""))
        except (ValueError, AttributeError):
            _fail("invalid_uuid")
        host = parsed.hostname
        if not host:
            _fail("missing_host")
        try:
            port = parsed.port
        except ValueError:
            _fail("invalid_port")
        if port is None or not 1 <= port <= 65535:
            _fail("invalid_port")
        if parsed.password is not None:
            _fail("userinfo_invalid")
        query = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=False)
        required = {
            "encryption": "none",
            "security": "reality",
            "type": "tcp",
            "flow": FLOW,
        }
        for key, expected in required.items():
            if query.get(key) != [expected]:
                _fail("invalid_" + key)
        values = {}
        for key in ("sni", "pbk", "sid", "fp"):
            items = query.get(key, [])
            if len(items) != 1 or not items[0].strip():
                _fail("invalid_" + key)
            values[key] = items[0].strip()
        if len(values["sid"]) > 64 or len(values["pbk"]) > 256 or len(values["sni"]) > 253:
            _fail("reality_value_invalid")
        spider = query.get("spx", [])
        if len(spider) > 1:
            _fail("invalid_spx")
        reality = {
            "serverName": values["sni"],
            "fingerprint": values["fp"],
            "publicKey": values["pbk"],
            "shortId": values["sid"],
        }
        if spider:
            reality["spiderX"] = spider[0]
        return {
            "address": host,
            "port": port,
            "id": identity,
            "flow": FLOW,
            "encryption": "none",
            "realitySettings": reality,
        }
    except OutboundError:
        raise
    except Exception:
        _fail("malformed_link")


def build_outbound(link, exit_id):
    """Build the panel-compatible outbound object for a validated stable ID."""
    if not isinstance(exit_id, str) or not _ID_RE.fullmatch(exit_id):
        _fail("exit_id_invalid")
    parsed = parse_vless_link(link)
    return {
        "tag": "mx-exit-" + exit_id,
        "protocol": "vless",
        "settings": {
            "address": parsed["address"],
            "port": parsed["port"],
            "id": parsed["id"],
            "flow": parsed["flow"],
            "encryption": parsed["encryption"],
        },
        "streamSettings": {
            "network": "tcp",
            "security": "reality",
            "realitySettings": parsed["realitySettings"],
        },
    }


def manifest_metadata(link, exit_id, label):
    """Return non-secret metadata only; never persist the imported URI or keys."""
    parsed = parse_vless_link(link)
    if not isinstance(exit_id, str) or not _ID_RE.fullmatch(exit_id):
        _fail("exit_id_invalid")
    if not isinstance(label, str) or not label.strip() or len(label) > 64:
        _fail("exit_label_invalid")
    return {
        "id": exit_id,
        "tag": "mx-exit-" + exit_id,
        "label": label.strip(),
        "host": parsed["address"],
        "port": parsed["port"],
        "transport": TRANSPORT,
        "enabled": True,
    }
