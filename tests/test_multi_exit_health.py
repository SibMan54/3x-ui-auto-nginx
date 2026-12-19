"""Read-only health checks for managed Multi-Exit outbounds."""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assets" / "multi-exit"))
from config import empty_manifest
from health import check_all_exits, check_outbound, HealthCheckError


class FakePanel:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.calls = []
    def request(self, path, data=None, **options):
        self.calls.append((path, data, options))
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return {"obj": result}


def fixture():
    manifest = empty_manifest()
    manifest["exits"] = [
        {"id": "nl-1", "tag": "mx-exit-nl-1", "label": "NL", "host": "nl.example",
         "port": 443, "transport": "vless-reality-tcp-vision", "enabled": True},
        {"id": "de-1", "tag": "mx-exit-de-1", "label": "DE", "host": "de.example",
         "port": 443, "transport": "vless-reality-tcp-vision", "enabled": True},
    ]
    template = {"outbounds": [
        {"tag": "mx-exit-nl-1", "protocol": "vless", "settings": {}},
        {"tag": "mx-exit-de-1", "protocol": "vless", "settings": {}},
    ]}
    return template, manifest


class MultiExitHealth(unittest.TestCase):
    def test_check_outbound_reports_healthy_probe(self):
        panel = FakePanel([{"success": True, "tag": "mx-exit-nl-1", "mode": "real",
                            "delay": 27, "httpStatus": 204}])
        result = check_outbound(panel, {"tag": "mx-exit-nl-1", "protocol": "vless"})
        self.assertEqual(result, {"state": "healthy", "tag": "mx-exit-nl-1",
                                  "delay_ms": 27, "http_status": 204})
        self.assertEqual(len(panel.calls), 1)
        self.assertEqual(panel.calls[0][2]["method"], "POST")

    def test_all_exits_reports_mixed_state_without_config_mutation(self):
        template, manifest = fixture()
        before = copy.deepcopy(template)
        panel = FakePanel([
            {"success": True, "tag": "mx-exit-nl-1", "delay": 15, "httpStatus": 204},
            {"success": False, "tag": "mx-exit-de-1", "delay": 0, "httpStatus": 0},
        ])
        result = check_all_exits(panel, template, manifest)
        self.assertEqual(result["state"], "degraded")
        self.assertEqual((result["healthy"], result["unhealthy"]), (1, 1))
        self.assertEqual(template, before)

    def test_panel_error_is_sanitized_and_does_not_leak_details(self):
        panel = FakePanel([RuntimeError("private-password")])
        result = check_outbound(panel, {"tag": "mx-exit-nl-1", "protocol": "vless"})
        self.assertEqual(result, {"state": "unknown", "reason": "panel_request_failed",
                                  "tag": "mx-exit-nl-1"})
        self.assertNotIn("private-password", repr(result))

    def test_missing_and_duplicate_owned_outbounds_are_unknown(self):
        template, manifest = fixture()
        template["outbounds"].append(copy.deepcopy(template["outbounds"][0]))
        panel = FakePanel([{"success": True, "tag": "mx-exit-de-1",
                            "delay": 18, "httpStatus": 204}])
        result = check_all_exits(panel, template, manifest)
        self.assertEqual(result["unknown"], 1)
        self.assertEqual(result["healthy"], 1)
        self.assertEqual(result["exits"][0]["reason"], "outbound_missing_or_ambiguous")
        self.assertEqual(len(panel.calls), 1)

    def test_disabled_exits_are_not_probed(self):
        template, manifest = fixture()
        manifest["exits"][1]["enabled"] = False
        panel = FakePanel([{"success": True, "tag": "mx-exit-nl-1",
                            "delay": 12, "httpStatus": 204}])
        result = check_all_exits(panel, template, manifest)
        self.assertEqual(result["checked"], 1)
        self.assertEqual(len(panel.calls), 1)

    def test_unmanaged_outbound_is_rejected(self):
        with self.assertRaisesRegex(HealthCheckError, "outbound_not_managed"):
            check_outbound(FakePanel(), {"tag": "foreign", "protocol": "vless"})
