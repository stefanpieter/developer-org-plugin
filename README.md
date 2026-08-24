# Developer Org Plugin

A generic, read-only Hermes plugin that presents a configured developer
organisation pack in the web dashboard and the opt-in native Desktop app.
Version: 0.1.0.

Organisation labels, roles, mappings, links, theme choices, and assets belong in
an external pack. The plugin ships only a neutral demo pack and no organisation
policy or runtime data.

## Configure

Use an absolute, non-secret pack directory in the plugin settings section of
`config.yaml`:

```yaml
plugins:
  enabled:
    - developer-org-plugin
  entries:
    developer-org-plugin:
      settings:
        pack_path: /path/to/organisation-pack
```

The directory must contain `pack.yaml` and `org-chart.yaml`. Optional neighbouring
files are `role-mappings.yaml`, `theme.yaml`, `links.yaml`, and `assets/`.
The loader validates schema `1.0.0`, plugin compatibility, file containment, and
links before returning data. Errors exposed by the API never include local paths.

## Verify without installing

```bash
python scripts/verify_package.py --json
python -m pytest -q
python -m compileall -q .
node --check dashboard/dist/index.js
node --check desktop/plugin.js
hermes plugins doctor . --ci
```

These checks do not enable, install, reload, or contact a running Hermes service.
See `docs/operations.md` for reviewed install, upgrade, and removal steps.

## Package surfaces

- `plugin.yaml` and `__init__.py`: native opt-in package with no model tools/hooks.
- `dashboard/`: authenticated read-only API plus host-SDK web client.
- `desktop/plugin.js`: separate opt-in Desktop SDK client.
- `schema/` and `demo-pack/`: pack contract and neutral round-trip sample.

## Licence

MIT. See `LICENSE`.
