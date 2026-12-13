"""Transactional Multi-Exit manager tests using in-memory fakes."""
import copy
import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assets" / "multi-exit"))
from config import empty_manifest
from manager import TransactionError, add_exit, remove_exit
from outbound import build_outbound, manifest_metadata

LINK = ("vless://123e4567-e89b-12d3-a456-426614174000@exit.example.net:443"
        "?encryption=none&security=reality&sni=www.example.com&fp=chrome"
        "&pbk=PUBLIC_KEY&sid=abcd&type=tcp&flow=xtls-rprx-vision#NL")


class MemoryStore:
    def __init__(self, value=None, fail_write=False):
        self.value = copy.deepcopy(value)
        self.fail_write = fail_write
    def read(self):
        return copy.deepcopy(self.value)
    def write(self, value):
        if self.fail_write:
            raise OSError("simulated storage failure")
        import json
        self.value = json.loads(value)
    def delete(self):
        self.value = None


class FakePanel:
    def __init__(self, template=None, fail_save=False, mismatch=False):
        self.template = copy.deepcopy(template or {
            "outbounds": [{"tag": "direct", "protocol": "freedom"}],
            "routing": {"rules": [], "balancers": []},
        })
        self.test_url = "https://example.com"
        self.fail_save = fail_save
        self.fail_save_used = False
        self.mismatch = mismatch
        self.mismatch_used = False
        self.calls = []
    def request(self, path, data=None, method="GET", form=False, timeout=None):
        self.calls.append((path, method))
        if path == "panel/api/xray/":
            return {"obj": {"xraySetting": copy.deepcopy(self.template),
                            "outboundTestUrl": self.test_url}}
        if path == "panel/api/xray/testOutbound":
            outbound = __import__("json").loads(data["outbound"])
            return {"obj": {"success": True, "tag": outbound["tag"], "mode": "real",
                            "delay": 12, "httpStatus": 204}}
        if path == "panel/api/xray/update":
            if self.fail_save and not self.fail_save_used:
                self.fail_save_used = True
                raise OSError("simulated one-shot panel failure")
            self.template = __import__("json").loads(data["xraySetting"])
            if self.mismatch and not self.mismatch_used:
                self.template["outbounds"].append({"tag": "unexpected", "protocol": "freedom"})
                self.mismatch_used = True
            return {"obj": {"success": True}}
        raise AssertionError("unexpected panel endpoint: " + path)


class MultiExitTransactions(unittest.TestCase):
    def test_add_exit_applies_only_after_real_outbound_probe_and_readback(self):
        panel, store = FakePanel(), MemoryStore()
        result = add_exit(panel, store, LINK, "nl-1", "Netherlands",
                          build_outbound, manifest_metadata)
        self.assertEqual(result["state"], "added")
        self.assertTrue(store.value["enabled"])
        self.assertEqual([x["tag"] for x in panel.template["outbounds"]],
                         ["direct", "mx-exit-nl-1", "mx-blackhole"])
        self.assertEqual(panel.template["routing"]["balancers"][0]["fallbackTag"], "mx-blackhole")
        paths = [call[0] for call in panel.calls]
        self.assertLess(paths.index("panel/api/xray/testOutbound"), paths.index("panel/api/xray/update"))

    def test_second_exit_reuses_manager_owned_components(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "Netherlands",
                 build_outbound, manifest_metadata)
        second_link = LINK.replace("exit.example.net", "de.example.net")
        result = add_exit(panel, store, second_link, "de-1", "Germany",
                          build_outbound, manifest_metadata)
        self.assertEqual(result["state"], "added")
        self.assertEqual(store.value["exits"], [
            manifest_metadata(LINK, "nl-1", "Netherlands"),
            manifest_metadata(second_link, "de-1", "Germany"),
        ])
        tags = [item["tag"] for item in panel.template["outbounds"]]
        self.assertEqual(tags.count("mx-blackhole"), 1)
        self.assertEqual(tags.count("mx-exit-nl-1"), 1)
        self.assertEqual(tags.count("mx-exit-de-1"), 1)
        self.assertEqual(len(panel.template["routing"]["balancers"]), 1)

    def test_refuses_standard_cascade_without_any_write(self):
        template = FakePanel().template
        template["outbounds"].append({"tag": "cascade-exit", "protocol": "vless"})
        panel, store = FakePanel(template), MemoryStore()
        with self.assertRaisesRegex(TransactionError, "xray_config_conflict"):
            add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        self.assertNotIn("panel/api/xray/update", [call[0] for call in panel.calls])

    def test_failed_panel_save_keeps_original_config_and_manifest(self):
        panel, store = FakePanel(fail_save=True), MemoryStore()
        with self.assertRaisesRegex(TransactionError, "transaction_failed_rolled_back"):
            add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        self.assertEqual(panel.template["outbounds"], [{"tag": "direct", "protocol": "freedom"}])
        self.assertIsNone(store.value)

    def test_readback_mismatch_triggers_rollback(self):
        panel, store = FakePanel(mismatch=True), MemoryStore()
        with self.assertRaisesRegex(TransactionError, "xray_readback_mismatch"):
            add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        self.assertEqual(panel.template["outbounds"], [{"tag": "direct", "protocol": "freedom"}])
        self.assertIsNone(store.value)

    def test_manifest_write_failure_rolls_back_panel_config(self):
        panel, store = FakePanel(), MemoryStore(fail_write=True)
        with self.assertRaisesRegex(TransactionError, "transaction_failed_rolled_back"):
            add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        self.assertEqual(panel.template["outbounds"], [{"tag": "direct", "protocol": "freedom"}])
        self.assertIsNone(store.value)

    def test_health_failure_rolls_back_both_stores(self):
        panel, store = FakePanel(), MemoryStore()
        with self.assertRaisesRegex(TransactionError, "health_check_failed"):
            add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata,
                     health_check=lambda *_: False)
        self.assertEqual(panel.template["outbounds"], [{"tag": "direct", "protocol": "freedom"}])
        self.assertIsNone(store.value)

    def test_remove_exit_preserves_foreign_outbounds_and_updates_manifest(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        panel.template["outbounds"].append({"tag": "foreign", "protocol": "freedom"})
        result = remove_exit(panel, store, "nl-1")
        self.assertEqual(result["state"], "removed")
        self.assertEqual(store.value["exits"], [])
        self.assertFalse(store.value["enabled"])
        self.assertEqual([x["tag"] for x in panel.template["outbounds"]], ["direct", "foreign"])

    def test_remove_last_exit_rollback_on_health_failure(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        with self.assertRaisesRegex(TransactionError, "remove_failed_rolled_back"):
            remove_exit(panel, store, "nl-1", health_check=lambda *_: False)
        self.assertTrue(store.value["enabled"])
        self.assertIn("mx-exit-nl-1", [x["tag"] for x in panel.template["outbounds"]])
