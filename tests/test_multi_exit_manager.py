"""Tests for the read-only Multi-Exit Manager foundation."""
import copy
import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assets" / "multi-exit"))
from config import ManifestError, empty_manifest, validate_manifest
from manager import InspectionError, inspect_template, normalize_template, read_template

class ManifestTests(unittest.TestCase):
    def test_empty_manifest_is_valid(self):
        value = empty_manifest()
        self.assertEqual(validate_manifest(value), value)
    def test_valid_exit_metadata(self):
        value = empty_manifest()
        value["exits"].append({"id": "nl-1", "tag": "mx-exit-nl-1", "label": "Netherlands", "host": "exit.example.net", "port": 443, "transport": "vless-reality-tcp-vision", "enabled": True})
        self.assertEqual(validate_manifest(value)["exits"][0]["id"], "nl-1")
    def test_rejects_secret_or_unknown_fields(self):
        value = empty_manifest(); value["link"] = "vless://secret"
        with self.assertRaisesRegex(ManifestError, "manifest_fields_invalid"):
            validate_manifest(value)
    def test_rejects_duplicate_ids_and_bad_tags(self):
        value = empty_manifest()
        record = {"id": "node-a", "tag": "mx-exit-node-a", "label": "A", "host": "a.example", "port": 443, "transport": "vless-reality-tcp-vision", "enabled": True}
        value["exits"] = [record, copy.deepcopy(record)]
        with self.assertRaisesRegex(ManifestError, "exit_duplicate"):
            validate_manifest(value)
        value["exits"] = [dict(record, tag="foreign-tag")]
        with self.assertRaisesRegex(ManifestError, "exit_tag_invalid"):
            validate_manifest(value)
    def test_rejects_bool_port_and_unknown_transport(self):
        value = empty_manifest()
        value["exits"] = [{"id": "node-a", "tag": "mx-exit-node-a", "label": "A", "host": "a.example", "port": True, "transport": "vless-reality-tcp-vision", "enabled": True}]
        with self.assertRaisesRegex(ManifestError, "exit_port_invalid"):
            validate_manifest(value)
        value["exits"][0]["port"] = 443; value["exits"][0]["transport"] = "ws"
        with self.assertRaisesRegex(ManifestError, "exit_transport_unsupported"):
            validate_manifest(value)

class InspectionTests(unittest.TestCase):
    def setUp(self):
        self.template = {"outbounds": [{"tag": "direct", "protocol": "freedom"}], "routing": {"rules": [], "balancers": []}}
    def test_clean_template_and_input_immutability(self):
        original = copy.deepcopy(self.template)
        result = inspect_template(self.template, empty_manifest())
        self.assertEqual(result["state"], "clean"); self.assertEqual(result["manifest_exit_count"], 0)
        self.assertEqual(self.template, original)
    def test_detects_standard_cascade_even_when_partial(self):
        template = copy.deepcopy(self.template); template["outbounds"].append({"tag": "cascade-exit", "protocol": "vless"})
        result = inspect_template(template)
        self.assertEqual(result["state"], "conflict"); self.assertIn("standard_cascade_present", result["conflicts"])
    def test_detects_standard_cascade_rules_without_outbound(self):
        template = copy.deepcopy(self.template); template["routing"]["rules"].append({"type": "field", "comment": "CASCADE - RU"})
        self.assertEqual(inspect_template(template)["standard_cascade"]["routing_rule_lines"], [1])
    def test_detects_reserved_outbound_and_balancer_selector_conflicts(self):
        template = copy.deepcopy(self.template); template["outbounds"].append({"tag": "mx-exit-node-a", "protocol": "vless"})
        template["routing"]["balancers"].append({"tag": "other", "selector": ["mx-exit-"]})
        result = inspect_template(template)
        self.assertEqual(result["state"], "conflict"); self.assertEqual(result["reserved_outbound_tags"], ["mx-exit-node-a"])
        self.assertEqual(result["reserved_balancer_lines"], [1])
    def test_rejects_malformed_config_shapes(self):
        for value in ([], {"outbounds": {}, "routing": {"rules": []}}, {"outbounds": [], "routing": {"rules": {}, "balancers": []}}):
            with self.subTest(value=value), self.assertRaises(InspectionError): normalize_template(value)
    def test_read_template_uses_only_read_endpoint(self):
        class Panel:
            def __init__(self, template): self.template, self.calls = template, []
            def request(self, path, **kwargs):
                self.calls.append((path, kwargs)); return {"obj": {"xraySetting": self.template, "outboundTestUrl": "https://example.com"}}
        panel = Panel(copy.deepcopy(self.template)); template, url = read_template(panel)
        self.assertEqual(url, "https://example.com"); self.assertEqual(template["outbounds"][0]["tag"], "direct")
        self.assertEqual(len(panel.calls), 1); self.assertEqual(panel.calls[0][0], "panel/api/xray/")
        self.assertEqual(panel.calls[0][1].get("method"), "POST")
