"""Xray Observatory configuration builder and validator."""
from __future__ import annotations

from urllib.parse import urlsplit

DEFAULT_SUBJECT_SELECTOR = "mx-exit-"
DEFAULT_PROBE_URL = "https://www.gstatic.com/generate_204"
DEFAULT_PROBE_INTERVAL = "1m"


def build_observatory(settings, selector=DEFAULT_SUBJECT_SELECTOR):
    if not isinstance(settings, dict):
        raise ValueError("observatory_settings_invalid")
    url = settings.get("probe_url")
    interval = settings.get("probe_interval")
    if not isinstance(url, str) or not isinstance(interval, str):
        raise ValueError("observatory_settings_invalid")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("observatory_probe_url_invalid")
    if not isinstance(selector, str) or not selector.startswith("mx-"):
        raise ValueError("observatory_selector_invalid")
    return {
        "subjectSelector": [selector],
        "probeUrl": url,
        "probeInterval": interval,
        "enableConcurrency": True,
    }


def validate_observatory(value, settings, selector=DEFAULT_SUBJECT_SELECTOR):
    if not isinstance(value, dict):
        raise ValueError("observatory_config_invalid")
    if value.get("subjectSelector") != [selector]:
        raise ValueError("observatory_selector_invalid")
    expected = build_observatory(settings, selector)
    if value != expected:
        raise ValueError("observatory_config_mismatch")
    return True
