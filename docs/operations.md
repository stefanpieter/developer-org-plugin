# Installation, upgrade and removal

This is the canonical lifecycle guide for `developer-org-plugin`. The commands
use `stefanpieter/developer-org-plugin` as the intended public repository; they do
not imply that the repository has been published or that the plugin is installed.
Confirm the source location and substitute a reviewed full 40-character commit
SHA before any state-changing step. Do not pin a branch, tag or `latest`.

## Verify source before installing

From the root of the exact source revision you intend to use, create an isolated
test environment, install the declared dependencies, and run:

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -e '.[test]'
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

## Configure, validate and enable

The installation remains disabled while you complete this sequence:

1. Review the installed `plugin.yaml` and keep the non-secret organisation pack
   outside the plugin directory.
2. Validate the selected absolute pack directory through the plugin's real pack
   loader before adding it to `config.yaml`:

   ```bash
   python3 scripts/verify_package.py --pack-path /absolute/path/to/organisation-pack --json
   ```

   A successful `selected_pack` field has this bounded form:

   ```json
   {"status": "passed", "schema_version": "1.0.0", "id": "demo-engineering", "label": "Demo Engineering", "counts": {"roles": 7, "sections": 3}}
   ```

   The verifier also runs the source-package checks. It does not install or enable
   the plugin. Its selected-pack result omits local paths and pack file contents,
   but successful output includes the organisation-controlled `id` and `label`.
   The same loader validates optional rich organisation fields, their bounded
   arrays and invoke/alias role references; minimal lead/section/role packs remain
   compatible. Compare rich packs with `schema/organization-chart-v1.schema.json`.
   `context_length_policy` and `context_policy` are validated and preserved
   independently; neither field substitutes for the other. Duplicate
   `allowed_execution_modes` entries fail selected-pack verification.
   Those fields may identify a private team or organisation.
   Operators must redact `id` and `label` before sharing verifier output. Stop
   unless the top-level `ok` value and selected-pack status are both successful.
3. Set `plugins.entries.developer-org-plugin.settings.pack_path` in `config.yaml`
   to the same validated absolute directory. This setting does not enable the
   plugin.
4. Enable the Python/dashboard backend without granting tool override:

   ```bash
   hermes plugins enable developer-org-plugin --no-allow-tool-override
   ```

5. Confirm that `developer-org-plugin` appears in the enabled-only JSON output:

   ```bash
   hermes plugins list --enabled --json
   ```

6. Restart the Hermes gateway/dashboard before using its backend API routes.
   Python API routes are mounted only at gateway/dashboard startup.

The Desktop contribution remains a separate opt-in choice. If you want that
surface, open Hermes Desktop Settings → Plugins and enable
`Developer Organisation`. Enabling it does not mount the Python routes and does
not replace the required backend restart. It may remain off while the
authenticated dashboard backend is enabled.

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

Selected-pack failures contain only a public code and message; they intentionally
omit local paths. Use the code to take the corresponding action, then rerun the
same selected-pack command before enabling or restarting anything:

| Public code | Operator action |
| --- | --- |
| `pack_path_not_configured` | Pass `--pack-path` followed by the selected pack's absolute directory. |
| `unsafe_pack_path` | Use a direct absolute directory with no `..` component or symlinked pack root. |
| `pack_not_found` | Confirm that the directory exists, is mounted and is readable by the Hermes operator. |
| `unsafe_pack_file` | Remove symlinks, special files and escaping references; also confirm POSIX no-follow and directory-descriptor support. |
| `invalid_pack_file` | Restore every declared file as bounded UTF-8 YAML and every asset as a supported regular image file. |
| `invalid_pack_metadata` | Compare `pack.yaml` with the versioned schema and correct its id, compatibility, file and asset declarations. |
| `unsupported_schema_version` | Use a schema 1.0.0 pack or a reviewed plugin release that supports the declared schema; do not relabel an unmigrated pack. |
| `incompatible_plugin_version` | Review `plugin_compatibility`; use a genuinely compatible pack or a separately reviewed compatible plugin revision. |
| `invalid_org_chart` | Correct the lead, sections and roles, including required strings, unique ids, optional rich field shapes, role references and declared size limits. |
| `invalid_role_mappings` | Map each source role to an id that exists in the validated organisation chart. |
| `invalid_theme` | Keep only valid theme values and ensure `header_asset` names a declared asset id. |
| `invalid_links` | Use bounded HTTP or HTTPS links with a host and without embedded credentials. |
| `selected_pack_verification_failed` | Keep the plugin disabled, confirm the verifier revision, and report this public code without sharing pack files or local paths. |

- If the dashboard backend was just enabled or replaced, confirm that the required
  gateway/dashboard restart occurred before diagnosing its API routes.
- Run source verification and Plugin Doctor again after correcting configuration.
  Do not include credentials, transcripts or private pack data in shared logs or
  issue fixtures.
