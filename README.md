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
- Shows aggregate local telemetry such as delegation counts, standalone-run
  status and available quota snapshots; it does not return message content.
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

From a reviewed source checkout, run the read-only package checks first:

```bash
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
  enabled:
    - developer-org-plugin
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
and the executable [`demo-pack/`](demo-pack/) example rather than copying every
schema field from prose.

## Safety and privacy

- The plugin is disabled by default. Backend and Desktop enablement are separate
  choices.
- Its API is read-only and inherits authentication from the Hermes dashboard.
- Telemetry responses contain aggregate counters and statuses, not prompts,
  message bodies or transcripts.
- Pack files and settings must not contain secrets. Review configured links and
  assets as organisation-controlled content.
- Pack loading fails closed for incompatible or unsafe references, and public
  errors are sanitised so they do not expose local paths.

Report suspected vulnerabilities privately as described in [`SECURITY.md`](SECURITY.md).

## Further documentation

- [`docs/operations.md`](docs/operations.md): source verification and the detailed
  install, upgrade and removal procedures.
- [`plugin.yaml`](plugin.yaml): plugin identity, dependencies and setting contract.
- [`schema/organization-pack-v1.schema.json`](schema/organization-pack-v1.schema.json)
  and [`demo-pack/`](demo-pack/): the pack contract and neutral example.
- [`CONTRIBUTING.md`](CONTRIBUTING.md): contribution and test expectations.
- [Issue tracker](https://github.com/stefanpieter/developer-org-plugin/issues):
  usage problems and reproducible defects at the intended public location.

## Licence

MIT. See [`LICENSE`](LICENSE).
