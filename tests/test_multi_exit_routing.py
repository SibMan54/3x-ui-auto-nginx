"""Tests for Multi-Exit routing policy and conflict detection."""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assets" / "multi-exit"))
from routing import (RULE_COMMENTS, RoutingError, apply_rules, build_rules,
                     has_universal_interceptor, remove_rules, validate_rules)


class MultiExitRouting(unittest.TestCase):
    def test_builds_ru_bypass_and_balancer_rules(self):
        rules = build_rules()
        self.assertEqual([item["comment"] for item in rules], list(RULE_COMMENTS))
        self.assertEqual(rules[0]["outboundTag"], "direct")
        self.assertEqual(rules[1]["outboundTag"], "direct")
        self.assertEqual(rules[2]["balancerTag"], "mx-balancer")
        self.assertEqual(rules[2]["network"], "tcp,udp")
        self.assertTrue(validate_rules(rules))

    def test_preserves_foreign_rules_and_replaces_owned_rules(self):
        foreign = [{"type": "field", "protocol": ["bittorrent"], "outboundTag": "blocked"}]
        original = foreign + build_rules()
        result = apply_rules(original)
        self.assertEqual(result, original)
        self.assertEqual(result[0], foreign[0])
        self.assertEqual(len([x for x in result if x.get("comment") in RULE_COMMENTS]), 3)
        self.assertEqual(original, foreign + build_rules())

    def test_detects_catch_all_rule_that_would_shadow_balancer(self):
        rules = [{"type": "field", "network": "tcp,udp", "outboundTag": "direct"}]
        self.assertEqual(has_universal_interceptor(rules), 1)
        with self.assertRaisesRegex(RoutingError, "routing_rule_intercepts_multi_exit"):
            apply_rules(rules)

    def test_allows_specific_rules_and_api_rule(self):
        rules = [
            {"inboundTag": ["api"], "outboundTag": "api"},
            {"ip": ["geoip:private"], "outboundTag": "direct"},
            {"protocol": ["bittorrent"], "outboundTag": "blocked"},
        ]
        self.assertIsNone(has_universal_interceptor(rules))
        self.assertEqual(len(apply_rules(rules)), 6)

    def test_removes_only_owned_rules(self):
        foreign = {"domain": ["example.com"], "outboundTag": "direct"}
        self.assertEqual(remove_rules([foreign] + build_rules()), [foreign])

    def test_rejects_malformed_network_values(self):
        with self.assertRaisesRegex(RoutingError, "routing_network_invalid"):
            has_universal_interceptor([{"network": 42}])


