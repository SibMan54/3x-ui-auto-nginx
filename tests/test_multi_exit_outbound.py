"""VLESS REALITY parser and outbound builder tests."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assets" / "multi-exit"))
from outbound import OutboundError, build_outbound, manifest_metadata, parse_vless_link

LINK = ("vless://123e4567-e89b-12d3-a456-426614174000@exit.example.net:443"
        "?encryption=none&security=reality&sni=www.example.com&fp=chrome"
        "&pbk=PUBLIC_KEY&sid=abcd&type=tcp&flow=xtls-rprx-vision#NL")


class VlessOutboundTests(unittest.TestCase):
    def test_parse_link_into_connection_parameters(self):
        value = parse_vless_link(LINK)
        self.assertEqual(value["address"], "exit.example.net")
        self.assertEqual(value["port"], 443)
        self.assertEqual(value["id"], "123e4567-e89b-12d3-a456-426614174000")
        self.assertEqual(value["realitySettings"]["serverName"], "www.example.com")
        self.assertEqual(value["realitySettings"]["publicKey"], "PUBLIC_KEY")

    def test_build_panel_compatible_outbound(self):
        value = build_outbound(LINK, "nl-1")
        self.assertEqual(value["tag"], "mx-exit-nl-1")
        self.assertEqual(value["protocol"], "vless")
        self.assertEqual(value["settings"]["flow"], "xtls-rprx-vision")
        self.assertEqual(value["streamSettings"]["network"], "tcp")
        self.assertEqual(value["streamSettings"]["security"], "reality")

    def test_optional_spiderx_is_preserved(self):
        value = parse_vless_link(LINK.replace("#NL", "&spx=%2Fedge#NL"))
        self.assertEqual(value["realitySettings"]["spiderX"], "/edge")

    def test_metadata_excludes_credentials_and_private_link(self):
        value = manifest_metadata(LINK, "nl-1", "Netherlands")
        self.assertEqual(value["host"], "exit.example.net")
        self.assertEqual(value["transport"], "vless-reality-tcp-vision")
        self.assertNotIn("id", value.keys() - {"id"})
        self.assertNotIn("PUBLIC_KEY", repr(value))
        self.assertNotIn("123e4567-e89b-12d3-a456-426614174000", repr(value))
        self.assertNotIn("vless://", repr(value))

    def test_rejects_wrong_scheme_and_invalid_uuid(self):
        for link, code in ((LINK.replace("vless://", "vmess://"), "wrong_scheme"),
                           (LINK.replace("123e4567-e89b-12d3-a456-426614174000", "not-a-uuid"), "invalid_uuid")):
            with self.subTest(code=code), self.assertRaisesRegex(OutboundError, code):
                parse_vless_link(link)

    def test_rejects_missing_or_duplicate_required_parameters(self):
        cases = (
            (LINK.replace("&flow=xtls-rprx-vision", ""), "invalid_flow"),
            (LINK.replace("&security=reality", "&security=none"), "invalid_security"),
            (LINK.split("#", 1)[0] + "&sni=second.example#NL", "invalid_sni"),
            (LINK.replace("&pbk=PUBLIC_KEY", ""), "invalid_pbk"),
            (LINK.replace("&sid=abcd", ""), "invalid_sid"),
        )
        for link, code in cases:
            with self.subTest(code=code), self.assertRaisesRegex(OutboundError, code):
                parse_vless_link(link)

    def test_rejects_invalid_port_password_and_bad_exit_id(self):
        cases = (
            (LINK.replace(":443?", ":99999?"), "invalid_port"),
            (LINK.replace("@exit.example.net", ":password@exit.example.net"), "userinfo_invalid"),
        )
        for link, code in cases:
            with self.subTest(code=code), self.assertRaisesRegex(OutboundError, code):
                parse_vless_link(link)
        with self.assertRaisesRegex(OutboundError, "exit_id_invalid"):
            build_outbound(LINK, "../foreign")

    def test_errors_never_echo_imported_link(self):
        with self.assertRaises(OutboundError) as caught:
            parse_vless_link(LINK.replace("security=reality", "security=broken"))
        self.assertNotIn(LINK, str(caught.exception))
