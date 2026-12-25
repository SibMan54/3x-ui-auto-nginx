"""Tests for native Xray Multi-Exit balancer and fallback components."""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assets" / "multi-exit"))
from balancer import BalancerError, build_components, validate_components
from config import empty_manifest


def sample_manifest():
    value = empty_manifest()
    value["exits"] = [
        {"id": "nl-1", "tag": "mx-exit-nl-1", "label": "NL", "host": "nl.example",
         "port": 443, "transport": "vless-reality-tcp-vision", "enabled": True},
        {"id": "de-1", "tag": "mx-exit-de-1", "label": "DE", "host": "de.example",
         "port": 443, "transport": "vless-reality-tcp-vision", "enabled": True},
    ]
    return value


class MultiExitBalancer(unittest.TestCase):
    def test_builds_scoped_round_robin_components(self):
        manifest = sample_manifest()
        result = build_components(manifest)
        self.assertEqual(result["balancers"][0]["strategy"], {"type": "roundRobin"})
        self.assertEqual(result["balancers"][0]["selector"], ["mx-exit-"])
        self.assertEqual(result["observatory"]["subjectSelector"], ["mx-exit-"])
        self.assertEqual(result["selected_exit_tags"], ["mx-exit-de-1", "mx-exit-nl-1"])
        self.assertTrue(validate_components(result, manifest))

    def test_supports_each_native_strategy(self):
        for strategy in ("random", "roundRobin", "leastPing", "leastLoad"):
            with self.subTest(strategy=strategy):
                manifest = sample_manifest()
                manifest["strategy"] = strategy
                self.assertEqual(build_components(manifest)["balancers"][0]["strategy"]["type"], strategy)

    def test_references_panel_owned_blackhole_fallback_not_direct(self):
        result = build_components(sample_manifest())
        self.assertEqual(result["balancers"][0]["fallbackTag"], "blocked")
        self.assertEqual(result["outbounds"], [])
        self.assertNotIn("direct", repr(result))

    def test_no_enabled_exits_fails_closed_before_generation(self):
        manifest = sample_manifest()
        for item in manifest["exits"]:
            item["enabled"] = False
        with self.assertRaisesRegex(BalancerError, "no_enabled_exits"):
            build_components(manifest)

    def test_validator_rejects_manager_owned_fallback_outbound(self):
        manifest = sample_manifest()
        result = build_components(manifest)
        result["outbounds"] = [{"tag": "blocked", "protocol": "blackhole"}]
        with self.assertRaisesRegex(BalancerError, "unexpected_manager_outbounds"):
            validate_components(result, manifest)

    def test_validator_rejects_broad_or_unscoped_selectors(self):
        manifest = sample_manifest()
        result = build_components(manifest)
        result["balancers"][0]["selector"] = [""]
        with self.assertRaisesRegex(BalancerError, "balancer_selector_invalid"):
            validate_components(result, manifest)
        result = build_components(manifest)
        result["observatory"]["subjectSelector"] = [""]
        with self.assertRaisesRegex(BalancerError, "observatory_selector_invalid"):
            validate_components(result, manifest)

    def test_builder_does_not_mutate_manifest(self):
        manifest = sample_manifest()
        original = copy.deepcopy(manifest)
        build_components(manifest)
        self.assertEqual(manifest, original)
