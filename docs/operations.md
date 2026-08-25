# Installation, upgrade and removal

This is the canonical lifecycle guide for `developer-org-plugin`. The commands
use `stefanpieter/developer-org-plugin` as the intended public repository; they do
not imply that the repository has been published or that the plugin is installed.
Confirm the source location and substitute a reviewed full 40-character commit
SHA before any state-changing step. Do not pin a branch, tag or `latest`.

## Verify source before installing

From the root of the exact source revision you intend to use, run:

```bash
python3 scripts/verify_package.py --json
hermes plugins doctor . --ci
python3 -m pytest -q
python3 -m compileall -q .
node --check dashboard/dist/index.js
node --check desktop/plugin.js
```

This is the default workflow. It uses Plugin Doctor's temporary home and does
not install, enable, reload or contact a running dashboard or Desktop app. Stop
if any check fails, or if the reviewed commit does not match the SHA you plan to
install.

## Install after review

Installation is an explicit state change. Replace the placeholder below with the
reviewed full SHA; the command deliberately leaves the plugin disabled:

```bash
hermes plugins install stefanpieter/developer-org-plugin --ref <full-commit-sha> --no-enable
```

Before enabling anything:

1. Review the installed `plugin.yaml` and the `pack_path` setting.
2. Keep the organisation pack outside the plugin directory.
3. Set `plugins.entries.developer-org-plugin.settings.pack_path` in `config.yaml`
   to the pack's non-secret absolute directory.
4. Validate the pack against the versioned schema and re-run Plugin Doctor.

Enable the Python/dashboard backend only through the normal Hermes Plugins
control. Python API routes are mounted only at gateway/dashboard startup.
Restart the Hermes gateway/dashboard. Do this after enabling the backend and
before using its backend API routes.

The Desktop contribution remains a separate opt-in choice in Desktop settings.
Enabling it does not mount the Python routes and does not replace the required
backend restart. It may remain off while the authenticated dashboard backend is
enabled.

## Upgrade

Pinned installations do not move automatically. Obtain the proposed revision,
confirm its full SHA, review its diff and run every source-only check above before
replacing the package. Keep the replacement disabled while reviewing it:

```bash
hermes plugins install stefanpieter/developer-org-plugin --force --ref <new-full-commit-sha> --no-enable
```

Re-check `plugin.yaml`, pack compatibility and `config.yaml` before enabling the
replacement. After reviewing and enabling the replacement backend,
restart the Hermes gateway/dashboard. Do this before using the replacement backend
API routes. Python API routers are not hot-mounted when package bytes are replaced.
If the backend remains disabled, defer that restart until its separately approved
enablement. Desktop enablement remains an independent opt-in choice.

Organisation packs stay external, so package replacement does not copy or alter
pack data. Keep the previously reviewed full SHA available as the rollback target;
apply the same verify, pinned replacement, review and restart sequence if rollback
is required.

## Remove

Disable the Desktop contribution through Desktop settings, then disable and
remove the Hermes plugin package:

```bash
hermes plugins disable developer-org-plugin
hermes plugins remove developer-org-plugin
```

Confirm that the plugin no longer appears as enabled before treating removal as
finished. Removal does not delete the external organisation pack. Never place
generated state, databases, credentials or logs in the plugin source directory.

## Troubleshooting safely

- An unavailable-pack response usually means `pack_path`, schema compatibility or
  a referenced file needs review; public errors intentionally omit local paths.
- If the dashboard backend was just enabled or replaced, confirm that the required
  gateway/dashboard restart occurred before diagnosing its API routes.
- Run source verification and Plugin Doctor again after correcting configuration.
  Do not include credentials, transcripts or private pack data in shared logs or
  issue fixtures.
