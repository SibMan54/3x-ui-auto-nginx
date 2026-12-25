"""Tests for Xray Observatory probe configuration."""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assets" / "multi-exit"))
from config import empty_manifest
from observatory import build_observatory, validate_observatory, DEFAULT_PROBE_URL


class MultiExitObservatory(unittest.TestCase):
    def test_default_probe_uses_gstatic_generate_204(self):
        manifest = empty_manifest()
        self.assertEqual(manifest["observatory"]["probe_url"], "https://www.gstatic.com/generate_204")
        result = build_observatory(manifest["observatory"])
        self.assertEqual(result, {
            "subjectSelector": ["mx-exit-"],
            "probeUrl": "https://www.gstatic.com/generate_204",
            "probeInterval": "1m",
            "enableConcurrency": True,
        })

    def test_custom_probe_url_is_preserved(self):
        settings = {"probe_url": "https://example.net/generate_204",
                    "probe_interval": "45s", "probe_timeout": "5s"}
        self.assertEqual(build_observatory(settings)["probeUrl"], settings["probe_url"])

    def test_rejects_non_https_or_credentials_in_probe_url(self):
        for url in ("http://example.net/generate_204",
                    "https://user:pass@example.net/generate_204", "not-a-url"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                build_observatory({"probe_url": url, "probe_interval": "1m"})

    def test_validator_detects_probe_or_selector_drift(self):
        manifest = empty_manifest()
        config = build_observatory(manifest["observatory"])
        self.assertTrue(validate_observatory(config, manifest["observatory"]))
        altered = copy.deepcopy(config)
        altered["subjectSelector"] = [""]
        with self.assertRaisesRegex(ValueError, "observatory_selector_invalid"):
            validate_observatory(altered, manifest["observatory"])
