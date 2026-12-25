"""Transactional Multi-Exit manager tests using in-memory fakes."""
import copy
import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assets" / "multi-exit"))
from config import empty_manifest
from manager import (TransactionError, add_exit, remove_exit, set_strategy,
                     inspect_active, set_observatory_settings, disable_multi_exit)
from outbound import build_outbound, manifest_metadata
from routing import RULE_COMMENTS, build_rules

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
            # Simulate a single failed commit; rollback must be allowed to
            # restore the previously committed manifest.
            self.fail_write = False
            raise OSError("simulated storage failure")
        import json
        self.value = json.loads(value)
    def delete(self):
        self.value = None


class FakePanel:
    def __init__(self, template=None, fail_save=False, mismatch=False):
        self.template = copy.deepcopy(template or {
            "outbounds": [{"tag": "direct", "protocol": "freedom"},
                         {"tag": "blocked", "protocol": "blackhole"}],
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
        self.assertEqual(result["exit"]["label"], "mx-exit-nl-1")
        self.assertEqual(result["exit"]["host"], "exit.example.net")
        self.assertEqual(result["exit"]["port"], 443)
        self.assertEqual(result["exit_count"], 1)
        self.assertEqual(result["enabled_exit_count"], 1)
        self.assertEqual(result["strategy"], "roundRobin")
        self.assertTrue(store.value["enabled"])
        self.assertEqual([x["tag"] for x in panel.template["outbounds"]],
                         ["direct", "blocked", "mx-exit-nl-1"])
        self.assertEqual(panel.template["routing"]["balancers"][0]["fallbackTag"], "blocked")
        owned_rules = [rule for rule in panel.template["routing"]["rules"] if rule.get("comment") in RULE_COMMENTS]
        self.assertEqual([rule["comment"] for rule in owned_rules], list(RULE_COMMENTS))
        self.assertEqual(owned_rules[-1]["balancerTag"], "mx-balancer")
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
        expected_exits = [
            manifest_metadata(LINK, "nl-1", "Netherlands"),
            manifest_metadata(second_link, "de-1", "Germany"),
        ]
        for item in expected_exits:
            item["label"] = item["tag"]
        self.assertEqual(store.value["exits"], expected_exits)
        tags = [item["tag"] for item in panel.template["outbounds"]]
        self.assertEqual(tags.count("blocked"), 1)
        self.assertEqual(tags.count("mx-exit-nl-1"), 1)
        self.assertEqual(tags.count("mx-exit-de-1"), 1)
        self.assertEqual(len(panel.template["routing"]["balancers"]), 1)

    def test_three_independent_exits_can_be_added_and_one_removed(self):
        panel, store = FakePanel(), MemoryStore()
        links = [
            (LINK, "nl-1", "Netherlands"),
            (LINK.replace("exit.example.net", "de.example.net"), "de-1", "Germany"),
            (LINK.replace("exit.example.net", "fr.example.net"), "fr-1", "France"),
        ]
        for link, exit_id, label in links:
            add_exit(panel, store, link, exit_id, label,
                     build_outbound, manifest_metadata)
        self.assertEqual([item["id"] for item in store.value["exits"]],
                         ["nl-1", "de-1", "fr-1"])
        result = remove_exit(panel, store, "de-1")
        self.assertEqual(result["remaining_exits"], 2)
        self.assertEqual(result["exit_count"], 2)
        self.assertEqual(result["enabled_exit_count"], 2)
        self.assertEqual(result["removed_exit"]["label"], "mx-exit-de-1")
        self.assertTrue(result["routing_active"])
        tags = [item["tag"] for item in panel.template["outbounds"]]
        self.assertEqual(sum(tag.startswith("mx-exit-") for tag in tags), 2)
        self.assertIn("mx-exit-nl-1", tags)
        self.assertIn("mx-exit-fr-1", tags)
        self.assertNotIn("mx-exit-de-1", tags)
        owned_rules = [rule for rule in panel.template["routing"]["rules"]
                       if rule.get("comment") in RULE_COMMENTS]
        self.assertEqual(owned_rules, build_rules())

    def test_strategy_change_repairs_missing_manager_observatory_transactionally(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        panel.template.pop("observatory")
        result = set_strategy(panel, store, "leastPing")
        self.assertEqual(result["state"], "updated")
        self.assertEqual(result["strategy"], "leastPing")
        self.assertEqual(panel.template["observatory"], {
            "subjectSelector": ["mx-exit-"],
            "probeUrl": "https://www.gstatic.com/generate_204",
            "probeInterval": "1m",
            "enableConcurrency": True,
        })

    def test_remove_exit_repairs_invalid_observatory_in_same_transaction(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        second_link = LINK.replace("exit.example.net", "de.example.net")
        add_exit(panel, store, second_link, "de-1", "DE", build_outbound, manifest_metadata)
        panel.template["observatory"] = {"subjectSelector": ["wrong-selector"]}
        result = remove_exit(panel, store, "nl-1")
        self.assertEqual(result["state"], "removed")
        self.assertEqual(result["remaining_exits"], 1)
        self.assertEqual(panel.template["observatory"], {
            "subjectSelector": ["mx-exit-"],
            "probeUrl": "https://www.gstatic.com/generate_204",
            "probeInterval": "1m",
            "enableConcurrency": True,
        })

    def test_remove_exit_health_failure_rolls_back_observatory_repair_and_exit(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        second_link = LINK.replace("exit.example.net", "de.example.net")
        add_exit(panel, store, second_link, "de-1", "DE", build_outbound, manifest_metadata)
        panel.template.pop("observatory")
        before_template = copy.deepcopy(panel.template)
        before_manifest = copy.deepcopy(store.value)
        with self.assertRaisesRegex(TransactionError, "remove_failed_rolled_back_health_check_failed"):
            remove_exit(panel, store, "nl-1", health_check=lambda *_: False)
        self.assertEqual(panel.template, before_template)
        self.assertEqual(store.value, before_manifest)

    def test_strategy_change_updates_only_owned_balancer_and_manifest(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "Netherlands",
                 build_outbound, manifest_metadata)
        panel.template["routing"]["balancers"].append(
            {"tag": "foreign-balancer", "selector": ["foreign-"]})
        result = set_strategy(panel, store, "leastPing")
        self.assertEqual(result["state"], "updated")
        self.assertEqual(result["strategy"], "leastPing")
        self.assertEqual(result["exit_count"], 1)
        self.assertEqual(result["enabled_exit_count"], 1)
        self.assertEqual(store.value["strategy"], "leastPing")
        balancers = panel.template["routing"]["balancers"]
        self.assertEqual([item["tag"] for item in balancers],
                         ["foreign-balancer", "mx-balancer"])
        self.assertEqual(balancers[-1]["strategy"], {"type": "leastPing"})

    def test_invalid_strategy_does_not_write(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        before = copy.deepcopy(panel.template)
        with self.assertRaisesRegex(TransactionError, "strategy_invalid"):
            set_strategy(panel, store, "cpuLoad")
        self.assertEqual(panel.template, before)

    def test_remove_one_of_two_exits_preserves_remaining_exit_and_routing(self):
        panel, store = FakePanel(), MemoryStore()
        foreign_rule = {"type": "field", "protocol": ["bittorrent"],
                        "outboundTag": "blocked"}
        panel.template["routing"]["rules"].append(copy.deepcopy(foreign_rule))
        add_exit(panel, store, LINK, "nl-1", "Netherlands",
                 build_outbound, manifest_metadata)
        second_link = LINK.replace("exit.example.net", "de.example.net")
        add_exit(panel, store, second_link, "de-1", "Germany",
                 build_outbound, manifest_metadata)
        result = remove_exit(panel, store, "nl-1")
        self.assertEqual(result["remaining_exits"], 1)
        self.assertEqual([item["id"] for item in store.value["exits"]], ["de-1"])
        tags = [item["tag"] for item in panel.template["outbounds"]]
        self.assertNotIn("mx-exit-nl-1", tags)
        self.assertIn("mx-exit-de-1", tags)
        self.assertIn("blocked", tags)
        self.assertEqual(len(panel.template["routing"]["balancers"]), 1)
        rules = panel.template["routing"]["rules"]
        self.assertEqual(rules[0], foreign_rule)
        self.assertEqual([rule for rule in rules
                          if rule.get("comment") in RULE_COMMENTS], build_rules())

    def test_add_refuses_existing_universal_routing_rule_without_config_write(self):
        template = FakePanel().template
        template["routing"]["rules"].append(
            {"type": "field", "network": "tcp,udp", "outboundTag": "direct"})
        panel, store = FakePanel(template), MemoryStore()
        with self.assertRaisesRegex(TransactionError, "routing_rule_intercepts_multi_exit"):
            add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        self.assertNotIn("panel/api/xray/update", [call[0] for call in panel.calls])
        self.assertFalse(store.value)

    def test_add_preserves_specific_foreign_rules_and_places_manager_routes_after_them(self):
        template = FakePanel().template
        foreign = {"type": "field", "protocol": ["bittorrent"], "outboundTag": "blocked"}
        template["routing"]["rules"].append(copy.deepcopy(foreign))
        panel, store = FakePanel(template), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        rules = panel.template["routing"]["rules"]
        self.assertEqual(rules[0], foreign)
        self.assertEqual([rule["comment"] for rule in rules[1:]], list(RULE_COMMENTS))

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
        self.assertEqual(panel.template["outbounds"], [{"tag": "direct", "protocol": "freedom"},
                                                                  {"tag": "blocked", "protocol": "blackhole"}])
        self.assertIsNone(store.value)

    def test_readback_mismatch_triggers_rollback(self):
        panel, store = FakePanel(mismatch=True), MemoryStore()
        with self.assertRaisesRegex(TransactionError, "xray_readback_mismatch"):
            add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        self.assertEqual(panel.template["outbounds"], [{"tag": "direct", "protocol": "freedom"},
                                                                  {"tag": "blocked", "protocol": "blackhole"}])
        self.assertIsNone(store.value)

    def test_manifest_write_failure_rolls_back_panel_config(self):
        panel, store = FakePanel(), MemoryStore(fail_write=True)
        with self.assertRaisesRegex(TransactionError, "transaction_failed_rolled_back"):
            add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        self.assertEqual(panel.template["outbounds"], [{"tag": "direct", "protocol": "freedom"},
                                                                  {"tag": "blocked", "protocol": "blackhole"}])
        self.assertIsNone(store.value)

    def test_health_failure_rolls_back_both_stores(self):
        panel, store = FakePanel(), MemoryStore()
        with self.assertRaisesRegex(TransactionError, "health_check_failed"):
            add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata,
                     health_check=lambda *_: False)
        self.assertEqual(panel.template["outbounds"], [{"tag": "direct", "protocol": "freedom"},
                                                                  {"tag": "blocked", "protocol": "blackhole"}])
        self.assertIsNone(store.value)

    def test_remove_exit_preserves_foreign_outbounds_and_updates_manifest(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        panel.template["outbounds"].append({"tag": "foreign", "protocol": "freedom"})
        result = remove_exit(panel, store, "nl-1")
        self.assertEqual(result["state"], "removed")
        self.assertEqual(store.value["exits"], [])
        self.assertFalse(store.value["enabled"])
        self.assertEqual([x["tag"] for x in panel.template["outbounds"]], ["direct", "blocked", "foreign"])
        self.assertFalse(any(rule.get("comment") in RULE_COMMENTS for rule in panel.template["routing"]["rules"]))

    def test_remove_last_exit_rollback_on_health_failure(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        with self.assertRaisesRegex(TransactionError, "remove_failed_rolled_back"):
            remove_exit(panel, store, "nl-1", health_check=lambda *_: False)
        self.assertTrue(store.value["enabled"])
        self.assertIn("mx-exit-nl-1", [x["tag"] for x in panel.template["outbounds"]])

    def test_observatory_settings_update_is_transactional(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        settings = {"probe_url": "https://www.gstatic.com/generate_204",
                    "probe_interval": "45s", "probe_timeout": "5s"}
        result = set_observatory_settings(panel, store, settings)
        self.assertEqual(result["state"], "updated")
        self.assertEqual(store.value["observatory"], settings)
        self.assertEqual(panel.template["observatory"]["probeInterval"], "45s")

    def test_invalid_observatory_settings_do_not_write(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        before = copy.deepcopy(panel.template)
        settings = {"probe_url": "http://insecure.example/generate_204",
                    "probe_interval": "1m", "probe_timeout": "5s"}
        with self.assertRaisesRegex(TransactionError, "observatory_probe_url_invalid"):
            set_observatory_settings(panel, store, settings)
        self.assertEqual(panel.template, before)

    def test_observatory_update_failure_rolls_back(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        before = copy.deepcopy(panel.template)
        # Enable a one-shot failure only after the initial manifest was committed.
        store.fail_write = True
        with self.assertRaisesRegex(TransactionError, "observatory_update_failed_rolled_back"):
            set_observatory_settings(panel, store, {
                "probe_url": "https://www.gstatic.com/generate_204",
                "probe_interval": "30s", "probe_timeout": "5s"})
        self.assertEqual(panel.template, before)

    def test_inspect_active_does_not_flag_owned_artifacts_as_conflict(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        result = inspect_active(panel, store)
        self.assertEqual(result["state"], "active")
        self.assertNotIn("multi_exit_artifacts_present", result["config"]["conflicts"])

    def test_inspect_template_reports_observatory_selector(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        result = inspect_active(panel, store)
        self.assertEqual(result["config"]["observatory"]["subject_selector"], ["mx-exit-"])

    def test_inspect_active_reports_status_without_writes(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        paths_before = len(panel.calls)
        result = inspect_active(panel, store)
        self.assertEqual(result["state"], "active")
        self.assertEqual(result["exit_count"], 1)
        self.assertEqual(result["exits"][0]["id"], "nl-1")
        self.assertEqual(len(panel.calls), paths_before + 1)
        self.assertEqual(panel.calls[-1][0], "panel/api/xray/")

    def test_disable_multi_exit_removes_only_verified_owned_resources(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        panel.template["outbounds"].append({"tag": "foreign", "protocol": "freedom"})
        panel.template["routing"]["balancers"].append(
            {"tag": "foreign-balancer", "selector": ["foreign-"]})
        result = disable_multi_exit(panel, store)
        self.assertEqual(result["state"], "disabled")
        self.assertEqual(result["removed_exits"], 1)
        self.assertEqual(result["removed_exit_list"][0]["label"], "mx-exit-nl-1")
        self.assertFalse(result["routing_active"])
        self.assertEqual([x["tag"] for x in panel.template["outbounds"]], ["direct", "blocked", "foreign"])
        self.assertEqual([x["tag"] for x in panel.template["routing"]["balancers"]],
                         ["foreign-balancer"])
        self.assertFalse(any(x.get("comment") in RULE_COMMENTS
                             for x in panel.template["routing"]["rules"]))
        self.assertNotIn("observatory", panel.template)
        self.assertFalse(store.value["enabled"])
        self.assertEqual(store.value["exits"], [])

    def test_disable_conflict_refuses_to_write(self):
        panel, store = FakePanel(), MemoryStore()
        add_exit(panel, store, LINK, "nl-1", "NL", build_outbound, manifest_metadata)
        panel.template["routing"]["rules"] = []
        writes_before = sum(path == "panel/api/xray/update" for path, _ in panel.calls)
        with self.assertRaisesRegex(TransactionError, "routing_rules_mismatch"):
            disable_multi_exit(panel, store)
        writes_after = sum(path == "panel/api/xray/update" for path, _ in panel.calls)
        self.assertEqual(writes_after, writes_before)


    def test_auto_identity_uses_first_free_id_and_generated_labels(self):
        from manager import add_exit_auto
        panel, store = FakePanel(), MemoryStore()
        first = add_exit_auto(panel, store, LINK, "", build_outbound, manifest_metadata)
        second_link = LINK.replace("exit.example.net", "de.example.net")
        second = add_exit_auto(panel, store, second_link, "", build_outbound, manifest_metadata)
        self.assertEqual((first["exit_id"], second["exit_id"]), ("1", "2"))
        self.assertEqual([item["label"] for item in store.value["exits"]],
                         ["mx-exit-1", "mx-exit-2"])

    def test_auto_identity_skips_occupied_id_and_label(self):
        from manager import allocate_exit_identity
        manifest = empty_manifest()
        manifest["exits"] = [{
            "id": "1", "tag": "mx-exit-1", "label": "cascade-exit",
            "host": "exit.example.net", "port": 443,
            "transport": "vless-reality-tcp-vision", "enabled": True,
        }]
        template = FakePanel().template
        template["outbounds"].append({"tag": "mx-exit-2", "protocol": "vless"})
        self.assertEqual(allocate_exit_identity(manifest, template), ("3", "mx-exit-3"))

    def test_auto_identity_ignores_legacy_custom_labels(self):
        from manager import add_exit_auto
        panel, store = FakePanel(), MemoryStore()
        add_exit_auto(panel, store, LINK, "My Exit", build_outbound, manifest_metadata)
        second_link = LINK.replace("exit.example.net", "de.example.net")
        add_exit_auto(panel, store, second_link, "my exit", build_outbound, manifest_metadata)
        self.assertEqual([item["label"] for item in store.value["exits"]],
                         ["mx-exit-1", "mx-exit-2"])

    def _standard_cascade_template(self):
        template = FakePanel().template
        original = build_outbound(LINK, "temporary")
        original["tag"] = "cascade-exit"
        template["outbounds"].append(original)
        template["routing"]["rules"] = [
            {"type": "field", "domain": ["geosite:category-ru"], "outboundTag": "direct", "comment": "CASCADE - RU", "enabled": True},
            {"type": "field", "ip": ["geoip:ru"], "outboundTag": "direct", "comment": "CASCADE - RU2", "enabled": True},
            {"type": "field", "network": "tcp,udp", "outboundTag": "cascade-exit", "comment": "CASCADE - EXIT", "enabled": True},
        ]
        return template, original

    def test_standard_cascade_migration_preview_is_read_only(self):
        from manager import inspect_standard_cascade
        template, _ = self._standard_cascade_template()
        panel, store = FakePanel(template), MemoryStore()
        before = copy.deepcopy(panel.template)
        result = inspect_standard_cascade(panel, store)
        self.assertEqual(result["state"], "available")
        self.assertEqual(panel.template, before)
        self.assertNotIn("panel/api/xray/update", [call[0] for call in panel.calls])

    def test_standard_cascade_migration_preserves_outbound_and_foreign_rules(self):
        from manager import migrate_standard_cascade
        template, original = self._standard_cascade_template()
        template["routing"]["rules"].insert(0, {
            "type": "field", "protocol": ["bittorrent"], "outboundTag": "blocked"})
        panel, store = FakePanel(template), MemoryStore()
        result = migrate_standard_cascade(panel, store)
        adopted = next(item for item in panel.template["outbounds"] if item["tag"] == result["tag"])
        expected = copy.deepcopy(original)
        expected["tag"] = result["tag"]
        self.assertEqual(adopted, expected)
        self.assertEqual(store.value["exits"][0]["id"], "1")
        self.assertEqual(store.value["exits"][0]["label"], "mx-exit-1")
        self.assertEqual(panel.template["routing"]["rules"][0]["outboundTag"], "blocked")

    def test_migration_save_failure_rolls_back_original_cascade(self):
        from manager import migrate_standard_cascade
        template, _ = self._standard_cascade_template()
        panel, store = FakePanel(template, fail_save=True), MemoryStore()
        before = copy.deepcopy(panel.template)
        with self.assertRaisesRegex(TransactionError, "migration_failed_rolled_back"):
            migrate_standard_cascade(panel, store)
        self.assertEqual(panel.template, before)
        self.assertIsNone(store.value)

    def test_migration_refusal_does_not_change_standard_cascade(self):
        from manager import inspect_standard_cascade, migrate_standard_cascade
        template, _ = self._standard_cascade_template()
        panel, store = FakePanel(template), MemoryStore()
        before = copy.deepcopy(panel.template)
        preview = inspect_standard_cascade(panel, store)
        self.assertEqual(preview["state"], "available")
        # Declining means the caller does not invoke migrate_standard_cascade.
        self.assertEqual(panel.template, before)
        self.assertNotIn("panel/api/xray/update", [call[0] for call in panel.calls])
        with self.assertRaisesRegex(TransactionError, "standard_cascade_not_available"):
            migrate_standard_cascade(FakePanel(), MemoryStore())


    def test_migration_builds_exact_selector_fallback_and_owned_routing(self):
        from manager import migrate_standard_cascade
        template, original = self._standard_cascade_template()
        panel, store = FakePanel(template), MemoryStore()
        result = migrate_standard_cascade(panel, store)
        tags = [item["tag"] for item in panel.template["outbounds"]]
        self.assertEqual(tags.count("mx-exit-1"), 1)
        self.assertEqual(tags.count("blocked"), 1)
        self.assertNotIn("cascade-exit", tags)
        self.assertEqual(len(panel.template["routing"]["balancers"]), 1)
        balancer = panel.template["routing"]["balancers"][0]
        self.assertEqual(balancer["tag"], "mx-balancer")
        self.assertEqual(balancer["selector"], ["mx-exit-"])
        self.assertEqual(balancer["fallbackTag"], "blocked")
        self.assertEqual(panel.template["observatory"]["subjectSelector"], ["mx-exit-"])
        owned = [rule for rule in panel.template["routing"]["rules"]
                 if rule.get("comment") in RULE_COMMENTS]
        self.assertEqual([rule["comment"] for rule in owned], list(RULE_COMMENTS))
        self.assertEqual(owned[-1].get("balancerTag"), "mx-balancer")
        self.assertFalse(any(rule.get("comment", "").startswith("CASCADE")
                             for rule in panel.template["routing"]["rules"]))
        adopted = next(item for item in panel.template["outbounds"] if item["tag"] == result["tag"])
        expected = copy.deepcopy(original)
        expected["tag"] = "mx-exit-1"
        self.assertEqual(adopted, expected)
        self.assertEqual(store.value["exits"][0]["tag"], "mx-exit-1")

    def test_migration_health_failure_rolls_back_xray_and_manifest(self):
        from manager import migrate_standard_cascade
        template, _ = self._standard_cascade_template()
        panel, store = FakePanel(template), MemoryStore()
        before = copy.deepcopy(panel.template)
        with self.assertRaisesRegex(TransactionError, "health_check_failed"):
            migrate_standard_cascade(panel, store, health_check=lambda *_: False)
        self.assertEqual(panel.template, before)
        self.assertIsNone(store.value)

    def test_repeated_migration_is_refused_without_second_write(self):
        from manager import migrate_standard_cascade
        template, _ = self._standard_cascade_template()
        panel, store = FakePanel(template), MemoryStore()
        migrate_standard_cascade(panel, store)
        writes_before = sum(path == "panel/api/xray/update" for path, _ in panel.calls)
        with self.assertRaisesRegex(TransactionError, "multi_exit_artifacts_present"):
            migrate_standard_cascade(panel, store)
        writes_after = sum(path == "panel/api/xray/update" for path, _ in panel.calls)
        self.assertEqual(writes_after, writes_before)
