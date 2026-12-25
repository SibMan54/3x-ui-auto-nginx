#!/usr/bin/env python3
"""Run deterministic unit tests against the exact Xray-core bundled by 3x-ui."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from release_contract import baseline


def main():
    version = baseline()["xray"]
    tag = "v" + version
    git = shutil.which("git")
    go = shutil.which("go")
    if not git or not go:
        raise SystemExit("git and Go are required for isolated Xray strategy tests")

    with tempfile.TemporaryDirectory(prefix="xray-strategy-") as directory:
        source = Path(directory) / "xray-core"
        subprocess.run(
            [git, "clone", "--quiet", "--depth", "1", "--branch", tag,
             "https://github.com/XTLS/Xray-core.git", str(source)],
            check=True, timeout=300,
        )
        target = source / "app" / "router" / "multi_exit_strategy_test.go"
        shutil.copyfile(ROOT / "tests" / "xray_router_strategy_test.go", target)
        print(f"Testing Xray-core {tag} in isolated source checkout", flush=True)
        subprocess.run(
            [go, "test", "./app/router", "-run", "^TestMultiExit", "-count=1", "-v"],
            cwd=source, check=True, timeout=900,
        )


if __name__ == "__main__":
    main()
