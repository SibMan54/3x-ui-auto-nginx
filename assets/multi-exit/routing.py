"""Owned Multi-Exit routing rules and conflict checks."""
from __future__ import annotations

BALANCER_TAG = "mx-balancer"
RULE_COMMENTS = ("MULTI-EXIT - RU", "MULTI-EXIT - RU2", "MULTI-EXIT - EXIT")
CONDITIONS = (
    "domain", "domains", "ip", "port", "sourcePort", "source", "sourceIP",
    "user", "inboundTag", "protocol", "attrs", "localIP", "localPort",
    "vlessRoute", "process", "localOS",
)


class RoutingError(ValueError):
    """Fixed routing refusal reason."""


def build_rules():
    """Mirror the standard cascade policy, routing non-RU TCP/UDP via balancer."""
    return [
        {"type": "field", "domain": ["geosite:category-ru"], "outboundTag": "direct",
         "comment": RULE_COMMENTS[0], "enabled": True},
        {"type": "field", "ip": ["geoip:ru"], "outboundTag": "direct",
         "comment": RULE_COMMENTS[1], "enabled": True},
        {"type": "field", "network": "tcp,udp", "balancerTag": BALANCER_TAG,
         "comment": RULE_COMMENTS[2], "enabled": True},
    ]


def _networks(rule):
    value = rule.get("network")
    if value is None:
        return {"tcp", "udp"}
    if isinstance(value, str):
        return {part.strip().lower() for part in value.split(",") if part.strip()}
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return {item.strip().lower() for item in value if item.strip()}
    raise RoutingError("routing_network_invalid")


def has_universal_interceptor(rules):
    """Detect earlier active catch-all rules that would shadow Multi-Exit."""
    for index, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise RoutingError("routing_rule_invalid")
        if rule.get("enabled") is False or rule.get("comment") in RULE_COMMENTS:
            continue
        if rule.get("outboundTag") == "api" and "api" in (rule.get("inboundTag") or []):
            continue
        if any(rule.get(key) not in (None, "", [], {}) for key in CONDITIONS):
            continue
        networks = _networks(rule)
        if networks & {"tcp", "udp"}:
            return index + 1
    return None


def apply_rules(rules):
    if not isinstance(rules, list):
        raise RoutingError("routing_rules_invalid")
    if has_universal_interceptor(rules):
        raise RoutingError("routing_rule_intercepts_multi_exit")
    foreign = [rule for rule in rules if rule.get("comment") not in RULE_COMMENTS]
    return foreign + build_rules()


def remove_rules(rules):
    if not isinstance(rules, list):
        raise RoutingError("routing_rules_invalid")
    return [rule for rule in rules if not isinstance(rule, dict)
            or rule.get("comment") not in RULE_COMMENTS]


def validate_rules(rules):
    expected = build_rules()
    owned = [rule for rule in rules if isinstance(rule, dict)
             and rule.get("comment") in RULE_COMMENTS]
    if owned != expected:
        raise RoutingError("routing_rules_mismatch")
    if has_universal_interceptor([rule for rule in rules if rule not in owned]):
        raise RoutingError("routing_rule_intercepts_multi_exit")
    return True
