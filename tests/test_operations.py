from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
VERIFIER = REPO_ROOT / "scripts" / "verify_package.py"


def test_package_verifier_is_local_json_and_does_not_mutate_hermes_home(tmp_path: Path):
    hermes_home = tmp_path / "isolated-home"
    hermes_home.mkdir()
    marker = hermes_home / "marker.txt"
    marker.write_text("unchanged\n", encoding="utf-8")
    before = {
        path.relative_to(hermes_home).as_posix(): path.read_bytes()
        for path in hermes_home.rglob("*")
        if path.is_file()
    }
    environment = os.environ.copy()
    environment["HERMES_HOME"] = str(hermes_home)

    completed = subprocess.run(
        [sys.executable, str(VERIFIER), "--root", str(REPO_ROOT), "--json"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr or completed.stdout
    report = json.loads(completed.stdout)
    assert report == {
        "ok": True,
        "plugin_id": "developer-org-plugin",
        "version": "0.1.0",
        "checks": {
            "dashboard_manifest": "passed",
            "dashboard_syntax": "passed",
            "demo_pack": "passed",
            "desktop_syntax": "passed",
            "native_manifest": "passed",
            "operations_guidance": "passed",
            "source_hygiene": "passed",
        },
    }
    after = {
        path.relative_to(hermes_home).as_posix(): path.read_bytes()
        for path in hermes_home.rglob("*")
        if path.is_file()
    }
    assert after == before
    assert str(REPO_ROOT) not in completed.stdout
    assert str(hermes_home) not in completed.stdout


def test_operations_explains_backend_restart_boundary():
    operations = (REPO_ROOT / "docs" / "operations.md").read_text(
        encoding="utf-8"
    ).casefold()

    assert "python api routes are mounted only at gateway/dashboard startup" in operations
    assert operations.count("restart the hermes gateway/dashboard") >= 2
    assert "backend api routes" in operations
    assert "desktop contribution remains a separate opt-in choice" in operations
