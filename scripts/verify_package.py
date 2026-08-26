#!/usr/bin/env python3
"""Read-only source-package verification for developer-org-plugin."""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

sys.dont_write_bytecode = True

import yaml

PLUGIN_ID = "developer-org-plugin"
VERSION = "0.1.1"


def _load_module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ValueError("module_unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(name, None)
    return module


def _native_manifest(root: Path) -> None:
    manifest = yaml.safe_load((root / "plugin.yaml").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("invalid_native_manifest")
    if manifest.get("name") != PLUGIN_ID or manifest.get("version") != VERSION:
        raise ValueError("native_identity_mismatch")
    if manifest.get("manifest_version") != 1:
        raise ValueError("installer_manifest_generation_mismatch")
    if manifest.get("provides_tools") != [] or manifest.get("provides_hooks") != []:
        raise ValueError("unexpected_agent_capability")
    if manifest.get("config_schema", {}).get("pack_path", {}).get("type") != "str":
        raise ValueError("pack_setting_missing")
    for requirement in manifest.get("python_dependencies", []):
        if not isinstance(requirement, str) or "<" not in requirement:
            raise ValueError("dependency_without_upper_bound")


def _dashboard_manifest(root: Path) -> None:
    manifest = json.loads((root / "dashboard" / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("name") != PLUGIN_ID or manifest.get("version") != VERSION:
        raise ValueError("dashboard_identity_mismatch")
    if manifest.get("entry") != f"dist/index.js?v={VERSION}":
        raise ValueError("dashboard_entry_version_mismatch")
    if manifest.get("css") != f"dist/style.css?v={VERSION}":
        raise ValueError("dashboard_css_version_mismatch")


def _node_check(path: Path) -> None:
    completed = subprocess.run(
        ["node", "--check", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise ValueError("javascript_syntax_error")


def _demo_pack(root: Path) -> None:
    loader = _load_module(
        root / "dashboard" / "pack_loader.py",
        "developer_org_plugin_verify_pack_loader",
    )
    pack = loader.load_organization_pack(root / "demo-pack")
    if pack.get("id") != "demo-engineering" or pack.get("counts") != {
        "sections": 3,
        "roles": 7,
    }:
        raise ValueError("demo_pack_round_trip_failed")


def _schemas(root: Path) -> None:
    schema_root = root / "schema"
    pack = json.loads(
        (schema_root / "organization-pack-v1.schema.json").read_text(encoding="utf-8")
    )
    chart = json.loads(
        (schema_root / "organization-chart-v1.schema.json").read_text(encoding="utf-8")
    )
    if pack.get("properties", {}).get("schema_version", {}).get("const") != "1.0.0":
        raise ValueError("pack_schema_identity_mismatch")
    if chart.get("required") != ["lead", "sections"]:
        raise ValueError("org_chart_schema_identity_mismatch")
    if not isinstance(chart.get("$defs", {}).get("role"), dict):
        raise ValueError("org_chart_role_schema_missing")


def _selected_pack(root: Path, pack_path: Path) -> dict[str, Any]:
    loader = _load_module(
        root / "dashboard" / "pack_loader.py",
        "developer_org_plugin_verify_selected_pack_loader",
    )
    try:
        pack = loader.load_organization_pack(pack_path)
    except loader.PackValidationError as exc:
        return {
            "status": "failed",
            "code": exc.code,
            "message": str(exc),
        }
    except Exception:
        return {
            "status": "failed",
            "code": "selected_pack_verification_failed",
            "message": "Selected organisation pack could not be verified.",
        }
    return {
        "status": "passed",
        "schema_version": pack["schema_version"],
        "id": pack["id"],
        "label": pack["label"],
        "counts": pack["counts"],
    }


def _source_hygiene(root: Path) -> None:
    forbidden = tuple(
        value.casefold()
        for value in (
            "kin" + "ni",
            "noble" + "pro",
            "/" + "Users" + "/",
            "/" + "home" + "/",
            "raw_" + "transcript",
            "prompt_" + "text",
            "conversation_" + "history",
            "user_" + "message",
            "assistant_" + "response",
        )
    )
    suffixes = {
        ".css",
        ".js",
        ".json",
        ".md",
        ".py",
        ".svg",
        ".toml",
        ".txt",
        ".yaml",
        ".yml",
    }
    ignored_parts = {".git", ".pytest_cache", ".venv", "__pycache__"}
    for path in root.rglob("*"):
        if (
            not path.is_file()
            or path.suffix.lower() not in suffixes
            or ignored_parts.intersection(path.parts)
        ):
            continue
        text = path.read_text(encoding="utf-8", errors="replace").casefold()
        if any(term in text for term in forbidden):
            raise ValueError("forbidden_literal")
        if re.search(r"(?:sk|ghp|glpat)-[a-z0-9_-]{16,}", text, re.IGNORECASE):
            raise ValueError("secret_like_literal")


def _operations_guidance(root: Path) -> None:
    text = (root / "docs" / "operations.md").read_text(encoding="utf-8")
    required = (
        "scripts/verify_package.py --json",
        "hermes plugins doctor . --ci",
        "--ref <full-commit-sha> --no-enable",
        "--force --ref <new-full-commit-sha> --no-enable",
        "hermes plugins disable developer-org-plugin",
        "hermes plugins remove developer-org-plugin",
    )
    if any(value not in text for value in required):
        raise ValueError("operations_guidance_incomplete")
    lifecycle = text.casefold()
    lifecycle_required = (
        "python api routes are mounted only at gateway/dashboard startup",
        "backend api routes",
        "desktop contribution remains a separate opt-in choice",
    )
    if (
        any(value not in lifecycle for value in lifecycle_required)
        or lifecycle.count("restart the hermes gateway/dashboard") < 2
    ):
        raise ValueError("operations_lifecycle_incomplete")


def verify(root: Path) -> tuple[bool, dict[str, str]]:
    checks: dict[str, Callable[[], None]] = {
        "native_manifest": lambda: _native_manifest(root),
        "dashboard_manifest": lambda: _dashboard_manifest(root),
        "demo_pack": lambda: _demo_pack(root),
        "dashboard_syntax": lambda: _node_check(root / "dashboard" / "dist" / "index.js"),
        "desktop_syntax": lambda: _node_check(root / "desktop" / "plugin.js"),
        "schemas": lambda: _schemas(root),
        "source_hygiene": lambda: _source_hygiene(root),
        "operations_guidance": lambda: _operations_guidance(root),
    }
    results: dict[str, str] = {}
    ok = True
    for name, check in checks.items():
        try:
            check()
        except Exception:
            ok = False
            results[name] = "failed"
        else:
            results[name] = "passed"
    return ok, dict(sorted(results.items()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--pack-path", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = args.root.expanduser().resolve()
    ok, checks = verify(root)
    report: dict[str, Any] = {
        "ok": ok,
        "plugin_id": PLUGIN_ID,
        "version": VERSION,
        "checks": checks,
    }
    if args.pack_path is not None:
        report["selected_pack"] = _selected_pack(root, args.pack_path)
        if report["selected_pack"]["status"] != "passed":
            report["ok"] = False
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        print(f"{PLUGIN_ID} {VERSION}: {'passed' if ok else 'failed'}")
        for name, status in checks.items():
            print(f"  {name}: {status}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
