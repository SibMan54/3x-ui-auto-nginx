"""Read-only Xray inspection and ownership conflict detection."""
from __future__ import annotations

import copy
import json
from config import ManifestError, validate_manifest

STANDARD_CASCADE_TAGS = {"cascade-exit"}
STANDARD_CASCADE_COMMENTS = {"CASCADE - RU", "CASCADE - RU2", "CASCADE - EXIT"}
MANAGER_PREFIX = "mx-"
MANAGER_BALANCER_TAG = "mx-balancer"
MANAGER_FALLBACK_TAG = "mx-blackhole"

class InspectionError(ValueError):
    """Raised when Xray config cannot be safely inspected."""

def _object(value, code):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            raise InspectionError(code) from None
    if not isinstance(value, dict):
        raise InspectionError(code)
    return value

def normalize_template(value):
    """Return a detached template with JSON-string settings normalized."""
    template = _object(value, "xray_template_invalid")
    result = copy.deepcopy(template)
    if not isinstance(result.get("outbounds"), list):
        raise InspectionError("outbounds_invalid")
    routing = _object(result.get("routing"), "routing_invalid")
    if not isinstance(routing.get("rules"), list):
        raise InspectionError("routing_rules_invalid")
    if not isinstance(routing.get("balancers", []), list):
        raise InspectionError("balancers_invalid")
    result["routing"] = routing
    for outbound in result["outbounds"]:
        if not isinstance(outbound, dict):
            raise InspectionError("outbound_invalid")
        for field in ("settings", "streamSettings"):
            if field in outbound and isinstance(outbound[field], str):
                outbound[field] = _object(outbound[field], "outbound_settings_invalid")
    return result

def _selectors(value):
    if isinstance(value, str):
        return [part for part in value.split(",") if part]
    if isinstance(value, list) and all(isinstance(part, str) for part in value):
        return value
    return []

def inspect_template(value, manifest=None):
    """Inspect Xray config without mutating it or calling write endpoints."""
    template = normalize_template(value)
    if manifest is not None:
        try:
            manifest = validate_manifest(manifest)
        except ManifestError as error:
            raise InspectionError(str(error)) from None
    outbounds = template["outbounds"]
    rules = template["routing"]["rules"]
    balancers = template["routing"].get("balancers", [])
    outbound_tags = []
    for outbound in outbounds:
        tag = outbound.get("tag")
        if not isinstance(tag, str) or not tag:
            raise InspectionError("outbound_tag_invalid")
        outbound_tags.append(tag)
    standard_tags = sorted(set(outbound_tags) & STANDARD_CASCADE_TAGS)
    standard_rules = [i + 1 for i, rule in enumerate(rules) if isinstance(rule, dict) and rule.get("comment") in STANDARD_CASCADE_COMMENTS]
    reserved_collisions = sorted(tag for tag in outbound_tags if tag.startswith(MANAGER_PREFIX))
    balancer_collisions = []
    for index, balancer in enumerate(balancers):
        if not isinstance(balancer, dict):
            raise InspectionError("balancer_invalid")
        tag = balancer.get("tag")
        if isinstance(tag, str) and tag.startswith(MANAGER_PREFIX):
            balancer_collisions.append(index + 1)
        selectors = _selectors(balancer.get("selector", []))
        if any(selector.startswith(MANAGER_PREFIX) or MANAGER_PREFIX.startswith(selector) for selector in selectors):
            balancer_collisions.append(index + 1)
    manager_rules = [i + 1 for i, rule in enumerate(rules) if isinstance(rule, dict) and (rule.get("outboundTag") in (MANAGER_FALLBACK_TAG, MANAGER_BALANCER_TAG) or rule.get("balancerTag") == MANAGER_BALANCER_TAG)]
    conflicts = []
    if standard_tags or standard_rules:
        conflicts.append("standard_cascade_present")
    if reserved_collisions or balancer_collisions or manager_rules:
        conflicts.append("multi_exit_artifacts_present")
    return {
        "state": "conflict" if conflicts else "clean",
        "conflicts": conflicts,
        "standard_cascade": {"outbound_tags": standard_tags, "routing_rule_lines": standard_rules},
        "reserved_outbound_tags": reserved_collisions,
        "reserved_balancer_lines": sorted(set(balancer_collisions)),
        "manager_routing_rule_lines": manager_rules,
        "outbound_count": len(outbounds),
        "balancer_count": len(balancers),
        "manifest_exit_count": len(manifest["exits"]) if manifest else None,
    }

def read_template(panel):
    """Read panel Xray settings; this function intentionally has no write path."""
    response = panel.request("panel/api/xray/", method="POST")
    payload = response.get("obj")
    if isinstance(payload, str):
        payload = _object(payload, "xray_response_invalid")
    if not isinstance(payload, dict):
        raise InspectionError("xray_response_invalid")
    template = payload.get("xraySetting")
    if isinstance(template, str):
        template = _object(template, "xray_template_invalid")
    return normalize_template(template), payload.get("outboundTestUrl")
