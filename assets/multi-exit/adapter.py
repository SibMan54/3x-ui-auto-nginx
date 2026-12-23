"""Secure CLI adapter for the Multi-Exit transaction manager.

Credentials and imported VLESS links are read only from NUL-delimited stdin.
No secret is accepted as a command-line argument or written to the manifest.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlencode

# The installer stages this module set in a private, root-owned directory and
# invokes it with -I. Add only this exact sibling directory for local imports.
MODULE_DIR = str(Path(__file__).resolve().parent)
if MODULE_DIR not in sys.path:
    sys.path.insert(0, MODULE_DIR)

from config import MANIFEST_PATH
from manager import (
    add_exit_auto, disable_multi_exit, inspect_active, inspect_standard_cascade,
    migrate_standard_cascade, read_template, remove_exit, set_observatory_settings, set_strategy, TransactionError,
)
from outbound import build_outbound, manifest_metadata
from health import check_all_exits


class AdapterError(RuntimeError):
    """Fixed, non-secret adapter failure."""


class Panel:
    """Authenticated local 3X-UI API client; all session files live in 0700 tmpdir."""

    def __init__(self, base: str, username: str, password: str, directory: str,
                 *, resolve_host: str, timeout: int = 20):
        if not username or not password:
            raise AdapterError("credentials_missing")
        self.base = base.rstrip("/") + "/"
        self.directory = Path(directory)
        self.timeout = timeout
        self.cookie = self.directory / "cookies"
        self.headers = self.directory / "csrf-header"
        self.cookie.touch(mode=0o600, exist_ok=True)
        self.headers.touch(mode=0o600, exist_ok=True)
        os.chmod(self.cookie, 0o600)
        os.chmod(self.headers, 0o600)
        self.resolve = ["--resolve", f"{resolve_host}:443:127.0.0.1"]
        self.token = None
        self.token = self.request("csrf-token")["obj"]
        self.request("login", {"username": username, "password": password}, form=True)
        self.token = self.request("csrf-token")["obj"]

    def request(self, path, data=None, *, method=None, form=False, timeout=None):
        if not isinstance(path, str) or path.startswith("/") or ".." in path.split("/"):
            raise AdapterError("panel_path_invalid")
        limit = min(int(timeout or self.timeout), 60)
        argv = [
            "curl", "-q", "--fail", "--silent", "--show-error", "--noproxy", "*",
            "--connect-timeout", "5", "--max-time", str(limit),
            *self.resolve, "--cookie", str(self.cookie), "--cookie-jar", str(self.cookie),
        ]
        if method:
            argv += ["--request", method]
        if self.token:
            self.headers.write_text("X-CSRF-Token: " + str(self.token) + "\n", encoding="utf-8")
            os.chmod(self.headers, 0o600)
            argv += ["--header", "@" + str(self.headers)]
        body = None
        if data is not None:
            argv += [
                "--header", "Content-Type: " + (
                    "application/x-www-form-urlencoded" if form else "application/json"
                ),
                "--data-binary", "@-",
            ]
            body = (urlencode(data) if form else json.dumps(data, separators=(",", ":"))).encode()
        argv.append(self.base + path)
        try:
            result = subprocess.run(
                argv, input=body, capture_output=True, timeout=limit + 5, check=False
            )
            if result.returncode:
                raise AdapterError("panel_request_failed")
            value = json.loads(result.stdout)
        except (OSError, subprocess.SubprocessError, ValueError, UnicodeError):
            raise AdapterError("panel_response_invalid") from None
        if not isinstance(value, dict) or value.get("success") is not True:
            raise AdapterError("panel_rejected_request")
        return value


class Store:
    """Root-owned, symlink-resistant, atomic JSON manifest store."""

    def __init__(self, path=MANIFEST_PATH, *, expected_uid=0, expected_gid=0):
        self.path = Path(path)
        self.directory = self.path.parent
        self.expected_uid = expected_uid
        self.expected_gid = expected_gid

    def _secure_directory(self, create=False):
        if create:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            st = self.directory.lstat()
        except FileNotFoundError:
            if not create:
                return False
            raise AdapterError("manifest_directory_unavailable") from None
        except OSError:
            raise AdapterError("manifest_directory_unavailable") from None
        if (self.directory.is_symlink() or not self.directory.is_dir()
                or st.st_uid != self.expected_uid or st.st_mode & 0o022):
            raise AdapterError("manifest_directory_unsafe")
        return True

    def _secure_target(self):
        try:
            st = self.path.lstat()
        except FileNotFoundError:
            return False
        except OSError:
            raise AdapterError("manifest_target_unavailable") from None
        if (self.path.is_symlink() or not self.path.is_file()
                or st.st_uid != self.expected_uid or st.st_mode & 0o077):
            raise AdapterError("manifest_target_unsafe")
        return True

    def read(self):
        if not self._secure_directory():
            return None
        if not self._secure_target():
            return None
        try:
            raw = self.path.read_text(encoding="utf-8")
            value = json.loads(raw)
        except (OSError, UnicodeError, ValueError):
            raise AdapterError("manifest_invalid") from None
        if not isinstance(value, dict):
            raise AdapterError("manifest_invalid")
        return value

    def write(self, serialized):
        self._secure_directory(create=True)
        self._secure_target()
        try:
            value = json.loads(serialized)
            from config import validate_manifest
            validate_manifest(value)
        except Exception:
            raise AdapterError("manifest_invalid") from None
        fd, temporary = tempfile.mkstemp(prefix=".multi-exit-", dir=str(self.directory))
        try:
            os.fchmod(fd, 0o600)
            os.fchown(fd, self.expected_uid, self.expected_gid)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(value, stream, ensure_ascii=False, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            if self._secure_target():
                pass
            os.replace(temporary, self.path)
            os.chown(self.path, self.expected_uid, self.expected_gid)
            os.chmod(self.path, 0o600)
            directory_fd = os.open(self.directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass

    def delete(self):
        self._secure_directory()
        if self._secure_target():
            self.path.unlink()


def _health(panel, manifest):
    # Removing the final exit is healthy only when the committed target is empty.
    if not any(item.get("enabled") is True for item in manifest.get("exits", [])):
        return manifest.get("enabled") is False
    template, _ = read_template(panel)
    result = check_all_exits(panel, template, manifest)
    return result["checked"] == result["healthy"] and result["checked"] > 0


def _read_stdin(expected):
    raw = sys.stdin.buffer.read(16384)
    if not raw.endswith(b"\0"):
        raise AdapterError("stdin_payload_invalid")
    parts = raw[:-1].split(b"\0")
    if len(parts) != expected or any(not part for part in parts):
        raise AdapterError("stdin_payload_invalid")
    try:
        values = [part.decode("utf-8") for part in parts]
    except UnicodeError:
        raise AdapterError("stdin_payload_invalid") from None
    return values


def _parser():
    parser = argparse.ArgumentParser(prog="multi-exit")
    parser.add_argument("command", choices=(
        "status", "exits", "preview-migration", "migrate", "add", "remove", "strategy", "observatory", "disable", "health"
    ))
    parser.add_argument("domain", help=argparse.SUPPRESS)
    parser.add_argument("base_path", help=argparse.SUPPRESS)
    parser.add_argument("--id", dest="exit_id")
    parser.add_argument("--label")
    parser.add_argument("--strategy")
    parser.add_argument("--probe-url")
    parser.add_argument("--probe-interval")
    parser.add_argument("--probe-timeout")
    return parser


def execute(args, panel, store, stdin_values=()):
    if args.command == "status":
        return inspect_active(panel, store)
    if args.command == "exits":
        # Listing is read-only. Do not block it merely because the full Xray
        # configuration has a conflict: the user needs the exit IDs to inspect
        # and attempt a safe, individually validated removal.
        status = inspect_active(panel, store)
        return {
            "state": status.get("state"),
            "conflicts": status.get("config", {}).get("conflicts", []),
            "exits": status.get("exits", []),
        }
    if args.command == "preview-migration":
        return inspect_standard_cascade(panel, store)
    if args.command == "migrate":
        return migrate_standard_cascade(panel, store, health_check=_health)
    if args.command == "add":
        link = stdin_values[0]
        if args.exit_id:
            raise AdapterError("add_arguments_invalid")
        return add_exit_auto(
            panel, store, link, args.label or "",
            build_outbound, manifest_metadata, health_check=_health,
        )
    if args.command == "remove":
        if not args.exit_id:
            raise AdapterError("remove_arguments_invalid")
        return remove_exit(panel, store, args.exit_id, health_check=_health)
    if args.command == "strategy":
        if not args.strategy:
            raise AdapterError("strategy_arguments_invalid")
        return set_strategy(panel, store, args.strategy, health_check=_health)
    if args.command == "observatory":
        settings = {
            "probe_url": args.probe_url,
            "probe_interval": args.probe_interval,
            "probe_timeout": args.probe_timeout,
        }
        if any(not value for value in settings.values()):
            raise AdapterError("observatory_arguments_invalid")
        return set_observatory_settings(panel, store, settings, health_check=_health)
    if args.command == "disable":
        return disable_multi_exit(panel, store)
    if args.command == "health":
        template, _ = read_template(panel)
        status = inspect_active(panel, store)
        if status["state"] != "active":
            raise AdapterError("multi_exit_not_active")
        return check_all_exits(panel, template, store.read())
    raise AdapterError("command_invalid")


def main(argv=None):
    args = _parser().parse_args(argv)
    username = password = None
    try:
        if args.command == "add":
            username, password, link = _read_stdin(3)
            stdin_values = (link,)
        else:
            username, password = _read_stdin(2)
            stdin_values = ()
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", args.domain):
            raise AdapterError("panel_domain_invalid")
        if args.base_path and (
            args.base_path.startswith("/") or ".." in args.base_path.split("/")
            or not re.fullmatch(r"[A-Za-z0-9._/-]{0,256}", args.base_path)
        ):
            raise AdapterError("panel_path_invalid")
        base = f"https://{args.domain}/"
        if args.base_path:
            base += args.base_path.strip("/") + "/"
        with tempfile.TemporaryDirectory(prefix="multi-exit-session-", dir="/run") as session:
            os.chmod(session, 0o700)
            panel = Panel(base, username, password, session, resolve_host=args.domain)
            result = execute(args, panel, Store(), stdin_values)
        print(json.dumps({"ok": True, "result": result}, ensure_ascii=False, separators=(",", ":")))
        return 0
    except Exception as error:
        # Exception messages are deliberately discarded: no URI, password or token leaks.
        # Only expose fixed machine-readable error codes. Never forward arbitrary
        # exception text from HTTP clients, parsers, or imported connection data.
        code = str(error) if isinstance(error, AdapterError) else "operation_failed"
        if isinstance(error, TransactionError) and re.fullmatch(r"[a-z0-9_,-]{1,96}", str(error)):
            code = str(error)
        if not re.fullmatch(r"[a-z0-9_,-]{1,96}", code):
            code = "operation_failed"
        print(json.dumps({"ok": False, "error": code}, separators=(",", ":")))
        return 1
    finally:
        username = password = None


if __name__ == "__main__":
    sys.exit(main())
