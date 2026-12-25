# /// script
# requires-python = ">=3.11"
# dependencies = ["ruff", "mypy", "pydantic", "tenacity", "json-repair"]
# ///
"""Run every check CI runs, in one command, before a push.

    uv run scripts/check.py        # uv installs the tools listed above, nothing to set up
    python scripts/check.py        # inside a venv with the [dev] extras

Runs all of them even when one fails, then names the failures. Exits 1 when any failed.
Keep CHECKS in step with .github/workflows/tests.yml.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKS = {
    "ruff": ["ruff", "check", "."],
    "mypy": ["mypy", "scripts", "learn_video"],
    "compile": ["compileall", "-q", "learn_video", "scripts"],
    "tests": ["unittest", "discover", "-s", "learn_video/tests", "-t", "."],
}


def main() -> int:
    failed = []
    for name, args in CHECKS.items():
        print(f"== {name}", flush=True)
        if subprocess.run([sys.executable, "-m", *args], cwd=ROOT).returncode != 0:
            failed.append(name)
    print(f"FAILED: {', '.join(failed)}" if failed else f"all {len(CHECKS)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
