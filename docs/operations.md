# Safe local operations

Start with source-only verification from the repository root:

```bash
python scripts/verify_package.py --json
hermes plugins doctor . --ci
python -m pytest -q
node --check dashboard/dist/index.js
node --check desktop/plugin.js
```

This is the default workflow. It uses Plugin Doctor's temporary home and does
not install, enable, reload, or mutate a running dashboard or Desktop app.

## Install after review

Installation is an explicit state-changing step. Review the pinned source first,
then leave it disabled:

```bash
hermes plugins install <owner>/<repository> --ref <full-commit-sha> --no-enable
```

After separately reviewing `config.yaml`, set the non-secret absolute pack path
under `plugins.entries.developer-org-plugin.settings.pack_path`. Then enable the
Python/dashboard backend through the normal Hermes Plugins control.
Python API routes are mounted only at gateway/dashboard startup.
Restart the Hermes gateway/dashboard after enabling the backend and before using its
backend API routes.

The Desktop contribution remains a separate opt-in choice in Desktop settings.
Enabling it does not mount the Python routes and does not replace the required
backend restart. It may be left off while the authenticated dashboard backend is
enabled.

## Upgrade

Run the source-only gates against the proposed revision before replacing an
installation. Pinned installs do not move automatically. A reviewed replacement
uses the new full commit identifier and remains disabled until explicitly
approved:

```bash
hermes plugins install <owner>/<repository> --force --ref <new-full-commit-sha> --no-enable
```

After reviewing and enabling the replacement backend, restart the Hermes gateway/dashboard
before using the replacement backend API routes. Python API routers
are not hot-mounted when package bytes are replaced. If the backend remains disabled,
defer that restart until the separately approved enablement. Desktop contribution
enablement remains an independent opt-in choice.

Organisation packs stay external, so package replacement does not copy pack data
into the plugin directory.

## Remove

First disable both UI surfaces through their normal controls. Then remove the
agent package explicitly:

```bash
hermes plugins disable developer-org-plugin
hermes plugins remove developer-org-plugin
```

Removal does not delete the external organisation pack. Never place generated
state, databases, credentials, or logs in this source directory.
