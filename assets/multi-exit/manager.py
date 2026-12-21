"""Read-only inspection and transactional operations for Multi-Exit.

The transaction coordinator is dependency-injected. Its panel adapter must expose
request(path, data=None, method='GET', form=False, timeout=None).
"""
from __future__ import annotations

import copy
import json
from config import MANIFEST_PATH, ManifestError, empty_manifest, validate_manifest

STANDARD_CASCADE_TAGS = {"cascade-exit"}
STANDARD_CASCADE_COMMENTS = {"CASCADE - RU", "CASCADE - RU2", "CASCADE - EXIT"}
MANAGER_PREFIX = "mx-"
MANAGER_BALANCER_TAG = "mx-balancer"
MANAGER_FALLBACK_TAG = "mx-blackhole"
MANAGER_RULE_COMMENTS = ("MULTI-EXIT - RU", "MULTI-EXIT - RU2", "MULTI-EXIT - EXIT")


class InspectionError(ValueError):
    """Raised when Xray config cannot be safely inspected."""


class TransactionError(RuntimeError):
    """Raised when a config transaction cannot be verified."""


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
    standard_rules = [i + 1 for i, rule in enumerate(rules)
                      if isinstance(rule, dict) and rule.get("comment") in STANDARD_CASCADE_COMMENTS]
    reserved_collisions = sorted(tag for tag in outbound_tags if tag.startswith(MANAGER_PREFIX))
    balancer_collisions = []
    for index, balancer in enumerate(balancers):
        if not isinstance(balancer, dict):
            raise InspectionError("balancer_invalid")
        tag = balancer.get("tag")
        if isinstance(tag, str) and tag.startswith(MANAGER_PREFIX):
            balancer_collisions.append(index + 1)
        selectors = _selectors(balancer.get("selector", []))
        if any(selector.startswith(MANAGER_PREFIX) or MANAGER_PREFIX.startswith(selector)
               for selector in selectors):
            balancer_collisions.append(index + 1)
    manager_rules = [i + 1 for i, rule in enumerate(rules)
                     if isinstance(rule, dict) and (
                         rule.get("outboundTag") in (MANAGER_FALLBACK_TAG, MANAGER_BALANCER_TAG)
                         or rule.get("balancerTag") == MANAGER_BALANCER_TAG)]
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


def _wire_template(template):
    """Match the existing cascade adapter: nested Xray objects stay JSON objects.

    The panel endpoint accepts xraySetting as a JSON string; outbound settings
    and streamSettings are normalized recursively before serialization.
    """
    wire = copy.deepcopy(template)
    for outbound in wire["outbounds"]:
        for field in ("settings", "streamSettings"):
            if field in outbound and isinstance(outbound[field], str):
                outbound[field] = _object(outbound[field], "outbound_settings_invalid")
    return wire


def _validate_active_state(template, manifest):
    """Require exact ownership of the currently active Multi-Exit resources."""
    from balancer import BALANCER_TAG, FALLBACK_TAG, EXIT_SELECTOR
    expected = {item["tag"] for item in manifest["exits"]}
    outbounds = template["outbounds"]
    actual_exits = [item for item in outbounds
                    if isinstance(item.get("tag"), str) and item["tag"].startswith(EXIT_SELECTOR)]
    if {item.get("tag") for item in actual_exits} != expected or len(actual_exits) != len(expected):
        raise TransactionError("owned_exits_mismatch")
    fallback = [item for item in outbounds if item.get("tag") == FALLBACK_TAG]
    if len(fallback) != 1 or fallback[0].get("protocol") != "blackhole":
        raise TransactionError("owned_fallback_mismatch")
    balancers = template["routing"].get("balancers", [])
    owned = [item for item in balancers if item.get("tag") == BALANCER_TAG]
    if len(owned) != 1 or owned[0].get("selector") != [EXIT_SELECTOR] or owned[0].get("fallbackTag") != FALLBACK_TAG:
        raise TransactionError("owned_balancer_mismatch")
    observatory = template.get("observatory")
    if not isinstance(observatory, dict) or observatory.get("subjectSelector") != [EXIT_SELECTOR]:
        raise TransactionError("owned_observatory_mismatch")
    from routing import validate_rules
    try:
        validate_rules(template["routing"]["rules"])
    except ValueError as error:
        raise TransactionError(str(error)) from None
    if any(item.get("tag") == BALANCER_TAG for item in balancers if item not in owned):
        raise TransactionError("owned_balancer_ambiguous")
    return True


def _read_manifest(store):
    value = store.read()
    if value is None:
        return empty_manifest()
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            raise TransactionError("manifest_invalid") from None
    try:
        return validate_manifest(value)
    except ManifestError as error:
        raise TransactionError("manifest_invalid") from error


def _write_manifest(store, manifest):
    store.write(json.dumps(validate_manifest(manifest), ensure_ascii=False, sort_keys=True))


def _panel_save(panel, template, test_url):
    panel.request(
        "panel/api/xray/update",
        {"xraySetting": json.dumps(_wire_template(template)), "outboundTestUrl": test_url},
        method="POST", form=True,
    )


def _readback_matches(actual, expected):
    return actual == expected


def _rollback(panel, store, old_template, old_manifest, test_url, manifest_existed):
    failures = []
    try:
        _panel_save(panel, old_template, test_url)
    except Exception:
        pass
    try:
        current, _ = read_template(panel)
        if not _readback_matches(current, old_template):
            failures.append("xray_readback")
    except Exception:
        failures.append("xray_readback")
    try:
        if manifest_existed:
            _write_manifest(store, old_manifest)
            if _read_manifest(store) != old_manifest:
                failures.append("manifest_readback")
        else:
            delete = getattr(store, "delete", None)
            if not callable(delete):
                failures.append("manifest_absence_restore_unsupported")
            else:
                delete()
                if store.read() is not None:
                    failures.append("manifest_absence_readback")
    except Exception:
        failures.append("manifest_restore")
    if failures:
        raise TransactionError("rollback_unverified:" + ",".join(failures))
    return True


def add_exit(panel, store, link, exit_id, label, outbound_builder, metadata_builder,
             *, test_url=None, health_check=None):
    """Transactionally add one exit. All remote writes are behind strict gates.

    The caller supplies builders to avoid coupling the manager to a URI parser.
    A failed or uncertain write triggers restoration of the previous config.
    """
    old_template, panel_test_url = read_template(panel)
    manifest_existed = store.read() is not None
    old_manifest = _read_manifest(store)
    if old_manifest["enabled"]:
        _validate_active_state(old_template, old_manifest)
    elif inspect_template(old_template, old_manifest)["state"] != "clean":
        raise TransactionError("xray_config_conflict")
    if any(item["id"] == exit_id for item in old_manifest["exits"]):
        raise TransactionError("exit_already_exists")
    outbound = outbound_builder(link, exit_id)
    metadata = metadata_builder(link, exit_id, label)
    candidate_manifest = copy.deepcopy(old_manifest)
    candidate_manifest["exits"].append(metadata)
    candidate_manifest["enabled"] = True
    try:
        candidate_manifest = validate_manifest(candidate_manifest)
    except ManifestError as error:
        raise TransactionError("exit_metadata_invalid") from error

    from balancer import build_components, validate_components
    components = build_components(candidate_manifest)
    validate_components(components, candidate_manifest)
    if any(item.get("tag") == outbound["tag"] for item in old_template["outbounds"]):
        raise TransactionError("outbound_tag_collision")

    candidate = copy.deepcopy(old_template)
    candidate["outbounds"].append(copy.deepcopy(outbound))
    candidate["outbounds"] = [item for item in candidate["outbounds"]
                               if item.get("tag") != MANAGER_FALLBACK_TAG]
    candidate["outbounds"].extend(copy.deepcopy(components["outbounds"]))
    candidate["routing"]["balancers"] = [
        item for item in candidate["routing"].get("balancers", [])
        if item.get("tag") != MANAGER_BALANCER_TAG
    ] + copy.deepcopy(components["balancers"])
    candidate["observatory"] = copy.deepcopy(components["observatory"])
    from routing import apply_rules
    try:
        candidate["routing"]["rules"] = apply_rules(candidate["routing"]["rules"])
    except ValueError as error:
        raise TransactionError(str(error)) from None
    candidate_test_url = test_url if test_url is not None else panel_test_url

    # Probe the exit before applying it to live config.
    probe = panel.request(
        "panel/api/xray/testOutbound",
        {"outbound": json.dumps(outbound), "mode": "real"},
        method="POST", form=True, timeout=30,
    ).get("obj")
    if not (isinstance(probe, dict) and probe.get("success") is True
            and probe.get("tag") == outbound["tag"] and probe.get("mode") == "real"
            and type(probe.get("delay")) is int and probe["delay"] > 0
            and type(probe.get("httpStatus")) is int and 200 <= probe["httpStatus"] < 300
            and not probe.get("error")):
        raise TransactionError("outbound_test_failed")

    try:
        _panel_save(panel, candidate, candidate_test_url)
        actual, _ = read_template(panel)
        if not _readback_matches(actual, candidate):
            raise TransactionError("xray_readback_mismatch")
        _write_manifest(store, candidate_manifest)
        if _read_manifest(store) != candidate_manifest:
            raise TransactionError("manifest_readback_mismatch")
        if health_check is not None and health_check(panel, candidate_manifest) is not True:
            raise TransactionError("health_check_failed")
    except Exception as error:
        try:
            _rollback(panel, store, old_template, old_manifest, candidate_test_url, manifest_existed)
        except Exception as rollback_error:
            raise TransactionError("transaction_failed_rollback_unverified") from rollback_error
        if isinstance(error, TransactionError):
            raise
        raise TransactionError("transaction_failed_rolled_back") from None
    return {"state": "added", "exit_id": exit_id, "tag": outbound["tag"]}


def remove_exit(panel, store, exit_id, *, health_check=None):
    """Remove only an exit and manager components after exact ownership checks."""
    old_template, test_url = read_template(panel)
    old_manifest = _read_manifest(store)
    if not old_manifest["enabled"]:
        raise TransactionError("multi_exit_not_enabled")
    _validate_active_state(old_template, old_manifest)
    matches = [item for item in old_manifest["exits"] if item["id"] == exit_id]
    if len(matches) != 1:
        raise TransactionError("exit_not_found")
    tag = matches[0]["tag"]
    outbounds = [item for item in old_template["outbounds"] if item.get("tag") == tag]
    if len(outbounds) != 1:
        raise TransactionError("owned_outbound_missing_or_ambiguous")
    candidate_manifest = copy.deepcopy(old_manifest)
    candidate_manifest["exits"] = [item for item in candidate_manifest["exits"] if item["id"] != exit_id]
    candidate = copy.deepcopy(old_template)
    candidate["outbounds"] = [item for item in candidate["outbounds"] if item.get("tag") != tag]
    if candidate_manifest["exits"]:
        from balancer import build_components
        components = build_components(candidate_manifest)
        candidate["outbounds"] = [item for item in candidate["outbounds"] if item.get("tag") != "mx-blackhole"]
        candidate["outbounds"].extend(copy.deepcopy(components["outbounds"]))
        candidate["routing"]["balancers"] = [item for item in candidate["routing"].get("balancers", [])
                                               if item.get("tag") != "mx-balancer"] + components["balancers"]
        candidate["observatory"] = components["observatory"]
    else:
        candidate_manifest["enabled"] = False
        candidate["outbounds"] = [item for item in candidate["outbounds"] if item.get("tag") != "mx-blackhole"]
        candidate["routing"]["balancers"] = [item for item in candidate["routing"].get("balancers", [])
                                               if item.get("tag") != "mx-balancer"]
        candidate.pop("observatory", None)
    from routing import apply_rules, remove_rules
    if candidate_manifest["exits"]:
        try:
            candidate["routing"]["rules"] = apply_rules(candidate["routing"]["rules"])
        except ValueError as error:
            raise TransactionError(str(error)) from None
    else:
        candidate["routing"]["rules"] = remove_rules(candidate["routing"]["rules"])
    try:
        _panel_save(panel, candidate, test_url)
        actual, _ = read_template(panel)
        if not _readback_matches(actual, candidate):
            raise TransactionError("xray_readback_mismatch")
        _write_manifest(store, candidate_manifest)
        if _read_manifest(store) != candidate_manifest:
            raise TransactionError("manifest_readback_mismatch")
        if health_check is not None and health_check(panel, candidate_manifest) is not True:
            raise TransactionError("health_check_failed")
    except Exception:
        try:
            _rollback(panel, store, old_template, old_manifest, test_url, True)
        except Exception as rollback_error:
            raise TransactionError("transaction_failed_rollback_unverified") from rollback_error
        raise TransactionError("remove_failed_rolled_back") from None
    return {"state": "removed", "exit_id": exit_id,
            "remaining_exits": len(candidate_manifest["exits"])}



def set_strategy(panel, store, strategy, *, health_check=None):
    """Transactionally change only the Multi-Exit balancer strategy."""
    from config import STRATEGIES
    if strategy not in STRATEGIES:
        raise TransactionError("strategy_invalid")
    old_template, test_url = read_template(panel)
    old_manifest = _read_manifest(store)
    if not old_manifest["enabled"]:
        raise TransactionError("multi_exit_not_enabled")
    _validate_active_state(old_template, old_manifest)
    candidate_manifest = copy.deepcopy(old_manifest)
    candidate_manifest["strategy"] = strategy
    from balancer import build_components
    components = build_components(candidate_manifest)
    candidate = copy.deepcopy(old_template)
    candidate["routing"]["balancers"] = [
        item for item in candidate["routing"].get("balancers", [])
        if item.get("tag") != MANAGER_BALANCER_TAG
    ] + copy.deepcopy(components["balancers"])
    try:
        _panel_save(panel, candidate, test_url)
        actual, _ = read_template(panel)
        if not _readback_matches(actual, candidate):
            raise TransactionError("xray_readback_mismatch")
        _write_manifest(store, candidate_manifest)
        if _read_manifest(store) != candidate_manifest:
            raise TransactionError("manifest_readback_mismatch")
        if health_check is not None and health_check(panel, candidate_manifest) is not True:
            raise TransactionError("health_check_failed")
    except Exception as error:
        try:
            _rollback(panel, store, old_template, old_manifest, test_url, True)
        except Exception as rollback_error:
            raise TransactionError("transaction_failed_rollback_unverified") from rollback_error
        if isinstance(error, TransactionError):
            raise
        raise TransactionError("strategy_update_failed_rolled_back") from None
    return {"state": "updated", "strategy": strategy}


def inspect_active(panel, store):
    """Read-only status snapshot; never probes or mutates Xray configuration."""
    template, _ = read_template(panel)
    manifest = _read_manifest(store)
    inspection = inspect_template(template, manifest)
    if not manifest["enabled"]:
        state = "disabled" if inspection["state"] == "clean" else "conflict"
    else:
        try:
            _validate_active_state(template, manifest)
            state = "active"
        except TransactionError as error:
            state = "conflict"
            inspection["conflicts"].append(str(error))
    return {
        "state": state,
        "enabled": manifest["enabled"],
        "strategy": manifest["strategy"],
        "exit_count": len(manifest["exits"]),
        "enabled_exit_count": sum(item["enabled"] for item in manifest["exits"]),
        "observatory": copy.deepcopy(manifest["observatory"]),
        "exits": [
            {"id": item["id"], "tag": item["tag"], "label": item["label"],
             "host": item["host"], "port": item["port"], "enabled": item["enabled"]}
            for item in manifest["exits"]
        ],
        "config": inspection,
    }


def set_observatory_settings(panel, store, settings, *, health_check=None):
    """Transactionally update only Observatory settings and matching Xray block."""
    from observatory import build_observatory
    if not isinstance(settings, dict) or set(settings) != {
        "probe_url", "probe_interval", "probe_timeout"
    }:
        raise TransactionError("observatory_settings_invalid")
    old_template, test_url = read_template(panel)
    old_manifest = _read_manifest(store)
    if not old_manifest["enabled"]:
        raise TransactionError("multi_exit_not_enabled")
    _validate_active_state(old_template, old_manifest)
    candidate_manifest = copy.deepcopy(old_manifest)
    candidate_manifest["observatory"] = copy.deepcopy(settings)
    try:
        candidate_manifest = validate_manifest(candidate_manifest)
        observatory = build_observatory(candidate_manifest["observatory"])
    except (ManifestError, ValueError) as error:
        raise TransactionError(str(error)) from None
    candidate = copy.deepcopy(old_template)
    candidate["observatory"] = observatory
    try:
        _panel_save(panel, candidate, test_url)
        actual, _ = read_template(panel)
        if not _readback_matches(actual, candidate):
            raise TransactionError("xray_readback_mismatch")
        _write_manifest(store, candidate_manifest)
        if _read_manifest(store) != candidate_manifest:
            raise TransactionError("manifest_readback_mismatch")
        if health_check is not None and health_check(panel, candidate_manifest) is not True:
            raise TransactionError("health_check_failed")
    except Exception as error:
        try:
            _rollback(panel, store, old_template, old_manifest, test_url, True)
        except Exception as rollback_error:
            raise TransactionError("transaction_failed_rollback_unverified") from rollback_error
        if isinstance(error, TransactionError):
            raise
        raise TransactionError("observatory_update_failed_rolled_back") from None
    return {"state": "updated", "observatory": candidate_manifest["observatory"]}


def disable_multi_exit(panel, store):
    """Transactionally remove only verified manager-owned Xray resources."""
    old_template, test_url = read_template(panel)
    old_manifest = _read_manifest(store)
    if not old_manifest["enabled"]:
        raise TransactionError("multi_exit_not_enabled")
    _validate_active_state(old_template, old_manifest)
    managed_tags = {item["tag"] for item in old_manifest["exits"]}
    candidate = copy.deepcopy(old_template)
    candidate["outbounds"] = [
        item for item in candidate["outbounds"]
        if item.get("tag") not in managed_tags | {MANAGER_FALLBACK_TAG}
    ]
    candidate["routing"]["balancers"] = [
        item for item in candidate["routing"].get("balancers", [])
        if item.get("tag") != MANAGER_BALANCER_TAG
    ]
    from routing import remove_rules
    candidate["routing"]["rules"] = remove_rules(candidate["routing"]["rules"])
    candidate.pop("observatory", None)
    candidate_manifest = copy.deepcopy(old_manifest)
    candidate_manifest["enabled"] = False
    candidate_manifest["exits"] = []
    try:
        _panel_save(panel, candidate, test_url)
        actual, _ = read_template(panel)
        if not _readback_matches(actual, candidate):
            raise TransactionError("xray_readback_mismatch")
        _write_manifest(store, candidate_manifest)
        if _read_manifest(store) != candidate_manifest:
            raise TransactionError("manifest_readback_mismatch")
    except Exception as error:
        try:
            _rollback(panel, store, old_template, old_manifest, test_url, True)
        except Exception as rollback_error:
            raise TransactionError("transaction_failed_rollback_unverified") from rollback_error
        if isinstance(error, TransactionError):
            raise
        raise TransactionError("disable_failed_rolled_back") from None
    return {"state": "disabled", "removed_exits": len(managed_tags)}
