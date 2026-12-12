"""Pure Xray balancer, Observatory and fail-closed fallback builders."""
from __future__ import annotations

from config import ManifestError, STRATEGIES, validate_manifest

BALANCER_TAG = "mx-balancer"
FALLBACK_TAG = "mx-blackhole"
EXIT_SELECTOR = "mx-exit-"


class BalancerError(ValueError):
    """Fixed, non-secret balancer generation error."""


def build_components(manifest):
    """Build only manager-owned Xray components; does not mutate live config.

    Callers must merge these components transactionally after conflict checks.
    The balancer is intentionally not attached to routing rules here: traffic
    selection is a separate integration decision.
    """
    try:
        value = validate_manifest(manifest)
    except ManifestError as error:
        raise BalancerError(str(error)) from None

    exits = [item for item in value["exits"] if item["enabled"]]
    if not exits:
        raise BalancerError("no_enabled_exits")

    tags = {item["tag"] for item in exits}
    if len(tags) != len(exits) or any(not tag.startswith(EXIT_SELECTOR) for tag in tags):
        raise BalancerError("exit_selector_invalid")

    observatory_settings = value["observatory"]
    observatory = {
        "subjectSelector": [EXIT_SELECTOR],
        "probeURL": observatory_settings["probe_url"],
        "probeInterval": observatory_settings["probe_interval"],
    }
    balancer = {
        "tag": BALANCER_TAG,
        "selector": [EXIT_SELECTOR],
        "fallbackTag": FALLBACK_TAG,
        "strategy": {"type": value["strategy"]},
    }
    fallback = {
        "tag": FALLBACK_TAG,
        "protocol": "blackhole",
        "settings": {"response": {"type": "none"}},
    }
    return {
        "outbounds": [fallback],
        "balancers": [balancer],
        "observatory": observatory,
        "selected_exit_tags": sorted(tags),
    }


def validate_components(components, manifest):
    """Check that generated components remain fail-closed and selector-scoped."""
    try:
        value = validate_manifest(manifest)
    except ManifestError as error:
        raise BalancerError(str(error)) from None

    if not isinstance(components, dict):
        raise BalancerError("components_invalid")
    outbounds = components.get("outbounds")
    balancers = components.get("balancers")
    observatory = components.get("observatory")
    if not isinstance(outbounds, list) or not isinstance(balancers, list) or len(balancers) != 1:
        raise BalancerError("components_shape_invalid")
    if not isinstance(observatory, dict):
        raise BalancerError("observatory_invalid")
    fallback = [item for item in outbounds if isinstance(item, dict) and item.get("tag") == FALLBACK_TAG]
    if len(fallback) != 1 or fallback[0].get("protocol") != "blackhole":
        raise BalancerError("fallback_not_fail_closed")
    balancer = balancers[0]
    if balancer.get("tag") != BALANCER_TAG or balancer.get("fallbackTag") != FALLBACK_TAG:
        raise BalancerError("balancer_fallback_invalid")
    if balancer.get("selector") != [EXIT_SELECTOR]:
        raise BalancerError("balancer_selector_invalid")
    if observatory.get("subjectSelector") != [EXIT_SELECTOR]:
        raise BalancerError("observatory_selector_invalid")
    expected = sorted(item["tag"] for item in value["exits"] if item["enabled"])
    if sorted(components.get("selected_exit_tags", [])) != expected:
        raise BalancerError("selected_exits_mismatch")
    if not expected:
        raise BalancerError("no_enabled_exits")
    return True
