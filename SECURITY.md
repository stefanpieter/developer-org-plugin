# Security

This plugin reads local aggregate telemetry and a configured organisation pack.
Its API is read-only and inherits dashboard authentication from the host.

Pack loading fails closed on incompatible versions, malformed structures, path
traversal, linked files, and asset escapes. Public errors are intentionally
sanitised. Do not place secrets in pack files or plugin settings.

Report a suspected vulnerability privately to the repository maintainers. Do not
include real credentials, transcripts, or private organisation data in a report
fixture.
