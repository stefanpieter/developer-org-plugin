from __future__ import annotations

import importlib.util
import json
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_JS = REPO_ROOT / "dashboard" / "dist" / "index.js"
DASHBOARD_CSS = REPO_ROOT / "dashboard" / "dist" / "style.css"
DESKTOP_JS = REPO_ROOT / "desktop" / "plugin.js"
TELEMETRY_PY = REPO_ROOT / "dashboard" / "telemetry.py"


def _load_telemetry():
    module_name = "developer_org_plugin_ui_telemetry_test"
    spec = importlib.util.spec_from_file_location(module_name, TELEMETRY_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _make_ui_session_db(path: Path, *, populated: bool) -> None:
    with sqlite3.connect(path) as connection:
        connection.executescript(
            """
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY,
                model_config TEXT,
                parent_session_id TEXT,
                started_at REAL NOT NULL,
                ended_at REAL,
                input_tokens INTEGER DEFAULT 0,
                output_tokens INTEGER DEFAULT 0,
                cache_read_tokens INTEGER DEFAULT 0,
                cache_write_tokens INTEGER DEFAULT 0,
                reasoning_tokens INTEGER DEFAULT 0
            );
            CREATE TABLE messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT,
                tool_calls TEXT,
                timestamp REAL NOT NULL
            );
            """
        )
        if not populated:
            return
        observed_at = time.time()
        for index in range(2):
            connection.execute(
                """
                INSERT INTO sessions
                  (id, model_config, parent_session_id, started_at, ended_at,
                   input_tokens, output_tokens)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"private-child-{index}",
                    json.dumps({"delegated_role": "Developer"}),
                    "private-parent",
                    observed_at + index,
                    None,
                    index + 1,
                    index + 1,
                ),
            )
            connection.execute(
                """
                INSERT INTO messages
                  (session_id, role, content, tool_calls, timestamp)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    f"private-parent-{index}",
                    "assistant",
                    "private transcript body",
                    json.dumps([{"function": {"name": "delegate_task"}}]),
                    observed_at + index,
                ),
            )


def _real_backend_ui_summaries(tmp_path: Path) -> dict[str, dict]:
    telemetry = _load_telemetry()
    role_mappings = {"Developer": "application-developer"}

    empty_db = tmp_path / "empty-state.db"
    _make_ui_session_db(empty_db, populated=False)
    empty_delegates = telemetry.collect_delegate_metrics(
        db_path=empty_db,
        role_mappings=role_mappings,
        days=17,
    )
    empty_runs = tmp_path / "empty-runs"
    empty_runs.mkdir()
    empty_standalone = telemetry.read_standalone_run_summary(
        runs_root=empty_runs,
        role_mappings=role_mappings,
    )
    empty_codex = tmp_path / "empty-codex"
    (empty_codex / "sessions").mkdir(parents=True)
    empty_quota = telemetry.read_codex_quota_snapshot(codex_home=empty_codex)

    capped_db = tmp_path / "capped-state.db"
    _make_ui_session_db(capped_db, populated=True)
    setattr(telemetry, "_MAX_DELEGATE_MESSAGE_ROWS", 1)
    setattr(telemetry, "_MAX_DELEGATE_ROWS", 1)
    capped_delegates = telemetry.collect_delegate_metrics(
        db_path=capped_db,
        role_mappings=role_mappings,
        days=17,
    )
    capped_codex = tmp_path / "capped-codex"
    (capped_codex / "sessions").mkdir(parents=True)
    quota_records = [
        {
            "type": "token_count",
            "payload": {
                "rate_limits": {
                    "model": f"model-{suffix}",
                    "primary": {"used_percent": 1},
                }
            },
        }
        for suffix in ("a", "b")
    ]
    (capped_codex / "sessions" / "quota.jsonl").write_text(
        "\n".join(json.dumps(record) for record in quota_records),
        encoding="utf-8",
    )
    setattr(telemetry, "_MAX_QUOTA_MODELS", 1)
    capped_quota = telemetry.read_codex_quota_snapshot(codex_home=capped_codex)

    unavailable_delegates = telemetry.collect_delegate_metrics(
        db_path=tmp_path / "missing-state.db",
        role_mappings=role_mappings,
        days=17,
    )
    unavailable_standalone = telemetry.read_standalone_run_summary(
        runs_root=tmp_path / "missing-runs",
        role_mappings=role_mappings,
    )
    unavailable_quota = telemetry.read_codex_quota_snapshot(
        codex_home=tmp_path / "missing-codex"
    )

    pack = {
        "assets": {},
        "organization": {
            "lead": {"id": "lead", "label": "Lead"},
            "sections": [
                {
                    "roles": [
                        {"id": "application-developer", "label": "Developer"}
                    ]
                }
            ],
        },
    }
    return {
        "empty": {
            "pack": pack,
            "telemetry": {
                "delegates": empty_delegates,
                "standalone_runs": empty_standalone,
                "codex_quota": empty_quota,
            },
        },
        "capped": {
            "pack": pack,
            "telemetry": {
                "delegates": capped_delegates,
                "standalone_runs": empty_standalone,
                "codex_quota": capped_quota,
            },
        },
        "unavailable": {
            "pack": pack,
            "telemetry": {
                "delegates": unavailable_delegates,
                "standalone_runs": unavailable_standalone,
                "codex_quota": unavailable_quota,
            },
        },
    }


def _render_dashboard_telemetry(summaries: dict[str, dict]) -> dict[str, str]:
    source = DASHBOARD_JS.read_text(encoding="utf-8")
    telemetry = re.search(
        r"  function list\(value\) \{.*?(?=  function fetchHeaderAsset)",
        source,
        flags=re.DOTALL,
    )
    assert telemetry is not None, "dashboard telemetry renderer is not independently testable"
    script = "\n".join(
        [
            "function h(type, props, ...children) {",
            "  const projected = Object.assign({}, props || {});",
            "  if (children.length) projected.children = children;",
            "  return typeof type === 'function'",
            "    ? type(projected)",
            "    : { type, props: projected, children };",
            "}",
            "function text(node) {",
            "  if (node === null || node === undefined || node === false) return [];",
            "  if (Array.isArray(node)) return node.flatMap(text);",
            "  if (typeof node === 'object') return text(node.children);",
            "  return [String(node)];",
            "}",
            telemetry.group(0),
            f"const summaries = {json.dumps(summaries)};",
            "const rendered = {};",
            "for (const [name, summary] of Object.entries(summaries)) {",
            "  rendered[name] = text(TelemetryPanel({ summary })).join(' | ');",
            "}",
            "process.stdout.write(JSON.stringify(rendered));",
        ]
    )
    completed = subprocess.run(
        ["node", "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


def _render_desktop_telemetry(summaries: dict[str, dict]) -> dict[str, str]:
    source = DESKTOP_JS.read_text(encoding="utf-8")
    telemetry = re.search(
        r"^function list\(value\) \{.*?(?=^function OrganisationPage)",
        source,
        flags=re.MULTILINE | re.DOTALL,
    )
    assert telemetry is not None, "Desktop telemetry renderer is not independently testable"
    script = "\n".join(
        [
            "function element(type, props) {",
            "  const projected = props || {};",
            "  return typeof type === 'function'",
            "    ? type(projected)",
            "    : { type, children: projected.children };",
            "}",
            "const jsx = element;",
            "const jsxs = element;",
            "function ScrollArea(props) { return props.children; }",
            "function text(node) {",
            "  if (node === null || node === undefined || node === false) return [];",
            "  if (Array.isArray(node)) return node.flatMap(text);",
            "  if (typeof node === 'object') return text(node.children);",
            "  return [String(node)];",
            "}",
            telemetry.group(0),
            f"const summaries = {json.dumps(summaries)};",
            "const ctx = { os: { openExternal() {} } };",
            "const rendered = {};",
            "for (const [name, data] of Object.entries(summaries)) {",
            "  rendered[name] = text(LoadedOrganisation({ ctx, data })).join(' | ');",
            "}",
            "process.stdout.write(JSON.stringify(rendered));",
        ]
    )
    completed = subprocess.run(
        ["node", "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


def test_dashboard_labels_consultant_context_policies_in_runtime_chips():
    source = DASHBOARD_JS.read_text(encoding="utf-8")
    list_helper = re.search(
        r"^  function list\(value\) \{.*?^  \}",
        source,
        flags=re.MULTILINE | re.DOTALL,
    )
    runtime_helper = re.search(
        r"^  function runtimeChips\(policy\) \{.*?^  \}",
        source,
        flags=re.MULTILINE | re.DOTALL,
    )
    assert list_helper is not None and runtime_helper is not None
    script = "\n".join(
        [
            list_helper.group(0),
            runtime_helper.group(0),
            "const consultant = { runtime_policy: {",
            '  default_execution_mode: "standalone_fresh_session",',
            '  worktree_strategy: "read_only_preferred",',
            '  context_length_policy: "max_supported",',
            '  context_policy: "low_context_problem_statement_only",',
            '  allowed_execution_modes: ["standalone_fresh_session"],',
            "  side_effects_allowed: false,",
            "} };",
            "process.stdout.write(JSON.stringify(runtimeChips(consultant.runtime_policy)));",
        ]
    )

    completed = subprocess.run(
        ["node", "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        text=True,
    )

    assert json.loads(completed.stdout) == [
        "Default execution mode: standalone_fresh_session",
        "Worktree strategy: read_only_preferred",
        "Context length policy: max_supported",
        "Context policy: low_context_problem_statement_only",
        "Allowed execution mode: standalone_fresh_session",
        "Side effects allowed: no",
    ]


def test_desktop_labels_consultant_context_policies_in_runtime_chips():
    source = DESKTOP_JS.read_text(encoding="utf-8")
    list_helper = re.search(
        r"^function list\(value\) \{.*?^\}",
        source,
        flags=re.MULTILINE | re.DOTALL,
    )
    runtime_helper = re.search(
        r"^function runtimeChips\(policy\) \{.*?^\}",
        source,
        flags=re.MULTILINE | re.DOTALL,
    )
    assert list_helper is not None and runtime_helper is not None
    script = "\n".join(
        [
            list_helper.group(0),
            runtime_helper.group(0),
            "const consultant = { runtime_policy: {",
            '  default_execution_mode: "standalone_fresh_session",',
            '  worktree_strategy: "read_only_preferred",',
            '  context_length_policy: "max_supported",',
            '  context_policy: "low_context_problem_statement_only",',
            '  allowed_execution_modes: ["standalone_fresh_session"],',
            "  side_effects_allowed: false,",
            "} };",
            "process.stdout.write(JSON.stringify(runtimeChips(consultant.runtime_policy)));",
        ]
    )

    completed = subprocess.run(
        ["node", "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        text=True,
    )

    assert json.loads(completed.stdout) == [
        "Default execution mode: standalone_fresh_session",
        "Worktree strategy: read_only_preferred",
        "Context length policy: max_supported",
        "Context policy: low_context_problem_statement_only",
        "Allowed execution mode: standalone_fresh_session",
        "Side effects allowed: no",
    ]


def test_dashboard_renders_rich_hierarchy_and_accessible_section_disclosure():
    source = DASHBOARD_JS.read_text(encoding="utf-8")
    css = DASHBOARD_CSS.read_text(encoding="utf-8")
    renderers = re.search(
        r"  function list\(value\) \{.*?(?=  function fetchHeaderAsset)",
        source,
        flags=re.DOTALL,
    )
    assert renderers is not None
    assert "function OrganisationView" in renderers.group(0)
    rich_summary = {
        "pack": {
            "label": "Example Engineering",
            "counts": {"roles": 2, "sections": 1},
            "assets": {},
            "theme": {},
            "links": [],
            "organization": {
                "overview": {
                    "title": "Hermes agent org chart",
                    "description": "A visible operating model.",
                    "badges": ["Lead-directed", "Verification gated"],
                },
                "workflow_steps": ["Route the request", "Verify the result"],
                "verification_levels": [
                    {
                        "id": "V1",
                        "label": "Logical verification",
                        "detail": "Check implementation logic.",
                    }
                ],
                "lead": {
                    "id": "delivery-lead",
                    "label": "Delivery Lead",
                    "title": "Engineering lead",
                    "summary": "Coordinates delivery.",
                    "position": "Executive lead",
                    "model": "Host-selected model",
                    "mission": "Own delivery end to end.",
                    "reports_to": "Operator",
                    "activation": "Always active",
                    "responsibilities": ["Route work"],
                    "tool_focus": ["Planning"],
                    "invoke_for": ["Orchestration"],
                    "runtime_policy": {
                        "default_execution_mode": "persistent_role_instance",
                        "worktree_strategy": "shared",
                    },
                },
                "sections": [
                    {
                        "id": "delivery",
                        "label": "Delivery",
                        "description": "Build and verification roles.",
                        "lane": "Core execution",
                        "roles": [
                            {
                                "id": "developer",
                                "label": "Developer",
                                "title": "Implementation",
                                "summary": "Builds approved changes.",
                                "position": "Implementation specialist",
                                "model": "Pack model policy",
                                "mission": "Build the approved change.",
                                "reports_to": "Delivery Lead",
                                "activation": "After approval",
                                "responsibilities": ["Write tests"],
                                "tool_focus": ["Code"],
                                "invoke_for": ["Feature work"],
                                "runtime_policy": {
                                    "default_execution_mode": "standalone_fresh_session",
                                    "worktree_strategy": "isolated_required",
                                },
                            }
                        ],
                    }
                ],
                "role_aliases": [
                    {"role_id": "developer", "aliases": ["Builder"]}
                ],
                "proposed_capabilities": [
                    {
                        "name": "Accessibility specialist",
                        "detail": "Proposed for focused reviews.",
                    }
                ],
                "invoke_matrix": [
                    {
                        "primary_role_id": "developer",
                        "supporting_role_ids": ["delivery-lead"],
                        "trigger": "A reviewed change is ready.",
                        "verification": "Run required checks.",
                    }
                ],
            },
        },
        "telemetry": {
            "delegates": {"available": False},
            "standalone_runs": {"available": False},
            "codex_quota": {"available": False},
        },
    }
    minimal_summary = {
        "pack": {
            "label": "Minimal Team",
            "counts": {"roles": 2, "sections": 1},
            "assets": {},
            "theme": {},
            "links": [],
            "organization": {
                "lead": {
                    "id": "lead",
                    "label": "Lead",
                    "title": "Lead role",
                    "summary": "Coordinates work.",
                },
                "sections": [
                    {
                        "id": "build",
                        "label": "Build",
                        "roles": [
                            {
                                "id": "builder",
                                "label": "Builder",
                                "title": "Implementation",
                                "summary": "Builds work.",
                            }
                        ],
                    }
                ],
            },
        },
        "telemetry": rich_summary["telemetry"],
    }
    script = "\n".join(
        [
            "function h(type, props, ...children) {",
            "  const projected = Object.assign({}, props || {});",
            "  if (children.length) projected.children = children;",
            "  return typeof type === 'function'",
            "    ? type(projected)",
            "    : { type, props: projected, children };",
            "}",
            "function text(node) {",
            "  if (node === null || node === undefined || node === false) return [];",
            "  if (Array.isArray(node)) return node.flatMap(text);",
            "  if (typeof node === 'object') return text(node.children);",
            "  return [String(node)];",
            "}",
            "function find(node, predicate) {",
            "  if (Array.isArray(node)) {",
            "    for (const child of node) {",
            "      const found = find(child, predicate);",
            "      if (found) return found;",
            "    }",
            "    return null;",
            "  }",
            "  if (!node || typeof node !== 'object') return null;",
            "  if (predicate(node)) return node;",
            "  const children = Array.isArray(node.children) ? node.children : [node.children];",
            "  for (const child of children) {",
            "    const found = find(child, predicate);",
            "    if (found) return found;",
            "  }",
            "  return null;",
            "}",
            renderers.group(0),
            f"const richSummary = {json.dumps(rich_summary)};",
            f"const minimalSummary = {json.dumps(minimal_summary)};",
            "let open = true;",
            "let reloads = 0;",
            "function renderRich() {",
            "  return OrganisationView({",
            "    summary: richSummary,",
            "    openSections: { delivery: open },",
            "    onToggleSection() { open = !open; },",
            "    onReload() { reloads += 1; },",
            "    loading: false, lastCheckedAt: 1800000000000, headerAssetUrl: null,",
            "  });",
            "}",
            "const expanded = renderRich();",
            "const toggle = find(expanded, node =>",
            "  node.type === 'button' && node.props['data-section-id'] === 'delivery'",
            ");",
            "const reload = find(expanded, node =>",
            "  node.type === 'button' && text(node).join('') === 'Reload registry'",
            ");",
            "reload.props.onClick();",
            "toggle.props.onClick();",
            "const collapsed = renderRich();",
            "const collapsedToggle = find(collapsed, node =>",
            "  node.type === 'button' && node.props['data-section-id'] === 'delivery'",
            ");",
            "const minimal = OrganisationView({",
            "  summary: minimalSummary, openSections: {}, onToggleSection() {},",
            "  onReload() {}, loading: false, lastCheckedAt: null, headerAssetUrl: null,",
            "});",
            "process.stdout.write(JSON.stringify({",
            "  expanded: text(expanded).join(' | '),",
            "  collapsed: text(collapsed).join(' | '),",
            "  minimal: text(minimal).join(' | '),",
            "  expandedAria: toggle.props['aria-expanded'],",
            "  collapsedAria: collapsedToggle.props['aria-expanded'],",
            "  expandedToggle: text(toggle).join(' | '),",
            "  collapsedToggle: text(collapsedToggle).join(' | '),",
            "  toggleType: toggle.props.type, reloads,",
            "}));",
        ]
    )
    completed = subprocess.run(
        ["node", "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        text=True,
    )
    rendered = json.loads(completed.stdout)

    for marker in (
        "Hermes agent org chart",
        "01",
        "Route the request",
        "V1",
        "Logical verification",
        "Registry status",
        "Last checked",
        "Delivery Lead",
        "Executive lead",
        "Host-selected model",
        "Own delivery end to end.",
        "Core execution",
        "Build and verification roles.",
        "Implementation specialist",
        "Pack model policy",
        "Reports to",
        "After approval",
        "Core responsibilities",
        "Tool / focus lane",
        "Invoke for",
        "Runtime policy",
        "Approved role aliases & proposed capability additions",
        "Builder",
        "Accessibility specialist",
        "Invoke matrix",
        "A reviewed change is ready.",
        "Run required checks.",
    ):
        assert marker in rendered["expanded"]
    assert rendered["expandedAria"] is True
    assert rendered["collapsedAria"] is False
    assert "Collapse ↑" in rendered["expandedToggle"]
    assert "Expand ↓" in rendered["collapsedToggle"]
    assert rendered["toggleType"] == "button"
    assert rendered["reloads"] == 1
    assert "Implementation specialist" not in rendered["collapsed"]
    assert "Hermes agent org chart" in rendered["minimal"]
    assert "Lead" in rendered["minimal"]
    assert "Builder" in rendered["minimal"]
    assert "undefined" not in rendered["minimal"]
    assert "overflow-y: auto" in css
    assert "var(--color-primary)" in css


def test_dashboard_mobile_css_bounds_rich_content_to_one_column():
    css = DASHBOARD_CSS.read_text(encoding="utf-8")

    def declarations(block: str) -> dict[str, str]:
        parsed = {}
        for declaration in block.split(";"):
            if ":" not in declaration:
                continue
            name, value = declaration.split(":", 1)
            parsed[name.strip()] = value.strip()
        return parsed

    root_match = re.search(r"\.developer-org-root \{(?P<body>.*?)\n\}", css, re.DOTALL)
    assert root_match is not None
    root = declarations(root_match.group("body"))
    assert root["max-width"] == "min(90rem, 100%)"
    assert root["min-width"] == "0"
    assert root["overflow-x"] == "hidden"

    marker = "@media (max-width: 48rem) {"
    assert css.count(marker) == 1
    mobile = css.split(marker, 1)[1].rsplit("}", 1)[0]
    rules: dict[str, dict[str, str]] = {}
    for selector_list, body in re.findall(r"([^{}]+)\{([^{}]*)\}", mobile):
        rule = declarations(body)
        for selector in selector_list.split(","):
            rules[selector.strip()] = rule

    for selector in (
        ".developer-org-overview-grid",
        ".developer-org-step-grid",
        ".developer-org-verification-grid",
        ".developer-org-evidence-grid",
        ".developer-org-role-grid",
        ".developer-org-role-facts",
        ".developer-org-connector-grid",
        ".developer-org-sections",
        ".developer-org-alias-grid",
        ".developer-org-invoke-grid",
    ):
        assert rules[selector]["grid-template-columns"] == "minmax(0, 1fr)"

    for selector in (".developer-org-row", ".developer-org-status-line"):
        assert rules[selector]["align-items"] == "flex-start"
        assert rules[selector]["flex-direction"] == "column"

    for selector in (
        ".developer-org-row > *",
        ".developer-org-status-line > *",
    ):
        assert rules[selector]["min-width"] == "0"
        assert rules[selector]["overflow-wrap"] == "anywhere"

    for selector in (
        ".developer-org-row strong",
        ".developer-org-status-line strong",
    ):
        assert rules[selector]["text-align"] == "left"


def test_desktop_renders_rich_hierarchy_and_accessible_section_disclosure():
    source = DESKTOP_JS.read_text(encoding="utf-8")
    renderers = re.search(
        r"^function list\(value\) \{.*?(?=^function OrganisationPage)",
        source,
        flags=re.MULTILINE | re.DOTALL,
    )
    assert renderers is not None
    assert "function OverviewCard" in renderers.group(0)
    rich_summary = {
        "pack": {
            "label": "Example Engineering",
            "counts": {"roles": 2, "sections": 1},
            "assets": {},
            "links": [],
            "organization": {
                "overview": {
                    "title": "Hermes agent org chart",
                    "description": "A visible operating model.",
                    "badges": ["Lead-directed"],
                },
                "workflow_steps": ["Route the request"],
                "verification_levels": [
                    {
                        "id": "V1",
                        "label": "Logical verification",
                        "detail": "Check implementation logic.",
                    }
                ],
                "lead": {
                    "id": "delivery-lead",
                    "label": "Delivery Lead",
                    "title": "Engineering lead",
                    "summary": "Coordinates delivery.",
                    "position": "Executive lead",
                    "model": "Host-selected model",
                    "mission": "Own delivery end to end.",
                    "reports_to": "Operator",
                    "activation": "Always active",
                    "responsibilities": ["Route work"],
                    "tool_focus": ["Planning"],
                    "invoke_for": ["Orchestration"],
                    "runtime_policy": {
                        "default_execution_mode": "persistent_role_instance",
                        "worktree_strategy": "shared",
                    },
                },
                "sections": [
                    {
                        "id": "delivery",
                        "label": "Delivery",
                        "description": "Build and verification roles.",
                        "lane": "Core execution",
                        "roles": [
                            {
                                "id": "developer",
                                "label": "Developer",
                                "title": "Implementation",
                                "summary": "Builds approved changes.",
                                "position": "Implementation specialist",
                                "model": "Pack model policy",
                                "mission": "Build the approved change.",
                                "reports_to": "Delivery Lead",
                                "activation": "After approval",
                                "responsibilities": ["Write tests"],
                                "tool_focus": ["Code"],
                                "invoke_for": ["Feature work"],
                                "runtime_policy": {
                                    "default_execution_mode": "standalone_fresh_session",
                                    "worktree_strategy": "isolated_required",
                                },
                            }
                        ],
                    }
                ],
                "role_aliases": [
                    {"role_id": "developer", "aliases": ["Builder"]}
                ],
                "proposed_capabilities": [
                    {
                        "name": "Accessibility specialist",
                        "detail": "Proposed for focused reviews.",
                    }
                ],
                "invoke_matrix": [
                    {
                        "primary_role_id": "developer",
                        "supporting_role_ids": ["delivery-lead"],
                        "trigger": "A reviewed change is ready.",
                        "verification": "Run required checks.",
                    }
                ],
            },
        },
        "telemetry": {
            "delegates": {"available": False},
            "standalone_runs": {"available": False},
            "codex_quota": {"available": False},
        },
    }
    minimal_summary = {
        "pack": {
            "label": "Minimal Team",
            "counts": {"roles": 2, "sections": 1},
            "assets": {},
            "links": [],
            "organization": {
                "lead": {
                    "id": "lead",
                    "label": "Lead",
                    "title": "Lead role",
                    "summary": "Coordinates work.",
                },
                "sections": [
                    {
                        "id": "build",
                        "label": "Build",
                        "roles": [
                            {
                                "id": "builder",
                                "label": "Builder",
                                "title": "Implementation",
                                "summary": "Builds work.",
                            }
                        ],
                    }
                ],
            },
        },
        "telemetry": rich_summary["telemetry"],
    }
    script = "\n".join(
        [
            "function element(type, props) {",
            "  const projected = props || {};",
            "  return typeof type === 'function'",
            "    ? type(projected)",
            "    : { type, props: projected, children: projected.children };",
            "}",
            "const jsx = element;",
            "const jsxs = element;",
            "function ScrollArea(props) { return props.children; }",
            "function text(node) {",
            "  if (node === null || node === undefined || node === false) return [];",
            "  if (Array.isArray(node)) return node.flatMap(text);",
            "  if (typeof node === 'object') return text(node.children);",
            "  return [String(node)];",
            "}",
            "function find(node, predicate) {",
            "  if (Array.isArray(node)) {",
            "    for (const child of node) {",
            "      const found = find(child, predicate);",
            "      if (found) return found;",
            "    }",
            "    return null;",
            "  }",
            "  if (!node || typeof node !== 'object') return null;",
            "  if (predicate(node)) return node;",
            "  const children = Array.isArray(node.children) ? node.children : [node.children];",
            "  for (const child of children) {",
            "    const found = find(child, predicate);",
            "    if (found) return found;",
            "  }",
            "  return null;",
            "}",
            renderers.group(0),
            f"const richSummary = {json.dumps(rich_summary)};",
            f"const minimalSummary = {json.dumps(minimal_summary)};",
            "const ctx = { os: { openExternal() {} } };",
            "let open = true;",
            "let reloads = 0;",
            "function renderRich() {",
            "  return LoadedOrganisation({",
            "    ctx, data: richSummary, openSections: { delivery: open },",
            "    onToggleSection() { open = !open; },",
            "    onReload() { reloads += 1; },",
            "    loading: false, lastCheckedAt: 1800000000000,",
            "  });",
            "}",
            "const expanded = renderRich();",
            "const toggle = find(expanded, node =>",
            "  node.type === 'button' && node.props['data-section-id'] === 'delivery'",
            ");",
            "const reload = find(expanded, node =>",
            "  node.type === 'button' && text(node).join('') === 'Reload registry'",
            ");",
            "reload.props.onClick();",
            "toggle.props.onClick();",
            "const collapsed = renderRich();",
            "const collapsedToggle = find(collapsed, node =>",
            "  node.type === 'button' && node.props['data-section-id'] === 'delivery'",
            ");",
            "const minimal = LoadedOrganisation({",
            "  ctx, data: minimalSummary, openSections: {}, onToggleSection() {},",
            "  onReload() {}, loading: false, lastCheckedAt: null,",
            "});",
            "process.stdout.write(JSON.stringify({",
            "  expanded: text(expanded).join(' | '),",
            "  collapsed: text(collapsed).join(' | '),",
            "  minimal: text(minimal).join(' | '),",
            "  expandedAria: toggle.props['aria-expanded'],",
            "  collapsedAria: collapsedToggle.props['aria-expanded'],",
            "  expandedToggle: text(toggle).join(' | '),",
            "  collapsedToggle: text(collapsedToggle).join(' | '),",
            "  toggleType: toggle.props.type, reloads,",
            "}));",
        ]
    )
    completed = subprocess.run(
        ["node", "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        text=True,
    )
    rendered = json.loads(completed.stdout)

    for marker in (
        "Hermes agent org chart",
        "01",
        "Route the request",
        "V1",
        "Registry status",
        "Last checked",
        "Delivery Lead",
        "Executive lead",
        "Host-selected model",
        "Core execution",
        "Implementation specialist",
        "Pack model policy",
        "Reports to",
        "Core responsibilities",
        "Tool / focus lane",
        "Invoke for",
        "Runtime policy",
        "Approved role aliases & proposed capability additions",
        "Builder",
        "Accessibility specialist",
        "Invoke matrix",
        "A reviewed change is ready.",
    ):
        assert marker in rendered["expanded"]
    assert rendered["expandedAria"] is True
    assert rendered["collapsedAria"] is False
    assert "Collapse ↑" in rendered["expandedToggle"]
    assert "Expand ↓" in rendered["collapsedToggle"]
    assert rendered["toggleType"] == "button"
    assert rendered["reloads"] == 1
    assert "Implementation specialist" not in rendered["collapsed"]
    assert "Hermes agent org chart" in rendered["minimal"]
    assert "Lead" in rendered["minimal"]
    assert "Builder" in rendered["minimal"]
    assert "undefined" not in rendered["minimal"]
    assert "ScrollArea" in source
    assert "var(--ui-text-secondary)" in source
    assert "var(--ui-stroke-secondary)" in source


def test_dashboard_consumes_pack_and_aggregate_summary_via_host_sdk():
    source = DASHBOARD_JS.read_text(encoding="utf-8")
    css = DASHBOARD_CSS.read_text(encoding="utf-8")

    assert "SDK.fetchJSON" in source
    assert (
        '"/api/plugins/developer-org-plugin/summary?days=30&include_quota=true"'
        in source
    )
    for expression in (
        "pack.organization.lead",
        "pack.organization.sections",
        "pack.links",
        "summary.telemetry.delegates",
        "summary.telemetry.standalone_runs",
        "summary.telemetry.codex_quota",
    ):
        assert expression in source
    assert "/dashboard-plugins/" not in source
    assert "React.createElement" in source
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css)
    assert not re.search(r"\brgba?\(", css)
    assert "var(--color-card)" in css
    assert "var(--color-muted-foreground)" in css
    selectors = [
        line.strip()
        for line in css.splitlines()
        if line.strip().endswith("{") and not line.lstrip().startswith("@")
    ]
    assert selectors
    assert all(
        selector.startswith(".developer-org-")
        or selector.startswith(".developer-org-root")
        for selector in selectors
    )


def test_desktop_renders_pack_labels_and_aggregate_summary_from_scoped_rest():
    source = DESKTOP_JS.read_text(encoding="utf-8")

    assert 'ctx.rest("/summary")' in source
    for expression in (
        "pack.organization.lead",
        "pack.organization.sections",
        "pack.links",
        "data.telemetry.delegates",
        "data.telemetry.standalone_runs",
        "data.telemetry.codex_quota",
    ):
        assert expression in source
    assert "ctx.os.openExternal" in source
    assert "React.createElement" not in source
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", source)
    assert not re.search(r"\brgba?\(", source)
    assert "var(--ui-text-secondary)" in source
    assert "var(--ui-stroke-secondary)" in source


def test_dashboard_uses_pack_selected_asset_through_scoped_backend_route():
    source = DASHBOARD_JS.read_text(encoding="utf-8")
    metadata = yaml.safe_load(
        (REPO_ROOT / "demo-pack" / "pack.yaml").read_text(encoding="utf-8")
    )
    theme = yaml.safe_load(
        (REPO_ROOT / "demo-pack" / "theme.yaml").read_text(encoding="utf-8")
    )["theme"]

    assert "pack.theme.header_asset" in source
    assert "pack.assets[headerAsset]" in source
    assert (
        '"/api/plugins/developer-org-plugin/assets/" + encodeURIComponent(assetName)'
        in source
    )
    assert metadata["assets"] == {
        "diagram_mark": "assets/diagram-mark.svg"
    }
    assert theme["header_asset"] == "diagram_mark"
    assert (REPO_ROOT / "demo-pack" / metadata["assets"]["diagram_mark"]).is_file()


def test_dashboard_header_asset_uses_authenticated_base_aware_object_url_lifecycle():
    source = DASHBOARD_JS.read_text(encoding="utf-8")
    helpers = re.search(
        r"  function fetchHeaderAsset\(assetName\) \{.*?(?=  function LoadedPage)",
        source,
        flags=re.DOTALL,
    )

    assert helpers is not None, "dashboard asset has no authenticated binary helper"
    script = "\n".join(
        [
            "const requests = [];",
            "const revoked = [];",
            "let nextObjectUrl = 0;",
            "var SDK = {",
            "  authedFetch(path, options) {",
            "    requests.push({",
            '      path, url: "/dashboard/base" + path,',
            '      token: "loopback-session-token", options,',
            "    });",
            "    return Promise.resolve({",
            "      ok: true,",
            '      blob: () => Promise.resolve({ type: "image/svg+xml" }),',
            "    });",
            "  },",
            "};",
            "var URL = {",
            '  createObjectURL() { nextObjectUrl += 1; return "blob:asset-" + nextObjectUrl; },',
            "  revokeObjectURL(value) { revoked.push(value); },",
            "};",
            helpers.group(0),
            'const first = await fetchHeaderAsset("diagram mark");',
            'const second = await fetchHeaderAsset("diagram mark");',
            "revokeObjectUrl(first);",
            "revokeObjectUrl(second);",
            "process.stdout.write(JSON.stringify({ requests, first, second, revoked }));",
        ]
    )
    completed = subprocess.run(
        ["node", "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        text=True,
    )
    result = json.loads(completed.stdout)

    assert result == {
        "requests": [
            {
                "path": "/api/plugins/developer-org-plugin/assets/diagram%20mark",
                "url": (
                    "/dashboard/base/api/plugins/developer-org-plugin/assets/"
                    "diagram%20mark"
                ),
                "token": "loopback-session-token",
                "options": {"cache": "no-store"},
            },
            {
                "path": "/api/plugins/developer-org-plugin/assets/diagram%20mark",
                "url": (
                    "/dashboard/base/api/plugins/developer-org-plugin/assets/"
                    "diagram%20mark"
                ),
                "token": "loopback-session-token",
                "options": {"cache": "no-store"},
            },
        ],
        "first": "blob:asset-1",
        "second": "blob:asset-2",
        "revoked": ["blob:asset-1", "blob:asset-2"],
    }
    assert "SDK.authedFetch" in source
    assert "response.blob()" in source
    assert "URL.createObjectURL" in source
    assert "URL.revokeObjectURL" in source
    assert "src: headerAssetUrl" in source
    assert 'src: "/api/plugins/' not in source
    assert "revokeObjectUrl(objectUrl)" in source
    assert "setHeaderAssetUrl(null)" in source


def test_both_clients_count_named_asset_mapping_entries():
    dashboard = DASHBOARD_JS.read_text(encoding="utf-8")
    desktop = DESKTOP_JS.read_text(encoding="utf-8")

    assert "Object.keys(pack.assets || {}).length" in dashboard
    assert "Object.keys(pack.assets || {}).length" in desktop


def test_desktop_summary_cache_key_changes_with_active_profile():
    source = DESKTOP_JS.read_text(encoding="utf-8")
    helper = re.search(
        r"^function summaryQueryKey\(connectionIdentity, profileIdentity\) \{.*?^\}",
        source,
        flags=re.MULTILINE | re.DOTALL,
    )

    assert helper is not None, "Desktop summary key has no profile-qualified helper"
    script = "\n".join(
        [
            helper.group(0),
            "process.stdout.write(JSON.stringify([",
            '  summaryQueryKey("local", "profile-one"),',
            '  summaryQueryKey("local", "profile-two"),',
            "]));",
        ]
    )
    completed = subprocess.run(
        ["node", "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        text=True,
    )
    first, second = json.loads(completed.stdout)

    assert first == ["developer-org-plugin", "summary", "local", "profile-one"]
    assert second == ["developer-org-plugin", "summary", "local", "profile-two"]
    assert first != second
    assert "useValue(host.state.connectionId)" in source
    assert "useValue(host.state.profile)" in source
    assert "summaryQueryKey(activeConnection, activeProfile)" in source


def test_desktop_query_key_qualifies_connection_and_profile():
    source = DESKTOP_JS.read_text(encoding="utf-8")
    helper = re.search(
        r"^function summaryQueryKey\(connectionIdentity, profileIdentity\) \{.*?^\}",
        source,
        flags=re.MULTILINE | re.DOTALL,
    )

    assert helper is not None, "Desktop summary key omits the REST connection identity"
    script = "\n".join(
        [
            helper.group(0),
            'const localKey = summaryQueryKey(null, "default");',
            'const remoteKey = summaryQueryKey("remote-one", "default");',
            "const cache = new Map();",
            'cache.set(JSON.stringify(remoteKey), "remote-response");',
            'cache.set(JSON.stringify(localKey), "late-local-response");',
            "process.stdout.write(JSON.stringify({",
            "  localKey,",
            "  remoteKey,",
            "  remoteValue: cache.get(JSON.stringify(remoteKey)),",
            "  sameKey: JSON.stringify(localKey) === JSON.stringify(remoteKey),",
            "}));",
        ]
    )
    completed = subprocess.run(
        ["node", "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        text=True,
    )
    result = json.loads(completed.stdout)

    assert result == {
        "localKey": ["developer-org-plugin", "summary", "local", "default"],
        "remoteKey": [
            "developer-org-plugin",
            "summary",
            "remote-one",
            "default",
        ],
        "remoteValue": "remote-response",
        "sameKey": False,
    }
    assert "useValue(host.state.connectionId)" in source
    assert "useValue(host.state.profile)" in source
    assert "summaryQueryKey(activeConnection, activeProfile)" in source


def test_dashboard_telemetry_rendering_distinguishes_evidence_states():
    source = DASHBOARD_JS.read_text(encoding="utf-8")
    telemetry = re.search(
        r"  function list\(value\) \{.*?(?=  function fetchHeaderAsset)",
        source,
        flags=re.DOTALL,
    )

    assert telemetry is not None, "dashboard telemetry renderer is not independently testable"
    script = "\n".join(
        [
            "function h(type, props, ...children) {",
            "  const projected = Object.assign({}, props || {});",
            "  if (children.length) projected.children = children;",
            "  return typeof type === 'function'",
            "    ? type(projected)",
            "    : { type, props: projected, children };",
            "}",
            "function text(node) {",
            "  if (node === null || node === undefined || node === false) return [];",
            "  if (Array.isArray(node)) return node.flatMap(text);",
            "  if (typeof node === 'object') return text(node.children);",
            "  return [String(node)];",
            "}",
            telemetry.group(0),
            "const pack = {",
            "  assets: {},",
            "  organization: { lead: { id: 'lead', label: 'Lead' }, sections: [] },",
            "};",
            "const privateError = 'internal detail at private/runtime/state.db';",
            "function summary(kind) {",
            "  const available = kind !== 'unavailable';",
            "  const error = kind === 'measured' ? null : privateError;",
            "  return {",
            "    pack,",
            "    telemetry: {",
            "      delegates: {",
            "        available, error, window_days: 30,",
            "        delegate_calls: kind === 'partial' ? 3 : 0,",
            "        child_sessions: kind === 'partial' ? 2 : 0,",
            "        active_child_sessions: kind === 'partial' ? 1 : 0,",
            "        unmapped_child_sessions: 0,",
            "        role_sessions: kind === 'partial' ? { developer: 2 } : {},",
            "      },",
            "      standalone_runs: {",
            "        available, error,",
            "        counts: { succeeded: kind === 'partial' ? 4 : 0, failed: kind === 'partial' ? 1 : 0 },",
            "        role_runs: kind === 'partial' ? { developer: { total: 5 } } : {},",
            "      },",
            "      codex_quota: {",
            "        available, error,",
            "        models: [{",
            "          model: kind === 'unavailable' ? 'hidden-model' : kind + '-model',",
            "          primary: { remaining_percent: 0 },",
            "        }],",
            "      },",
            "    },",
            "  };",
            "}",
            "const rendered = {};",
            "for (const kind of ['measured', 'partial', 'unavailable']) {",
            "  rendered[kind] = text(TelemetryPanel({ summary: summary(kind) })).join(' | ');",
            "}",
            "process.stdout.write(JSON.stringify(rendered));",
        ]
    )
    completed = subprocess.run(
        ["node", "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        text=True,
    )
    rendered = json.loads(completed.stdout)

    assert rendered["measured"].count(
        "Measured: Bounded aggregate evidence snapshot for this source."
    ) == 3
    assert "Delegation window: 30 days." in rendered["measured"]
    assert "0 child sessions" in rendered["measured"]
    assert "0 failed" in rendered["measured"]
    assert "measured-model | 0% remaining" in rendered["measured"]
    assert "Measured: 0 delegated role sessions." in rendered["measured"]
    assert "Measured: 0 standalone role runs." in rendered["measured"]
    assert "Quota snapshot (requested by default)" in rendered["measured"]
    assert "Optional quota snapshot" not in rendered["measured"]

    assert rendered["partial"].count(
        "Partial: Bounded aggregate evidence snapshot; displayed values may be incomplete."
    ) == 3
    assert "Delegation window: 30 days." in rendered["partial"]
    assert "2 child sessions" in rendered["partial"]
    assert "1 failed" in rendered["partial"]
    assert "partial-model | 0% remaining" in rendered["partial"]

    assert rendered["unavailable"].count(
        "Unavailable: No measured values are available for this source."
    ) == 3
    assert "0 child sessions" not in rendered["unavailable"]
    assert "0 failed" not in rendered["unavailable"]
    assert "0% remaining" not in rendered["unavailable"]
    assert "hidden-model" not in rendered["unavailable"]
    assert all(
        "internal detail at private/runtime/state.db" not in value
        for value in rendered.values()
    )
    assert all("Complete aggregate evidence" not in value for value in rendered.values())


def test_dashboard_renders_real_backend_empty_and_capped_evidence(tmp_path: Path):
    summaries = _real_backend_ui_summaries(tmp_path)

    assert summaries["empty"]["telemetry"]["standalone_runs"]["available"] is True
    assert summaries["empty"]["telemetry"]["standalone_runs"]["error"] is None
    assert summaries["empty"]["telemetry"]["codex_quota"] == {
        "available": True,
        "source": "codex_quota",
        "models": [],
        "error": None,
    }
    assert summaries["capped"]["telemetry"]["delegates"]["error"] == (
        "session_db_partial"
    )
    assert summaries["capped"]["telemetry"]["codex_quota"]["error"] == (
        "codex_snapshot_partial"
    )

    rendered = _render_dashboard_telemetry(summaries)

    assert rendered["empty"].count(
        "Measured: Bounded aggregate evidence snapshot for this source."
    ) == 3
    assert "Delegation window: 17 days." in rendered["empty"]
    assert "Measured: 0 delegated role sessions." in rendered["empty"]
    assert "Measured: 0 standalone role runs." in rendered["empty"]
    assert "Measured: 0 quota models." in rendered["empty"]
    assert rendered["capped"].count(
        "Partial: Bounded aggregate evidence snapshot; displayed values may be incomplete."
    ) == 2
    assert "1 child sessions" in rendered["capped"]
    assert "model-a | 99% remaining" in rendered["capped"]
    assert rendered["unavailable"].count(
        "Unavailable: No measured values are available for this source."
    ) == 3
    assert "0 child sessions" not in rendered["unavailable"]
    assert "0 failed" not in rendered["unavailable"]
    assert "% remaining" not in rendered["unavailable"]
    assert "state_db_missing" not in rendered["unavailable"]
    assert "role_runs_missing" not in rendered["unavailable"]
    assert "codex_sessions_missing" not in rendered["unavailable"]
    assert all("Complete aggregate evidence" not in value for value in rendered.values())


def test_dashboard_failed_page_gives_safe_guidance_and_retry_action():
    source = DASHBOARD_JS.read_text(encoding="utf-8")
    page = re.search(
        r"  function DeveloperOrganisationPage\(\) \{.*?(?=  registry\.register)",
        source,
        flags=re.DOTALL,
    )
    assert page is not None, "dashboard failed page is not independently testable"
    script = "\n".join(
        [
            "function h(type, props, ...children) {",
            "  return { type, props: props || {}, children };",
            "}",
            "function text(node) {",
            "  if (node === null || node === undefined || node === false) return [];",
            "  if (Array.isArray(node)) return node.flatMap(text);",
            "  if (typeof node === 'object') return text(node.children);",
            "  return [String(node)];",
            "}",
            "function findType(node, type) {",
            "  if (!node || typeof node !== 'object') return null;",
            "  if (node.type === type) return node;",
            "  for (const child of node.children || []) {",
            "    const found = findType(child, type);",
            "    if (found) return found;",
            "  }",
            "  return null;",
            "}",
            "const privateError = 'private/runtime/state.db E_PRIVATE';",
            "let reloadToken = 0;",
            "const states = [",
            "  [{ loading: false, summary: null, error: privateError }, function () {}],",
            "  [reloadToken, function (update) {",
            "    reloadToken = typeof update === 'function' ? update(reloadToken) : update;",
            "  }],",
            "];",
            "let stateIndex = 0;",
            "function useState() { return states[stateIndex++]; }",
            "function useEffect() {}",
            "var SDK = {};",
            page.group(0),
            "const rendered = DeveloperOrganisationPage();",
            "const retry = findType(rendered, 'button');",
            "if (retry) retry.props.onClick();",
            "process.stdout.write(JSON.stringify({",
            "  text: text(rendered).join(' | '),",
            "  hasRetry: Boolean(retry),",
            "  retryLabel: retry ? text(retry).join('') : '',",
            "  retryType: retry ? retry.props.type : null,",
            "  reloadToken,",
            "}));",
        ]
    )
    completed = subprocess.run(
        ["node", "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        text=True,
    )
    rendered = json.loads(completed.stdout)

    assert "Organisation data is unavailable." in rendered["text"]
    assert "Run the selected-pack verifier" in rendered["text"]
    assert "check the plugin configuration" in rendered["text"]
    assert rendered["hasRetry"] is True
    assert rendered["retryLabel"] == "Retry"
    assert rendered["retryType"] == "button"
    assert rendered["reloadToken"] == 1
    assert "private/runtime/state.db E_PRIVATE" not in rendered["text"]


def test_dashboard_evidence_states_use_scoped_design_token_styles():
    css = DASHBOARD_CSS.read_text(encoding="utf-8")

    for selector in (
        ".developer-org-evidence-status {",
        '.developer-org-evidence-status[data-evidence-state="partial"] {',
        '.developer-org-evidence-status[data-evidence-state="unavailable"] {',
    ):
        assert selector in css
    assert "var(--color-border)" in css
    assert "var(--color-muted-foreground)" in css
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css)
    assert not re.search(r"\brgba?\(", css)


def test_desktop_telemetry_rendering_distinguishes_evidence_states():
    source = DESKTOP_JS.read_text(encoding="utf-8")
    telemetry = re.search(
        r"^function list\(value\) \{.*?(?=^function OrganisationPage)",
        source,
        flags=re.MULTILINE | re.DOTALL,
    )

    assert telemetry is not None, "Desktop telemetry renderer is not independently testable"
    script = "\n".join(
        [
            "function element(type, props) {",
            "  const projected = props || {};",
            "  return typeof type === 'function'",
            "    ? type(projected)",
            "    : { type, children: projected.children };",
            "}",
            "const jsx = element;",
            "const jsxs = element;",
            "function ScrollArea(props) { return props.children; }",
            "function text(node) {",
            "  if (node === null || node === undefined || node === false) return [];",
            "  if (Array.isArray(node)) return node.flatMap(text);",
            "  if (typeof node === 'object') return text(node.children);",
            "  return [String(node)];",
            "}",
            telemetry.group(0),
            "const pack = {",
            "  assets: {}, links: [],",
            "  organization: {",
            "    lead: { label: 'Lead', title: 'Lead role', summary: '' },",
            "    sections: [],",
            "  },",
            "};",
            "const privateError = 'internal detail at private/runtime/state.db';",
            "function summary(kind) {",
            "  const available = kind !== 'unavailable';",
            "  const error = kind === 'measured' ? null : privateError;",
            "  return {",
            "    pack,",
            "    telemetry: {",
            "      delegates: {",
            "        available, error, window_days: 30,",
            "        delegate_calls: kind === 'partial' ? 3 : 0,",
            "        child_sessions: kind === 'partial' ? 2 : 0,",
            "        active_child_sessions: kind === 'partial' ? 1 : 0,",
            "        unmapped_child_sessions: 0,",
            "      },",
            "      standalone_runs: {",
            "        available, error,",
            "        counts: { succeeded: kind === 'partial' ? 4 : 0, failed: kind === 'partial' ? 1 : 0 },",
            "      },",
            "      codex_quota: {",
            "        available, error,",
            "        models: [{",
            "          model: kind === 'unavailable' ? 'hidden-model' : kind + '-model',",
            "          primary: { remaining_percent: 0 },",
            "        }],",
            "      },",
            "    },",
            "  };",
            "}",
            "const ctx = { os: { openExternal() {} } };",
            "const rendered = {};",
            "for (const kind of ['measured', 'partial', 'unavailable']) {",
            "  rendered[kind] = text(LoadedOrganisation({ ctx, data: summary(kind) })).join(' | ');",
            "}",
            "process.stdout.write(JSON.stringify(rendered));",
        ]
    )
    completed = subprocess.run(
        ["node", "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        text=True,
    )
    rendered = json.loads(completed.stdout)

    assert rendered["measured"].count(
        "Measured: Bounded aggregate evidence snapshot for this source."
    ) == 3
    assert "Delegation window: 30 days." in rendered["measured"]
    assert "0 child sessions" in rendered["measured"]
    assert "0 failed" in rendered["measured"]
    assert "measured-model | 0% remaining" in rendered["measured"]
    assert "Quota snapshot (requested by default)" in rendered["measured"]

    assert rendered["partial"].count(
        "Partial: Bounded aggregate evidence snapshot; displayed values may be incomplete."
    ) == 3
    assert "Delegation window: 30 days." in rendered["partial"]
    assert "2 child sessions" in rendered["partial"]
    assert "1 failed" in rendered["partial"]
    assert "partial-model | 0% remaining" in rendered["partial"]

    assert rendered["unavailable"].count(
        "Unavailable: No measured values are available for this source."
    ) == 3
    assert "0 child sessions" not in rendered["unavailable"]
    assert "0 failed" not in rendered["unavailable"]
    assert "0% remaining" not in rendered["unavailable"]
    assert "hidden-model" not in rendered["unavailable"]
    assert all(
        "internal detail at private/runtime/state.db" not in value
        for value in rendered.values()
    )
    assert all("Complete aggregate evidence" not in value for value in rendered.values())


def test_desktop_failed_page_gives_safe_guidance_and_refetch_action():
    source = DESKTOP_JS.read_text(encoding="utf-8")
    page = re.search(
        r"^function OrganisationPage\(\{ ctx \}\) \{.*?(?=^export default)",
        source,
        flags=re.MULTILINE | re.DOTALL,
    )
    assert page is not None, "Desktop failed page is not independently testable"
    script = "\n".join(
        [
            "function element(type, props) {",
            "  const projected = props || {};",
            "  return { type, props: projected, children: projected.children };",
            "}",
            "const jsx = element;",
            "const jsxs = element;",
            "function text(node) {",
            "  if (node === null || node === undefined || node === false) return [];",
            "  if (Array.isArray(node)) return node.flatMap(text);",
            "  if (typeof node === 'object') return text(node.children);",
            "  return [String(node)];",
            "}",
            "function findType(node, type) {",
            "  if (!node || typeof node !== 'object') return null;",
            "  if (node.type === type) return node;",
            "  const children = Array.isArray(node.children) ? node.children : [node.children];",
            "  for (const child of children) {",
            "    const found = findType(child, type);",
            "    if (found) return found;",
            "  }",
            "  return null;",
            "}",
            "const privateError = 'private/runtime/state.db E_PRIVATE';",
            "const host = { state: { connectionId: {}, profile: {} } };",
            "function useValue() { return 'active'; }",
            "function summaryQueryKey() { return ['summary']; }",
            "let refetches = 0;",
            "const failedQuery = {",
            "  isLoading: false, isError: true, data: null, error: privateError,",
            "  refetch() { refetches += 1; },",
            "};",
            "function useQuery() { return failedQuery; }",
            page.group(0),
            "const rendered = OrganisationPage({ ctx: { rest() {} } });",
            "const retry = findType(rendered, 'button');",
            "if (retry) retry.props.onClick();",
            "process.stdout.write(JSON.stringify({",
            "  text: text(rendered).join(' | '),",
            "  hasRetry: Boolean(retry),",
            "  retryLabel: retry ? text(retry).join('') : '',",
            "  retryType: retry ? retry.props.type : null,",
            "  refetches,",
            "}));",
        ]
    )
    completed = subprocess.run(
        ["node", "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        text=True,
    )
    rendered = json.loads(completed.stdout)

    assert "Organisation data is unavailable." in rendered["text"]
    assert "Run the selected-pack verifier" in rendered["text"]
    assert "check the plugin configuration" in rendered["text"]
    assert rendered["hasRetry"] is True
    assert rendered["retryLabel"] == "Retry"
    assert rendered["retryType"] == "button"
    assert rendered["refetches"] == 1
    assert "private/runtime/state.db E_PRIVATE" not in rendered["text"]


def test_desktop_renders_real_backend_empty_and_capped_evidence(tmp_path: Path):
    summaries = _real_backend_ui_summaries(tmp_path)

    assert summaries["empty"]["telemetry"]["standalone_runs"]["available"] is True
    assert summaries["empty"]["telemetry"]["codex_quota"]["available"] is True
    assert summaries["empty"]["telemetry"]["codex_quota"]["models"] == []
    assert summaries["capped"]["telemetry"]["delegates"]["error"] == (
        "session_db_partial"
    )
    assert summaries["capped"]["telemetry"]["codex_quota"]["error"] == (
        "codex_snapshot_partial"
    )

    rendered = _render_desktop_telemetry(summaries)

    assert rendered["empty"].count(
        "Measured: Bounded aggregate evidence snapshot for this source."
    ) == 3
    assert "Delegation window: 17 days." in rendered["empty"]
    assert "0 child sessions" in rendered["empty"]
    assert "0 failed" in rendered["empty"]
    assert "Measured: 0 quota models." in rendered["empty"]
    assert rendered["capped"].count(
        "Partial: Bounded aggregate evidence snapshot; displayed values may be incomplete."
    ) == 2
    assert "1 child sessions" in rendered["capped"]
    assert "model-a | 99% remaining" in rendered["capped"]
    assert rendered["unavailable"].count(
        "Unavailable: No measured values are available for this source."
    ) == 3
    assert "0 child sessions" not in rendered["unavailable"]
    assert "0 failed" not in rendered["unavailable"]
    assert "% remaining" not in rendered["unavailable"]
    assert "state_db_missing" not in rendered["unavailable"]
    assert "role_runs_missing" not in rendered["unavailable"]
    assert "codex_sessions_missing" not in rendered["unavailable"]
    assert all("Complete aggregate evidence" not in value for value in rendered.values())
