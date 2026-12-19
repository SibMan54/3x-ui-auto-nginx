"""Versioned, secret-free manifest schema for Multi-Exit Manager."""
from __future__ import annotations

import re
from copy import deepcopy

MANIFEST_PATH = "/etc/x-ui-auto-nginx/multi-exit.json"
SCHEMA_VERSION = 1
STRATEGIES = ("random", "roundRobin", "leastPing", "leastLoad")
DEFAULT_PROBE_URL = "https://www.gstatic.com/generate_204"
DEFAULT_PROBE_INTERVAL = "1m"
DEFAULT_PROBE_TIMEOUT = "5s"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_TAG_RE = re.compile(r"^mx-exit-[a-z0-9][a-z0-9-]{0,31}$")

class ManifestError(ValueError):
    """Raised when a manifest is invalid or unsafe to consume."""

def empty_manifest():
    return {
        "schema_version": SCHEMA_VERSION,
        "enabled": False,
        "strategy": "roundRobin",
        "observatory": {
            "probe_url": DEFAULT_PROBE_URL,
            "probe_interval": DEFAULT_PROBE_INTERVAL,
            "probe_timeout": DEFAULT_PROBE_TIMEOUT,
        },
        "exits": [],
    }

def _require(condition, code):
    if not condition:
        raise ManifestError(code)

def validate_manifest(value):
    """Validate and return a detached normalized manifest.

    Unknown keys are rejected so imported links or credentials cannot be
    accidentally persisted in metadata.
    """
    _require(isinstance(value, dict), "manifest_not_object")
    _require(set(value) == {"schema_version", "enabled", "strategy", "observatory", "exits"}, "manifest_fields_invalid")
    _require(type(value["schema_version"]) is int and value["schema_version"] == SCHEMA_VERSION, "manifest_version_unsupported")
    _require(type(value["enabled"]) is bool, "manifest_enabled_invalid")
    _require(value["strategy"] in STRATEGIES, "manifest_strategy_invalid")
    observatory = value["observatory"]
    _require(isinstance(observatory, dict), "observatory_not_object")
    _require(set(observatory) == {"probe_url", "probe_interval", "probe_timeout"}, "observatory_fields_invalid")
    for field in ("probe_url", "probe_interval", "probe_timeout"):
        _require(isinstance(observatory[field], str) and observatory[field].strip(), "observatory_value_invalid")
    _require(observatory["probe_url"].startswith(("https://", "http://")), "observatory_url_invalid")
    exits = value["exits"]
    _require(isinstance(exits, list), "exits_not_list")
    ids, tags, normalized = set(), set(), []
    for item in exits:
        _require(isinstance(item, dict), "exit_not_object")
        _require(set(item) == {"id", "tag", "label", "host", "port", "transport", "enabled"}, "exit_fields_invalid")
        identity, tag = item["id"], item["tag"]
        _require(isinstance(identity, str) and _ID_RE.fullmatch(identity), "exit_id_invalid")
        _require(isinstance(tag, str) and _TAG_RE.fullmatch(tag), "exit_tag_invalid")
        _require(tag == "mx-exit-" + identity, "exit_tag_mismatch")
        _require(identity not in ids and tag not in tags, "exit_duplicate")
        ids.add(identity); tags.add(tag)
        for field in ("label", "host", "transport"):
            _require(isinstance(item[field], str) and item[field].strip(), "exit_value_invalid")
        _require(type(item["port"]) is int and 1 <= item["port"] <= 65535, "exit_port_invalid")
        _require(item["transport"] == "vless-reality-tcp-vision", "exit_transport_unsupported")
        _require(type(item["enabled"]) is bool, "exit_enabled_invalid")
        normalized.append(deepcopy(item))
    result = deepcopy(value)
    result["exits"] = normalized
    return result
