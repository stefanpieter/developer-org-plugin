from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import yaml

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
        "version": "0.1.1",
        "checks": {
            "dashboard_manifest": "passed",
            "dashboard_syntax": "passed",
            "demo_pack": "passed",
            "desktop_syntax": "passed",
            "native_manifest": "passed",
            "operations_guidance": "passed",
            "schemas": "passed",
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


def test_package_verifier_ignores_repository_local_virtual_environment(
    tmp_path: Path,
):
    generated_package = (
        tmp_path / ".venv" / "lib" / "python3.11" / "site-packages" / "generated.py"
    )
    generated_package.parent.mkdir(parents=True)
    generated_package.write_text(
        'machine_path = "/' + 'Users/private/generated-environment"\n',
        encoding="utf-8",
    )

    completed = subprocess.run(
        [sys.executable, str(VERIFIER), "--root", str(tmp_path), "--json"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    report = json.loads(completed.stdout)
    assert report["checks"]["source_hygiene"] == "passed"


def test_package_verifier_reports_sanitised_selected_pack_success(tmp_path: Path):
    completed = subprocess.run(
        [
            sys.executable,
            str(VERIFIER),
            "--root",
            str(REPO_ROOT),
            "--pack-path",
            str(REPO_ROOT / "demo-pack"),
            "--json",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr or completed.stdout
    report = json.loads(completed.stdout)
    assert report["selected_pack"] == {
        "status": "passed",
        "schema_version": "1.0.0",
        "id": "demo-engineering",
        "label": "Demo Engineering",
        "counts": {"sections": 3, "roles": 7},
    }
    assert str(REPO_ROOT) not in completed.stdout


def test_package_verifier_rejects_duplicate_runtime_allowed_execution_modes(
    tmp_path: Path,
):
    selected_pack = tmp_path / "private-duplicate-mode-pack"
    shutil.copytree(REPO_ROOT / "demo-pack", selected_pack)
    chart_path = selected_pack / "org-chart.yaml"
    chart = yaml.safe_load(chart_path.read_text(encoding="utf-8"))
    chart["lead"]["runtime_policy"]["allowed_execution_modes"] = [
        "standalone_fresh_session",
        "standalone_fresh_session",
    ]
    chart_path.write_text(yaml.safe_dump(chart, sort_keys=False), encoding="utf-8")

    completed = subprocess.run(
        [
            sys.executable,
            str(VERIFIER),
            "--root",
            str(REPO_ROOT),
            "--pack-path",
            str(selected_pack),
            "--json",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 1
    report = json.loads(completed.stdout)
    assert report["ok"] is False
    assert report["selected_pack"] == {
        "status": "failed",
        "code": "invalid_org_chart",
        "message": "Organisation chart data is invalid.",
    }
    assert completed.stderr == ""
    assert str(selected_pack) not in completed.stdout


def test_package_verifier_accepts_selected_pack_through_symlinked_ancestor(
    tmp_path: Path,
):
    physical_parent = tmp_path / "physical-parent"
    physical_parent.mkdir()
    selected_pack = physical_parent / "demo-pack"
    shutil.copytree(REPO_ROOT / "demo-pack", selected_pack)
    alias_parent = tmp_path / "alias-parent"
    alias_parent.symlink_to(physical_parent, target_is_directory=True)
    configured = alias_parent / selected_pack.name

    completed = subprocess.run(
        [
            sys.executable,
            str(VERIFIER),
            "--root",
            str(REPO_ROOT),
            "--pack-path",
            str(configured),
            "--json",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr or completed.stdout
    report = json.loads(completed.stdout)
    assert report["selected_pack"] == {
        "status": "passed",
        "schema_version": "1.0.0",
        "id": "demo-engineering",
        "label": "Demo Engineering",
        "counts": {"sections": 3, "roles": 7},
    }
    assert completed.stderr == ""
    assert str(configured) not in completed.stdout
    assert str(selected_pack) not in completed.stdout


@pytest.mark.skipif(
    sys.platform != "darwin" or not Path("/tmp").is_symlink(),
    reason="requires the normal macOS /tmp ancestor alias",
)
def test_package_verifier_accepts_macos_tmp_alias_for_selected_pack():
    with tempfile.TemporaryDirectory(
        prefix="developer-org-plugin-selected-pack-", dir="/tmp"
    ) as temporary_directory:
        temporary_root = Path(temporary_directory)
        selected_pack = temporary_root / "demo-pack"
        shutil.copytree(REPO_ROOT / "demo-pack", selected_pack)
        physical_pack = selected_pack.resolve(strict=True)

        assert selected_pack != physical_pack

        completed = subprocess.run(
            [
                sys.executable,
                str(VERIFIER),
                "--root",
                str(REPO_ROOT),
                "--pack-path",
                str(selected_pack),
                "--json",
            ],
            cwd=temporary_root,
            capture_output=True,
            text=True,
            check=False,
        )

    assert completed.returncode == 0, completed.stderr or completed.stdout
    report = json.loads(completed.stdout)
    assert report["selected_pack"] == {
        "status": "passed",
        "schema_version": "1.0.0",
        "id": "demo-engineering",
        "label": "Demo Engineering",
        "counts": {"sections": 3, "roles": 7},
    }
    assert completed.stderr == ""
    assert str(selected_pack) not in completed.stdout
    assert str(physical_pack) not in completed.stdout


def test_package_verifier_reports_public_selected_pack_failure_without_path(
    tmp_path: Path,
):
    missing_pack = tmp_path / "private-pack-path-sentinel"
    completed = subprocess.run(
        [
            sys.executable,
            str(VERIFIER),
            "--root",
            str(REPO_ROOT),
            "--pack-path",
            str(missing_pack),
            "--json",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 1
    report = json.loads(completed.stdout)
    assert report["ok"] is False
    assert report["selected_pack"] == {
        "status": "failed",
        "code": "pack_not_found",
        "message": "Organisation pack is unavailable.",
    }
    assert completed.stderr == ""
    assert str(missing_pack) not in completed.stdout


def test_package_verifier_sanitises_unexpected_selected_pack_failure(
    tmp_path: Path,
):
    selected_pack = (tmp_path / "private-pack-path-sentinel").resolve()
    selected_pack.mkdir()
    selected_pack.joinpath("pack.yaml").write_text(
        "a: " + "[" * 2000 + "0" + "]" * 2000,
        encoding="utf-8",
    )

    completed = subprocess.run(
        [
            sys.executable,
            str(VERIFIER),
            "--root",
            str(REPO_ROOT),
            "--pack-path",
            str(selected_pack),
            "--json",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 1
    report = json.loads(completed.stdout)
    assert report["ok"] is False
    assert report["selected_pack"] == {
        "status": "failed",
        "code": "selected_pack_verification_failed",
        "message": "Selected organisation pack could not be verified.",
    }
    assert completed.stderr == ""
    assert len(completed.stdout.encode("utf-8")) < 2_048
    assert str(selected_pack) not in completed.stdout
    assert str(REPO_ROOT) not in completed.stdout


def test_operations_explains_backend_restart_boundary():
    operations = (REPO_ROOT / "docs" / "operations.md").read_text(
        encoding="utf-8"
    ).casefold()

    assert "python api routes are mounted only at gateway/dashboard startup" in operations
    assert operations.count("restart the hermes gateway/dashboard") >= 2
    assert "backend api routes" in operations
    assert "desktop contribution remains a separate opt-in choice" in operations


def test_operations_gives_ordered_validate_configure_enable_confirm_restart_flow():
    operations = (REPO_ROOT / "docs" / "operations.md").read_text(
        encoding="utf-8"
    )
    ordered_steps = (
        "python3 scripts/verify_package.py --pack-path "
        "/absolute/path/to/organisation-pack --json",
        "plugins.entries.developer-org-plugin.settings.pack_path",
        "hermes plugins enable developer-org-plugin --no-allow-tool-override",
        "hermes plugins list --enabled --json",
        "restart the Hermes gateway/dashboard",
    )

    positions = [operations.index(step) for step in ordered_steps]
    assert positions == sorted(positions)
    for success_field in (
        '"status": "passed"',
        '"schema_version": "1.0.0"',
        '"id": "demo-engineering"',
        '"label": "Demo Engineering"',
        '"counts": {"roles": 7, "sections": 3}',
    ):
        assert success_field in operations


def test_operations_discloses_selected_pack_success_privacy_boundary():
    operations = (REPO_ROOT / "docs" / "operations.md").read_text(
        encoding="utf-8"
    )
    selected_pack_guidance = operations.split(
        "A successful `selected_pack` field", 1
    )[1].split("3. Set `plugins.entries", 1)[0]

    assert "omits local paths and pack file contents" in selected_pack_guidance
    assert (
        "includes the organisation-controlled `id` and `label`"
        in selected_pack_guidance
    )
    assert (
        "Operators must redact `id` and `label` before sharing"
        in selected_pack_guidance
    )


def test_operations_documents_runtime_policy_validation_boundaries():
    operations = " ".join(
        (REPO_ROOT / "docs" / "operations.md").read_text(encoding="utf-8").split()
    )

    assert (
        "`context_length_policy` and `context_policy` are validated and preserved "
        "independently"
    ) in operations
    assert (
        "Duplicate `allowed_execution_modes` entries fail selected-pack verification."
        in operations
    )


def test_operations_names_the_separate_desktop_opt_in_path():
    operations = (REPO_ROOT / "docs" / "operations.md").read_text(
        encoding="utf-8"
    )

    backend_restart = operations.index("Restart the Hermes gateway/dashboard")
    desktop_path = operations.index("Hermes Desktop Settings → Plugins")
    desktop_name = operations.index("`Developer Organisation`", desktop_path)
    assert backend_restart < desktop_path < desktop_name


def test_operations_maps_every_public_pack_error_to_an_action():
    operations = (REPO_ROOT / "docs" / "operations.md").read_text(
        encoding="utf-8"
    )
    troubleshooting = operations.split("## Troubleshooting safely", 1)[1]
    error_codes = (
        "pack_path_not_configured",
        "unsafe_pack_path",
        "pack_not_found",
        "unsafe_pack_file",
        "invalid_pack_file",
        "invalid_pack_metadata",
        "unsupported_schema_version",
        "incompatible_plugin_version",
        "invalid_org_chart",
        "invalid_role_mappings",
        "invalid_theme",
        "invalid_links",
        "selected_pack_verification_failed",
    )

    for code in error_codes:
        matching_rows = [
            line for line in troubleshooting.splitlines() if f"`{code}`" in line
        ]
        assert len(matching_rows) == 1, code
        cells = matching_rows[0].split("|")
        assert len(cells) >= 4 and len(cells[2].strip()) >= 20, code
