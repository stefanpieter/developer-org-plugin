# Security

This plugin reads a configured organisation pack and local telemetry. Its API is
read-only and inherits dashboard authentication from the host. Telemetry readers
inspect Hermes `state.db`, standalone role-run manifests and Codex session JSONL
files.

Authenticated responses can include delegation counts, mapped-role session and
token totals; standalone run counts plus bounded per-run statuses and timestamps;
and quota model, plan type, observation time and rate-limit windows. Per-run
statuses and timestamps are not aggregate counters.

Records are parsed locally to select those categories, but prompts, message
bodies and transcripts are not returned. Quota scanning is on by default for
bundled dashboard and Desktop summary requests. Direct API callers can set
`include_quota=false` on `/summary` to skip Codex JSONL quota scanning.

Pack loading fails closed on incompatible versions, malformed structures, path
traversal, linked files, and asset escapes. Public errors are intentionally
sanitised. Do not place secrets in pack files or plugin settings.

Repository publication must enable GitHub private vulnerability reporting before
PR handoff. This route is not live before repository creation. After the intended
repository exists and that setting is enabled, report suspected vulnerabilities
through [GitHub private vulnerability reporting](https://github.com/stefanpieter/developer-org-plugin/security/advisories/new),
not a public issue. Do not include real credentials, transcripts, or private
organisation data in a report fixture.
