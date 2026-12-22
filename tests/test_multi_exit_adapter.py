"""Security and contract tests for the Multi-Exit CLI adapter."""
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assets" / "multi-exit"))

from adapter import AdapterError, Panel, Store, _read_stdin, _parser
from config import empty_manifest


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        os.chmod(self.root, 0o700)
        self.path = self.root / "multi-exit.json"
        self.store = Store(self.path, expected_uid=os.geteuid(), expected_gid=os.getegid())

    def tearDown(self):
        self.temp.cleanup()

    def test_missing_manifest_is_empty(self):
        self.assertIsNone(self.store.read())

    def test_atomic_write_read_and_delete(self):
        manifest = empty_manifest()
        self.store.write(json.dumps(manifest))
        self.assertEqual(self.store.read(), manifest)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(self.path.stat().st_uid, os.geteuid())
        self.store.delete()
        self.assertIsNone(self.store.read())

    def test_rejects_invalid_manifest_without_creating_target(self):
        with self.assertRaisesRegex(AdapterError, "manifest_invalid"):
            self.store.write(json.dumps({"link": "vless://secret"}))
        self.assertFalse(self.path.exists())

    def test_rejects_symlink_target(self):
        outside = self.root / "outside"
        outside.write_text("{}")
        self.path.symlink_to(outside)
        with self.assertRaisesRegex(AdapterError, "manifest_target_unsafe"):
            self.store.read()
        self.assertEqual(outside.read_text(), "{}")

    def test_rejects_group_or_world_accessible_target(self):
        self.store.write(json.dumps(empty_manifest()))
        self.path.chmod(0o640)
        with self.assertRaisesRegex(AdapterError, "manifest_target_unsafe"):
            self.store.read()

    def test_rejects_writable_manifest_directory(self):
        self.root.chmod(0o770)
        with self.assertRaisesRegex(AdapterError, "manifest_directory_unsafe"):
            self.store.read()

    def test_rejects_symlink_manifest_directory(self):
        real = self.root / "real"
        real.mkdir(mode=0o700)
        alias = self.root / "alias"
        alias.symlink_to(real, target_is_directory=True)
        store = Store(alias / "manifest.json", expected_uid=os.geteuid(), expected_gid=os.getegid())
        with self.assertRaisesRegex(AdapterError, "manifest_directory_unsafe"):
            store.read()


class StdinTests(unittest.TestCase):
    def test_reads_exact_nul_delimited_fields(self):
        stream = io.BytesIO(b"user\0password\0vless://secret\0")
        with mock.patch("sys.stdin") as stdin:
            stdin.buffer = stream
            self.assertEqual(_read_stdin(3), ["user", "password", "vless://secret"])

    def test_rejects_missing_or_empty_fields(self):
        for payload in (b"user\0password", b"user\0\0", b"user\0password\0extra\0"):
            with self.subTest(payload=payload):
                with mock.patch("sys.stdin") as stdin:
                    stdin.buffer = io.BytesIO(payload)
                    with self.assertRaisesRegex(AdapterError, "stdin_payload_invalid"):
                        _read_stdin(2)

    def test_rejects_oversized_payload(self):
        with mock.patch("sys.stdin") as stdin:
            stdin.buffer = io.BytesIO(b"x" * 17000)
            with self.assertRaisesRegex(AdapterError, "stdin_payload_invalid"):
                _read_stdin(2)


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.calls = []

    def tearDown(self):
        self.temp.cleanup()

    @mock.patch("adapter.subprocess.run")
    def test_login_and_csrf_use_private_files_and_stdin_body(self, run):
        run.side_effect = [
            mock.Mock(returncode=0, stdout=b'{"success":true,"obj":"csrf-one"}'),
            mock.Mock(returncode=0, stdout=b'{"success":true,"obj":true}'),
            mock.Mock(returncode=0, stdout=b'{"success":true,"obj":"csrf-two"}'),
        ]
        panel = Panel("https://panel.example/base/", "admin", "secret", str(self.root),
                      resolve_host="panel.example")
        self.assertEqual(panel.token, "csrf-two")
        self.assertEqual(stat.S_IMODE(panel.cookie.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(panel.headers.stat().st_mode), 0o600)
        login_call = run.call_args_list[1]
        argv = login_call.args[0]
        self.assertNotIn("secret", argv)
        self.assertEqual(login_call.kwargs["input"], b'username=admin&password=secret')
        self.assertIn("https://panel.example/base/login", argv)

    @mock.patch("adapter.subprocess.run")
    def test_rejects_non_success_panel_response(self, run):
        run.return_value = mock.Mock(returncode=0, stdout=b'{"success":false}')
        panel = Panel.__new__(Panel)
        panel.base = "https://panel.example/"
        panel.directory = self.root
        panel.timeout = 10
        panel.cookie = self.root / "cookies"
        panel.headers = self.root / "headers"
        panel.cookie.touch()
        panel.headers.touch()
        panel.resolve = ["--resolve", "panel.example:443:127.0.0.1"]
        panel.token = None
        with self.assertRaisesRegex(AdapterError, "panel_rejected_request"):
            panel.request("status")

    def test_rejects_path_traversal_before_network(self):
        panel = Panel.__new__(Panel)
        panel.base = "https://panel.example/"
        panel.timeout = 10
        panel.token = None
        with mock.patch("adapter.subprocess.run") as run:
            with self.assertRaisesRegex(AdapterError, "panel_path_invalid"):
                panel.request("../etc/passwd")
            run.assert_not_called()


class IsolatedModeTests(unittest.TestCase):
    def test_adapter_imports_and_parses_help_under_python_isolated_mode(self):
        script = ROOT / "assets" / "multi-exit" / "adapter.py"
        result = subprocess.run(
            [sys.executable, "-I", str(script), "--help"],
            capture_output=True, text=True, timeout=10, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("status", result.stdout)
        self.assertIn("observatory", result.stdout)


class ParserTests(unittest.TestCase):
    def test_secret_values_are_not_cli_options(self):
        parser = _parser()
        args = parser.parse_args(["add", "panel.example", "subpath",
                                  "--id", "exit-a", "--label", "Exit A"])
        self.assertEqual(args.command, "add")
        self.assertFalse(hasattr(args, "password"))
        self.assertFalse(hasattr(args, "link"))

    def test_rejects_unknown_commands(self):
        with self.assertRaises(SystemExit):
            _parser().parse_args(["provision", "panel.example", ""])



class ShellFlowRegressionTests(unittest.TestCase):
    def test_add_flow_has_one_mutation_path_and_no_legacy_menu_item(self):
        source = (ROOT / "x-ui-latest.sh").read_text(encoding="utf-8")
        start = source.index("multi_exit_action() (")
        end = source.index("\\nmulti_exit_menu() {", start)
        action = source[start:end]
        self.assertEqual(action.count('multi_exit_tool "$command"'), 2)
        self.assertIn("multi_exit_tool preview-migration", action)
        self.assertNotIn("multi_exit_tool migrate", action)
        self.assertNotIn("preview-migration) command=", action)
        self.assertIn("printf '%s\\\\0%s\\\\0'", action)
        menu_start = source.index("multi_exit_menu() {")
        menu_end = source.index("\\ncascade_credentials() {", menu_start)
        menu = source[menu_start:menu_end]
        self.assertNotIn("8. Convert standard Cascade", menu)
        self.assertNotIn("8. Преобразовать стандартный Cascade", menu)
        self.assertNotIn("multi_exit_action preview-migration", menu)


if __name__ == "__main__":
    unittest.main()
