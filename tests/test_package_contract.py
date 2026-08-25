from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.1.0"

REQUIRED_FILES = (
    ".gitignore",
    "LICENSE",
    "README.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "pyproject.toml",
    "plugin.yaml",
    "__init__.py",
    "schema/organization-pack-v1.schema.json",
    "dashboard/manifest.json",
    "dashboard/pack_loader.py",
    "dashboard/plugin_api.py",
    "dashboard/telemetry.py",
    "dashboard/dist/index.js",
    "dashboard/dist/style.css",
    "desktop/plugin.js",
    "demo-pack/pack.yaml",
    "demo-pack/org-chart.yaml",
    "demo-pack/role-mappings.yaml",
    "demo-pack/theme.yaml",
    "demo-pack/links.yaml",
    "docs/operations.md",
)


def read_required(relative: str) -> str:
    path = REPO_ROOT / relative
    assert path.is_file(), f"required production file is missing: {relative}"
    return path.read_text(encoding="utf-8")


def test_required_generic_plugin_tree_exists():
    missing = [relative for relative in REQUIRED_FILES if not (REPO_ROOT / relative).is_file()]

    assert missing == []


def test_version_is_consistent_across_manifests_metadata_and_cache_keys():
    import tomllib

    plugin_manifest = yaml.safe_load(read_required("plugin.yaml"))
    dashboard_manifest = json.loads(read_required("dashboard/manifest.json"))
    project = tomllib.loads(read_required("pyproject.toml"))["project"]
    package_init = read_required("__init__.py")
    desktop = read_required("desktop/plugin.js")

    assert plugin_manifest["name"] == "developer-org-plugin"
    assert plugin_manifest["version"] == VERSION
    assert plugin_manifest["kind"] == "standalone"
    assert plugin_manifest["provides_tools"] == []
    assert plugin_manifest["provides_hooks"] == []
    assert plugin_manifest["config_schema"]["pack_path"]["type"] == "str"
    assert project["version"] == VERSION
    assert dashboard_manifest["name"] == "developer-org-plugin"
    assert dashboard_manifest["version"] == VERSION
    assert dashboard_manifest["entry"] == f"dist/index.js?v={VERSION}"
    assert dashboard_manifest["css"] == f"dist/style.css?v={VERSION}"
    assert f'__version__ = "{VERSION}"' in package_init
    assert f'const VERSION = "{VERSION}"' in desktop


def test_public_repository_metadata_and_documentation_contract():
    import tomllib

    project = tomllib.loads(read_required("pyproject.toml"))["project"]
    readme = read_required("README.md")
    operations = read_required("docs/operations.md")
    repository_url = "https://github.com/stefanpieter/developer-org-plugin"
    required_urls = {
        "Repository": repository_url,
        "Issues": f"{repository_url}/issues",
    }
    required_headings = {
        "## Purpose and audience",
        "## Capabilities",
        "## Non-goals",
        "## Quick start",
        "## Pack configuration",
        "## Safety and privacy",
        "## Further documentation",
    }
    readme_headings = {line for line in readme.splitlines() if line.startswith("## ")}
    public_entry_point_errors = {
        "missing_urls": {
            name: url
            for name, url in required_urls.items()
            if project.get("urls", {}).get(name) != url
        },
        "missing_headings": sorted(required_headings - readme_headings),
    }

    assert public_entry_point_errors == {"missing_urls": {}, "missing_headings": []}

    install_command = (
        "hermes plugins install stefanpieter/developer-org-plugin "
        "--ref <full-commit-sha> --no-enable"
    )
    upgrade_command = (
        "hermes plugins install stefanpieter/developer-org-plugin "
        "--force --ref <new-full-commit-sha> --no-enable"
    )

    assert readme.count(install_command) == 1
    assert "docs/operations.md" in readme
    assert upgrade_command not in readme
    assert "hermes plugins remove developer-org-plugin" not in readme
    assert install_command in operations
    assert upgrade_command in operations
    assert "hermes plugins remove developer-org-plugin" in operations
    assert "<owner>/<repository>" not in readme
    assert "<owner>/<repository>" not in operations


def test_manifest_generation_is_accepted_by_current_installer_contract():
    from hermes_cli import plugins_cmd

    manifest = yaml.safe_load(read_required("plugin.yaml"))
    installer_ceiling = plugins_cmd._SUPPORTED_MANIFEST_VERSION

    assert manifest["manifest_version"] <= installer_ceiling, (
        f"candidate manifest_version={manifest['manifest_version']} exceeds "
        f"current CLI ceiling={installer_ceiling}"
    )


def test_dashboard_registers_with_host_sdk_and_plain_javascript():
    source = read_required("dashboard/dist/index.js")

    assert "window.__HERMES_PLUGIN_SDK__" in source
    assert "window.__HERMES_PLUGINS__" in source
    assert re.search(r'\.register\(\s*["\']developer-org-plugin["\']', source)
    assert "from \"react\"" not in source
    assert "from 'react'" not in source
    checked = subprocess.run(
        ["node", "--check", str(REPO_ROOT / "dashboard" / "dist" / "index.js")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert checked.returncode == 0, checked.stderr


def test_desktop_is_opt_in_and_uses_only_permitted_import_specifiers():
    source = read_required("desktop/plugin.js")
    specifiers = re.findall(r"\bfrom\s+['\"]([^'\"]+)['\"]", source)

    assert set(specifiers) <= {
        "@hermes/plugin-sdk",
        "react",
        "react/jsx-runtime",
    }
    assert "@hermes/plugin-sdk" in specifiers
    assert "react/jsx-runtime" in specifiers
    assert re.search(r"\bid:\s*['\"]developer-org-plugin['\"]", source)
    assert re.search(r"\bdefaultEnabled:\s*false\b", source)
    assert "ROUTES_AREA" in source
    assert "SIDEBAR_NAV_AREA" in source
    assert "ctx.rest(" in source
    checked = subprocess.run(
        ["node", "--check", str(REPO_ROOT / "desktop" / "plugin.js")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert checked.returncode == 0, checked.stderr


def test_distributable_source_has_no_customer_or_private_runtime_literals():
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
    suffixes = {".css", ".js", ".json", ".md", ".py", ".svg", ".toml", ".txt", ".yaml", ".yml"}
    violations: list[str] = []

    for path in sorted(REPO_ROOT.rglob("*")):
        if not path.is_file() or ".git" in path.parts or path.suffix.lower() not in suffixes:
            continue
        text = path.read_text(encoding="utf-8", errors="replace").casefold()
        hits = [term for term in forbidden if term in text]
        if hits:
            violations.append(f"{path.relative_to(REPO_ROOT)}: {hits}")

    assert violations == []
