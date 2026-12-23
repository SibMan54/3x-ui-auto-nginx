"""Read-only Multi-Exit outbound health checks through the 3X-UI API."""
from __future__ import annotations

import json

TEST_ENDPOINT = "panel/api/xray/testOutbound"


class HealthCheckError(RuntimeError):
    """Raised when an exit cannot be checked safely."""


def _safe_probe_result(payload, expected_tag):
    if not isinstance(payload, dict):
        return {"state": "unknown", "reason": "invalid_response", "tag": expected_tag}
    if payload.get("success") is True and payload.get("tag") == expected_tag:
        delay = payload.get("delay")
        status = payload.get("httpStatus")
        if type(delay) is int and delay > 0 and (
            status is None or (type(status) is int and 200 <= status < 300)
        ):
            result = {"state": "healthy", "tag": expected_tag, "delay_ms": delay}
            if type(status) is int:
                result["http_status"] = status
            return result
    # Return normalized diagnostics only. Never expose raw panel errors, which
    # may contain endpoint details or other sensitive transport information.
    if payload.get("success") is not True:
        reason = "probe_not_successful"
    elif payload.get("tag") != expected_tag:
        reason = "probe_tag_mismatch"
    elif type(payload.get("delay")) is not int or payload.get("delay") <= 0:
        reason = "probe_delay_invalid"
    elif payload.get("httpStatus") is not None and (
        type(payload.get("httpStatus")) is not int or not 200 <= payload["httpStatus"] < 300
    ):
        reason = "probe_http_status_error"
    else:
        reason = "probe_failed"
    return {"state": "unhealthy", "reason": reason, "tag": expected_tag}


def check_outbound(panel, outbound, *, timeout=30):
    """Probe one existing outbound; never writes Xray config or manifest."""
    if not isinstance(outbound, dict):
        raise HealthCheckError("outbound_invalid")
    tag = outbound.get("tag")
    if not isinstance(tag, str) or not tag.startswith("mx-exit-"):
        raise HealthCheckError("outbound_not_managed")
    try:
        response = panel.request(
            TEST_ENDPOINT,
            {"outbound": json.dumps(outbound, separators=(",", ":")), "mode": "real"},
            method="POST", form=True, timeout=timeout,
        )
        payload = response.get("obj") if isinstance(response, dict) else None
    except Exception:
        return {"state": "unknown", "reason": "panel_request_failed", "tag": tag}
    return _safe_probe_result(payload, tag)


def check_all_exits(panel, template, manifest, *, timeout=30):
    """Return sanitized health records for enabled exits in manifest order."""
    if not isinstance(template, dict) or not isinstance(manifest, dict):
        raise HealthCheckError("input_invalid")
    outbounds = template.get("outbounds")
    exits = manifest.get("exits")
    if not isinstance(outbounds, list) or not isinstance(exits, list):
        raise HealthCheckError("input_invalid")
    by_tag = {}
    for outbound in outbounds:
        if isinstance(outbound, dict) and isinstance(outbound.get("tag"), str):
            by_tag.setdefault(outbound["tag"], []).append(outbound)
    results = []
    for item in exits:
        if not isinstance(item, dict) or item.get("enabled") is not True:
            continue
        tag = item.get("tag")
        matches = by_tag.get(tag, [])
        if len(matches) != 1:
            results.append({"state": "unknown", "reason": "outbound_missing_or_ambiguous",
                            "tag": tag if isinstance(tag, str) else None})
            continue
        result = check_outbound(panel, matches[0], timeout=timeout)
        result["id"] = item.get("id")
        result["label"] = item.get("label")
        results.append(result)
    return {
        "state": ("healthy" if results and all(x["state"] == "healthy" for x in results)
                  else "degraded" if any(x["state"] == "healthy" for x in results)
                  else "unavailable" if results and all(x["state"] == "unhealthy" for x in results)
                  else "unknown"),
        "checked": len(results),
        "healthy": sum(x["state"] == "healthy" for x in results),
        "unhealthy": sum(x["state"] == "unhealthy" for x in results),
        "unknown": sum(x["state"] == "unknown" for x in results),
        "exits": results,
    }
