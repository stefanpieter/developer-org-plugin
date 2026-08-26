# Developer Organisation Plugin

A read-only Hermes plugin that turns an external organisation pack into useful
developer-organisation views. The package is generic: your team names, roles,
links, theme and assets remain in files that you control.

These documents use `stefanpieter/developer-org-plugin` as the intended public
repository. Publication and installation are separate operator actions; confirm
that the repository exists and review its source before using an install command.

## Purpose and audience

This plugin is for Hermes operators and development teams who want a shared view
of their organisation structure and local execution activity without embedding
private organisation policy or data in a reusable plugin.

It can present the same configured pack in the authenticated web dashboard and
the separately enabled native Desktop app. A neutral pack in [`demo-pack/`](demo-pack/)
shows the format without representing a real organisation.

## Capabilities

- Shows the configured lead, sections, roles, links and approved pack assets.
- Shows bounded local execution telemetry from the stores and response categories
  disclosed under [Safety and privacy](#safety-and-privacy).
- Provides an authenticated, read-only dashboard API and web view.
- Provides a separate, opt-in Desktop page and sidebar entry that uses the
  dashboard backend.
- Validates pack schema compatibility and referenced files before returning data.
- Ships without model tools or hooks.

## Non-goals

- It does not create, manage or enforce an organisation, its roles or its policy.
- It does not edit organisation packs or Hermes runtime data.
- It does not bundle a real organisation pack, credentials or runtime records.
- It does not install, enable or update itself automatically.
- Enabling the Desktop contribution does not enable the Python/dashboard backend.

## Quick start

You need a source checkout, Python 3.10 or newer, and a Hermes installation with
plugin support. Node.js is also needed for the JavaScript syntax checks.
Version 0.1.1 supports macOS and Linux on a POSIX filesystem with no-follow and
directory-descriptor support. Windows is unsupported in 0.1.1.

From a reviewed source checkout, create an isolated test environment, install
the declared dependencies, and run the read-only package checks first:

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -e '.[test]'
python3 scripts/verify_package.py --json
python3 -m pytest -q
hermes plugins doctor . --ci
```

After the intended repository is available, replace the placeholder with a
reviewed full 40-character commit SHA. Keep the first installation disabled:

```bash
hermes plugins install stefanpieter/developer-org-plugin --ref <full-commit-sha> --no-enable
```

Then follow [`docs/operations.md`](docs/operations.md) to review the installed
configuration, choose a pack, enable the required surface and restart the backend
when appropriate. That guide is the canonical owner of detailed installation,
upgrade and removal procedures.

## Pack configuration

Set `pack_path` to an absolute, non-secret directory outside the plugin source:

```yaml
plugins:
  entries:
    developer-org-plugin:
      settings:
        pack_path: /path/to/organisation-pack
```

A pack has this shape:

```text
organisation-pack/
├── pack.yaml
├── org-chart.yaml
├── role-mappings.yaml  # optional
├── theme.yaml          # optional
├── links.yaml          # optional
└── assets/             # optional
```

`pack.yaml` declares schema and plugin compatibility and names the neighbouring
files. `org-chart.yaml` defines the lead, sections and roles. Use the versioned
[`schema/organization-pack-v1.schema.json`](schema/organization-pack-v1.schema.json)
for `pack.yaml`, the versioned
[`schema/organization-chart-v1.schema.json`](schema/organization-chart-v1.schema.json)
for `org-chart.yaml`, and the executable [`demo-pack/`](demo-pack/) example.

### Optional rich organisation fields

Minimal packs remain valid. They need only a `lead` and `sections`; every lead
and role keeps the existing required `id`, `label`, `title` and `summary`, while
each section keeps `id`, `label` and `roles`. The clients derive safe headings
and empty-state copy when no optional presentation data is present.

Rich packs may add these bounded fields to `org-chart.yaml`:

- `overview`: an object with optional `title`, `description` and a `badges`
  string array.
- `workflow_steps`: an ordered string array rendered as numbered cards.
- `verification_levels`: objects with required `id`, `label` and `detail`.
- `invoke_matrix`: objects with `primary_role_id`, `supporting_role_ids`,
  `trigger` and `verification`. Every referenced role id must exist in the same
  chart.
- `role_aliases`: grouped objects with `role_id` and an `aliases` string array.
- `proposed_capabilities`: objects with required `name` and `detail`.
- Sections may add `description` and `lane`.
- A lead or role may add `position`, `model`, `mission`, `reports_to`,
  `activation`, `responsibilities`, `tool_focus`, `invoke_for` and
  `runtime_policy`. The runtime object may contain `default_execution_mode`,
  `worktree_strategy`, `context_length_policy`, `context_policy`,
  `allowed_execution_modes` and the boolean `side_effects_allowed`.
  `context_length_policy` selects the context-window length, while
  `context_policy` defines which context content may be supplied.
  The two context fields are independent; neither substitutes for the other.
  `allowed_execution_modes` entries must be unique.

Public keys use `snake_case` only. Legacy camelCase keys are ignored rather than
adapted, so pack authors should migrate them to the documented names. Unknown
fields are not returned by the public projection. Known rich fields fail closed
when their type, item length, cardinality, uniqueness or role reference is
invalid.

The loader accepts at most 32 workflow steps, 16 verification levels, 128 invoke
rows, 128 alias groups and 128 proposed capabilities. Role detail arrays accept
at most 64 items; overview badges and runtime execution modes have smaller
schema-declared limits. The one-megabyte YAML ceiling, 256-section limit and
2,048-role total limit also apply. Consult the organisation-chart schema for
the exact per-string and nested-object bounds.

## Safety and privacy

- The plugin is disabled by default. Backend and Desktop enablement are separate
  choices.
- Its API is read-only and inherits authentication from the Hermes dashboard.
- Telemetry readers inspect Hermes `state.db`, standalone role-run manifests and
  Codex session JSONL files.
- Authenticated responses can include delegation counts, mapped-role session and
  token totals; standalone run counts plus bounded per-run statuses and
  timestamps; and quota model, plan type, observation time and rate-limit
  windows. Per-run statuses and timestamps are not aggregate counters.
- Records are parsed locally to select those categories, but prompts, message
  bodies and transcripts are not returned.
- Quota scanning is on by default for bundled dashboard and Desktop summary
  requests. Direct API callers can set `include_quota=false` on `/summary` to
  skip Codex JSONL quota scanning.
- Pack files and settings must not contain secrets. Review configured links and
  assets as organisation-controlled content.
- Pack loading fails closed for incompatible or unsafe references, and public
  errors are sanitised so they do not expose local paths.

Report suspected vulnerabilities privately as described in [`SECURITY.md`](SECURITY.md).

## Further documentation

- [`docs/operations.md`](docs/operations.md): source verification and the detailed
  install, upgrade and removal procedures.
- [`plugin.yaml`](plugin.yaml): plugin identity, dependencies and setting contract.
- [`schema/organization-pack-v1.schema.json`](schema/organization-pack-v1.schema.json),
  [`schema/organization-chart-v1.schema.json`](schema/organization-chart-v1.schema.json)
  and [`demo-pack/`](demo-pack/): the pack contract and neutral rich example.
- [`CONTRIBUTING.md`](CONTRIBUTING.md): contribution and test expectations.
- [Issue tracker](https://github.com/stefanpieter/developer-org-plugin/issues):
  usage problems and reproducible defects at the intended public location.

## Licence

MIT. See [`LICENSE`](LICENSE).
