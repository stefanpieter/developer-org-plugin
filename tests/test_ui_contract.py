from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_JS = REPO_ROOT / "dashboard" / "dist" / "index.js"
DASHBOARD_CSS = REPO_ROOT / "dashboard" / "dist" / "style.css"
DESKTOP_JS = REPO_ROOT / "desktop" / "plugin.js"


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
            "        available, error,",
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
        "Measured: Complete aggregate evidence for this source."
    ) == 3
    assert "0 child sessions" in rendered["measured"]
    assert "0 failed" in rendered["measured"]
    assert "measured-model | 0% remaining" in rendered["measured"]
    assert "Measured: 0 delegated role sessions." in rendered["measured"]
    assert "Measured: 0 standalone role runs." in rendered["measured"]
    assert "Quota snapshot (requested by default)" in rendered["measured"]
    assert "Optional quota snapshot" not in rendered["measured"]

    assert rendered["partial"].count(
        "Partial: Some aggregate evidence is shown; this source scan was incomplete."
    ) == 3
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
            "        available, error,",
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
        "Measured: Complete aggregate evidence for this source."
    ) == 3
    assert "0 child sessions" in rendered["measured"]
    assert "0 failed" in rendered["measured"]
    assert "measured-model | 0% remaining" in rendered["measured"]
    assert "Quota snapshot (requested by default)" in rendered["measured"]

    assert rendered["partial"].count(
        "Partial: Some aggregate evidence is shown; this source scan was incomplete."
    ) == 3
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
