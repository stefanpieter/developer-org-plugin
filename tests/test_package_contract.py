from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import yaml

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 compatibility
    import tomli as tomllib  # type: ignore[import-not-found]

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.1.1"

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
    "schema/organization-chart-v1.schema.json",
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


def test_org_chart_schema_documents_bounded_optional_rich_contract():
    schema = json.loads(read_required("schema/organization-chart-v1.schema.json"))
    properties = schema["properties"]
    role = schema["$defs"]["role"]
    detail_list = schema["$defs"]["detail_list"]
    runtime_policy = schema["$defs"]["runtime_policy"]

    assert schema["required"] == ["lead", "sections"]
    assert properties["sections"]["maxItems"] == 256
    assert properties["workflow_steps"]["maxItems"] == 32
    assert properties["verification_levels"]["maxItems"] == 16
    assert properties["invoke_matrix"]["maxItems"] == 128
    assert properties["role_aliases"]["maxItems"] == 128
    assert properties["proposed_capabilities"]["maxItems"] == 128
    assert role["required"] == ["id", "label", "title", "summary"]
    assert detail_list["maxItems"] == 64
    for detail_key in ("responsibilities", "tool_focus", "invoke_for"):
        assert role["properties"][detail_key] == {"$ref": "#/$defs/detail_list"}
    for context_key in ("context_length_policy", "context_policy"):
        assert runtime_policy["properties"][context_key] == {
            "type": "string",
            "minLength": 1,
            "maxLength": 256,
        }
    assert runtime_policy["properties"]["allowed_execution_modes"]["maxItems"] == 16
    for camel_case in ("reportsTo", "toolFocus", "invokeFor", "runtimePolicy"):
        assert camel_case not in role["properties"]


def test_repository_local_virtual_environment_is_ignored_only_at_root():
    root_environment = subprocess.run(
        ["git", "check-ignore", "--quiet", "--", ".venv/pyvenv.cfg"],
        cwd=REPO_ROOT,
        check=False,
    )
    nested_environment = subprocess.run(
        ["git", "check-ignore", "--quiet", "--", "nested/.venv/pyvenv.cfg"],
        cwd=REPO_ROOT,
        check=False,
    )

    assert root_environment.returncode == 0
    assert nested_environment.returncode == 1


def test_version_is_consistent_across_manifests_metadata_and_cache_keys():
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


def test_test_extra_declares_bounded_suite_dependencies():
    project = tomllib.loads(read_required("pyproject.toml"))["project"]

    assert project["optional-dependencies"]["test"] == [
        "fastapi>=0.133.1,<0.134",
        "httpx>=0.28.1,<0.29",
        "httpx2>=2.7,<2.8",
        "pytest>=8,<9",
        "starlette>=1.3.1,<1.4",
        "tomli>=2.0.1,<3.0; python_version < '3.11'",
    ]


def test_public_verification_bootstraps_an_isolated_test_environment():
    commands = (
        "python3 -m venv .venv",
        ". .venv/bin/activate",
        "python3 -m pip install -e '.[test]'",
        "python3 scripts/verify_package.py --json",
        "python3 -m pytest -q",
    )

    for relative in ("README.md", "docs/operations.md"):
        document = read_required(relative)
        positions = [document.index(command) for command in commands]
        assert positions == sorted(positions), relative


def test_readme_discloses_supported_platform_boundary():
    readme = " ".join(read_required("README.md").split())

    assert "macOS and Linux" in readme
    assert "POSIX filesystem" in readme
    assert "no-follow and directory-descriptor support" in readme
    assert "Windows is unsupported in 0.1.1" in readme


def test_readme_pack_example_changes_settings_only():
    pack_section = read_required("README.md").split("## Pack configuration", 1)[1]
    snippet = pack_section.split("```yaml", 1)[1].split("```", 1)[0]

    assert yaml.safe_load(snippet) == {
        "plugins": {
            "entries": {
                "developer-org-plugin": {
                    "settings": {"pack_path": "/path/to/organisation-pack"}
                }
            }
        }
    }


def test_readme_documents_minimal_and_optional_rich_pack_contract():
    readme = read_required("README.md")
    assert "schema/organization-chart-v1.schema.json" in readme
    rich = readme.split("### Optional rich organisation fields", 1)[1].split(
        "## Safety and privacy", 1
    )[0]

    assert "Minimal packs remain valid" in rich
    assert "snake_case" in rich
    assert "camelCase keys are ignored" in rich
    for field in (
        "overview",
        "workflow_steps",
        "verification_levels",
        "invoke_matrix",
        "role_aliases",
        "proposed_capabilities",
        "position",
        "model",
        "mission",
        "reports_to",
        "activation",
        "responsibilities",
        "tool_focus",
        "invoke_for",
        "runtime_policy",
    ):
        assert f"`{field}`" in rich
    for declared_limit in ("32 workflow", "16 verification", "128 invoke", "64 items"):
        assert declared_limit in rich


def test_readme_distinguishes_runtime_context_policies_and_mode_uniqueness():
    readme = read_required("README.md")
    rich = readme.split("### Optional rich organisation fields", 1)[1].split(
        "## Safety and privacy", 1
    )[0]

    assert "`context_length_policy` selects the context-window length" in rich
    assert "`context_policy` defines which context content may be supplied" in rich
    assert "The two context fields are independent" in rich
    assert "`allowed_execution_modes` entries must be unique" in rich


def test_public_privacy_docs_disclose_sources_and_response_categories():
    required_disclosures = (
        "Hermes `state.db`",
        "standalone role-run manifests",
        "Codex session JSONL files",
        "delegation counts, mapped-role session and token totals",
        "standalone run counts plus bounded per-run statuses and timestamps",
        "quota model, plan type, observation time and rate-limit windows",
    )

    for relative in ("README.md", "SECURITY.md"):
        document = " ".join(read_required(relative).split())
        for disclosure in required_disclosures:
            assert disclosure in document, f"{relative}: {disclosure}"


def test_public_privacy_docs_disclose_parsing_boundary_and_quota_default():
    required_disclosures = (
        "Records are parsed locally",
        "prompts, message bodies and transcripts are not returned",
        "Quota scanning is on by default for bundled dashboard and Desktop summary requests",
        "Direct API callers can set `include_quota=false`",
    )

    for relative in ("README.md", "SECURITY.md"):
        document = " ".join(read_required(relative).split())
        for disclosure in required_disclosures:
            assert disclosure in document, f"{relative}: {disclosure}"


def test_security_names_conditional_private_vulnerability_route():
    security = " ".join(read_required("SECURITY.md").split())

    assert (
        "https://github.com/stefanpieter/developer-org-plugin/security/advisories/new"
        in security
    )
    assert (
        "must enable GitHub private vulnerability reporting before PR handoff"
        in security
    )
    assert "This route is not live before repository creation" in security


def test_public_repository_metadata_and_documentation_contract():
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


def test_manifest_is_accepted_by_installed_hermes_plugin_doctor():
    checked = subprocess.run(
        ["hermes", "plugins", "doctor", ".", "--ci"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert checked.returncode == 0, checked.stdout + checked.stderr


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
    ignored_parts = {".git", ".venv"}
    violations: list[str] = []

    for path in sorted(REPO_ROOT.rglob("*")):
        if (
            not path.is_file()
            or ignored_parts.intersection(path.parts)
            or path.suffix.lower() not in suffixes
        ):
            continue
        text = path.read_text(encoding="utf-8", errors="replace").casefold()
        hits = [term for term in forbidden if term in text]
        if hits:
            violations.append(f"{path.relative_to(REPO_ROOT)}: {hits}")

    assert violations == []
