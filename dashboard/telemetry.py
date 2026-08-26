"""Generic, aggregate, read-only telemetry adapters."""

from __future__ import annotations

import heapq
import json
import math
import os
import sqlite3
import stat
import time
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

_MAX_QUOTA_MODELS = 100
_MAX_QUOTA_DISCOVERY_ENTRIES = 10_000
_MAX_QUOTA_FILES = 2_500
_MAX_QUOTA_FILE_BYTES = 16_777_216
_MAX_QUOTA_TOTAL_BYTES = 67_108_864
_MAX_QUOTA_OPEN_FILES = 32
_MAX_QUOTA_TOTAL_RECORDS = 50_000
_MAX_QUOTA_INTERNAL_MODELS = 512
_MAX_MODEL_LENGTH = 128
_MAX_PLAN_TYPE_LENGTH = 64
_MAX_TIMESTAMP_LENGTH = 64
_MAX_DELEGATE_ROWS = 10_000
_MAX_DELEGATE_MESSAGE_ROWS = 10_000
_MAX_TOOL_CALLS_PER_MESSAGE = 256
_MAX_JSON_FIELD_BYTES = 262_144
_MAX_IDENTIFIER_BYTES = 256
_MAX_TOKEN_VALUE = 9_223_372_036_854_775_807
_MAX_STANDALONE_MANIFESTS = 2_000
_MAX_MANIFEST_BYTES = 262_144


class _QuotaBudgetExceeded(OSError):
    """A selected quota log exceeded the remaining request byte budget."""


class _QuotaFileLimitExceeded(OSError):
    """A selected quota log grew beyond its bounded per-file read ceiling."""


def _json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if not isinstance(value, str) or len(value) > _MAX_JSON_FIELD_BYTES:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return dict(parsed) if isinstance(parsed, Mapping) else {}


def _json_list(value: Any) -> tuple[list[Any], bool]:
    limit = max(1, int(_MAX_TOOL_CALLS_PER_MESSAGE))
    if value is None:
        return [], False
    if isinstance(value, list):
        projected = value[:limit]
        invalid_item = any(not isinstance(item, Mapping) for item in projected)
        return projected, len(value) > limit or invalid_item
    if not isinstance(value, str) or len(value) > _MAX_JSON_FIELD_BYTES:
        return [], True
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError, RecursionError):
        return [], True
    if isinstance(parsed, list):
        projected = parsed[:limit]
        invalid_item = any(not isinstance(item, Mapping) for item in projected)
        return projected, len(parsed) > limit or invalid_item
    if isinstance(parsed, Mapping):
        return [parsed], False
    return [], True


def _tool_name(call: Any) -> str:
    if not isinstance(call, Mapping):
        return ""
    function = call.get("function")
    if isinstance(function, Mapping) and isinstance(function.get("name"), str):
        return function["name"]
    return call.get("name") if isinstance(call.get("name"), str) else ""


def _delegated_role(model_config: Any) -> str | None:
    config = _json_object(model_config)
    candidates = [config]
    for key in ("session_metadata", "metadata", "runtime_metadata"):
        nested = config.get(key)
        if isinstance(nested, Mapping):
            candidates.append(nested)
    for candidate in candidates:
        for key in ("delegated_role", "canonical_role", "role"):
            value = candidate.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _readonly_session_connection(path: Path) -> tuple[sqlite3.Connection, Callable[[], None]]:
    """Prefer SessionDB's read-only door, with a read-only SQLite fallback."""

    try:
        from hermes_state import SessionDB

        session_db = SessionDB(db_path=path, read_only=True)
        return session_db._conn, session_db.close  # noqa: SLF001 - host read-only primitive
    except Exception:
        uri = f"{path.resolve().as_uri()}?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=1.0)
        return connection, connection.close


def _delegate_result(days: int | None) -> dict[str, Any]:
    return {
        "available": False,
        "source": "session_db",
        "window_days": days,
        "delegate_calls": 0,
        "sessions_with_delegate_calls": 0,
        "child_sessions": 0,
        "active_child_sessions": 0,
        "unattributed_child_sessions": 0,
        "unmapped_child_sessions": 0,
        "role_sessions": {},
        "token_totals": {
            "input": 0,
            "output": 0,
            "cache_read": 0,
            "cache_write": 0,
            "reasoning": 0,
            "total": 0,
        },
        "error": None,
    }


def _bounded_token_integer(value: Any) -> int | None:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            return None
        projected = int(value)
    else:
        projected = value
    if not 0 <= projected <= _MAX_TOKEN_VALUE:
        return None
    return projected


def collect_delegate_metrics(
    *,
    db_path: Path,
    role_mappings: Mapping[str, str],
    days: int | None = 30,
) -> dict[str, Any]:
    """Count delegation activity without returning message or session content."""

    result = _delegate_result(days)
    path = Path(db_path).expanduser()
    if not path.is_file():
        result["error"] = "state_db_missing"
        return result

    cutoff = None if days is None else time.time() - max(1, int(days)) * 86_400
    close: Callable[[], None] | None = None
    try:
        connection, close = _readonly_session_connection(path)
        connection.row_factory = sqlite3.Row
        had_partial_data = False

        message_sql = (
            "SELECT "
            "CASE WHEN length(CAST(session_id AS BLOB)) <= ? "
            "THEN substr(session_id, 1, ?) ELSE NULL END AS session_id, "
            "CASE WHEN session_id IS NOT NULL "
            "AND length(CAST(session_id AS BLOB)) > ? "
            "THEN 1 ELSE 0 END AS session_id_oversized, "
            "CASE WHEN length(CAST(tool_calls AS BLOB)) <= ? "
            "THEN substr(tool_calls, 1, ?) ELSE NULL END AS tool_calls, "
            "CASE WHEN tool_calls IS NOT NULL "
            "AND length(CAST(tool_calls AS BLOB)) > ? "
            "THEN 1 ELSE 0 END AS tool_calls_oversized, "
            "CASE WHEN typeof(timestamp) IN ('integer', 'real') "
            "THEN timestamp ELSE NULL END AS timestamp FROM ("
            "SELECT session_id, tool_calls, timestamp FROM messages "
            "ORDER BY rowid DESC LIMIT ?"
            ")"
        )
        message_row_limit = max(1, int(_MAX_DELEGATE_MESSAGE_ROWS))
        parameters = (
            _MAX_IDENTIFIER_BYTES,
            _MAX_IDENTIFIER_BYTES,
            _MAX_IDENTIFIER_BYTES,
            _MAX_JSON_FIELD_BYTES,
            _MAX_JSON_FIELD_BYTES,
            _MAX_JSON_FIELD_BYTES,
            message_row_limit + 1,
        )
        sessions: set[str] = set()
        delegate_calls = 0
        for row_index, row in enumerate(connection.execute(message_sql, parameters)):
            if row_index >= message_row_limit:
                had_partial_data = True
                break
            if cutoff is not None:
                try:
                    if float(row["timestamp"]) < cutoff:
                        continue
                except (TypeError, ValueError, OverflowError):
                    continue
            found = False
            calls, tool_calls_partial = _json_list(row["tool_calls"])
            if row["tool_calls_oversized"] or tool_calls_partial:
                had_partial_data = True
            for call in calls:
                tool_name = _tool_name(call)
                if not tool_name:
                    had_partial_data = True
                elif tool_name == "delegate_task":
                    delegate_calls += 1
                    found = True
            if found:
                if row["session_id_oversized"]:
                    had_partial_data = True
                session_id = row["session_id"]
                if isinstance(session_id, str) and session_id:
                    sessions.add(session_id)

        child_sql = (
            "SELECT is_child, "
            "CASE WHEN typeof(started_at) IN ('integer', 'real') "
            "THEN started_at ELSE NULL END AS started_at, "
            "CASE WHEN length(CAST(model_config AS BLOB)) <= ? "
            "THEN substr(model_config, 1, ?) ELSE NULL END AS model_config, "
            "ended_at IS NULL AS is_active, "
            "CASE WHEN typeof(input_tokens) IN ('integer', 'real', 'null') "
            "THEN input_tokens ELSE -1 END AS input_tokens, "
            "CASE WHEN typeof(output_tokens) IN ('integer', 'real', 'null') "
            "THEN output_tokens ELSE -1 END AS output_tokens, "
            "CASE WHEN typeof(cache_read_tokens) IN ('integer', 'real', 'null') "
            "THEN cache_read_tokens ELSE -1 END AS cache_read_tokens, "
            "CASE WHEN typeof(cache_write_tokens) IN ('integer', 'real', 'null') "
            "THEN cache_write_tokens ELSE -1 END AS cache_write_tokens, "
            "CASE WHEN typeof(reasoning_tokens) IN ('integer', 'real', 'null') "
            "THEN reasoning_tokens ELSE -1 END AS reasoning_tokens "
            "FROM ("
            "SELECT parent_session_id IS NOT NULL AS is_child, started_at, "
            "model_config, ended_at, input_tokens, output_tokens, "
            "cache_read_tokens, cache_write_tokens, reasoning_tokens "
            "FROM sessions ORDER BY rowid DESC LIMIT ?"
            ")"
        )
        child_row_limit = max(1, int(_MAX_DELEGATE_ROWS))
        child_parameters = (
            _MAX_JSON_FIELD_BYTES,
            _MAX_JSON_FIELD_BYTES,
            child_row_limit + 1,
        )
        role_sessions: dict[str, int] = {}
        token_fields = {
            "input": "input_tokens",
            "output": "output_tokens",
            "cache_read": "cache_read_tokens",
            "cache_write": "cache_write_tokens",
            "reasoning": "reasoning_tokens",
        }
        child_sessions = 0
        active_child_sessions = 0
        for row_index, row in enumerate(connection.execute(child_sql, child_parameters)):
            if row_index >= child_row_limit:
                had_partial_data = True
                break
            if not row["is_child"]:
                continue
            if cutoff is not None:
                try:
                    if float(row["started_at"]) < cutoff:
                        continue
                except (TypeError, ValueError, OverflowError):
                    continue
            child_sessions += 1
            if row["is_active"]:
                active_child_sessions += 1
            role = _delegated_role(row["model_config"])
            if role is None:
                result["unattributed_child_sessions"] += 1
            else:
                mapped = role_mappings.get(role)
                bucket = mapped if isinstance(mapped, str) and mapped else "unmapped"
                if bucket == "unmapped":
                    result["unmapped_child_sessions"] += 1
                role_sessions[bucket] = role_sessions.get(bucket, 0) + 1
            for output_key, column in token_fields.items():
                projected = _bounded_token_integer(row[column])
                if projected is None:
                    raise ValueError("invalid token aggregate")
                current_total = result["token_totals"][output_key]
                if current_total > _MAX_TOKEN_VALUE - projected:
                    raise OverflowError("token aggregate overflow")
                result["token_totals"][output_key] = current_total + projected

        token_totals = result["token_totals"]
        combined_total = sum(
            token_totals[key]
            for key in ("input", "output", "cache_read", "cache_write", "reasoning")
        )
        if combined_total > _MAX_TOKEN_VALUE:
            raise OverflowError("combined token aggregate overflow")
        token_totals["total"] = combined_total
        result.update(
            {
                "available": True,
                "delegate_calls": delegate_calls,
                "sessions_with_delegate_calls": len(sessions),
                "child_sessions": child_sessions,
                "active_child_sessions": active_child_sessions,
                "role_sessions": dict(sorted(role_sessions.items())),
                "error": "session_db_partial" if had_partial_data else None,
            }
        )
        return result
    except (sqlite3.Error, OSError, RuntimeError, ValueError, OverflowError):
        unavailable = _delegate_result(days)
        unavailable["error"] = "session_db_unavailable"
        return unavailable
    finally:
        if close is not None:
            try:
                close()
            except Exception:
                pass


def _iso_timestamp(value: Any) -> float | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError, OverflowError):
        return None


def _bounded_iso_timestamp(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    projected = value.strip()
    if (
        not projected
        or len(projected) > _MAX_TIMESTAMP_LENGTH
        or _iso_timestamp(projected) is None
    ):
        return None
    return projected


def _open_directory_snapshot(path: Path) -> tuple[Path, int]:
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
        raise RuntimeError("no-follow directory access unavailable")
    raw = path.expanduser()
    if not raw.is_absolute() or ".." in raw.parts or raw.is_symlink():
        raise OSError("linked root")
    flags = (
        os.O_RDONLY
        | os.O_DIRECTORY
        | os.O_NOFOLLOW
        | getattr(os, "O_CLOEXEC", 0)
    )
    descriptor: int | None = None
    try:
        descriptor = os.open(raw.anchor, flags)
        for part in raw.parts[1:]:
            child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        opened = os.fstat(descriptor)
        if not stat.S_ISDIR(opened.st_mode):
            raise OSError("invalid root object")
        return raw, descriptor
    except Exception:
        if descriptor is not None:
            os.close(descriptor)
        raise


def _read_manifest_at(root_descriptor: int, run_name: str) -> bytes:
    if not run_name or Path(run_name).name != run_name:
        raise OSError("invalid run entry")
    directory_flags = (
        os.O_RDONLY
        | os.O_DIRECTORY
        | os.O_NOFOLLOW
        | getattr(os, "O_CLOEXEC", 0)
    )
    file_flags = (
        os.O_RDONLY
        | os.O_NOFOLLOW
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    run_descriptor = os.open(run_name, directory_flags, dir_fd=root_descriptor)
    manifest_descriptor: int | None = None
    try:
        manifest_descriptor = os.open(
            "manifest.json", file_flags, dir_fd=run_descriptor
        )
        opened = os.fstat(manifest_descriptor)
        if not stat.S_ISREG(opened.st_mode) or opened.st_size > _MAX_MANIFEST_BYTES:
            raise OSError("invalid manifest object")
        chunks: list[bytes] = []
        total = 0
        while total <= _MAX_MANIFEST_BYTES:
            chunk = os.read(
                manifest_descriptor,
                min(65_536, _MAX_MANIFEST_BYTES + 1 - total),
            )
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > _MAX_MANIFEST_BYTES:
            raise OSError("manifest too large")
        return b"".join(chunks)
    finally:
        if manifest_descriptor is not None:
            os.close(manifest_descriptor)
        os.close(run_descriptor)


def read_standalone_run_summary(
    *,
    runs_root: Path,
    role_mappings: Mapping[str, str],
    limit: int = 8,
    now: float | None = None,
) -> dict[str, Any]:
    """Summarise standalone manifests without returning provenance paths."""

    counts = {
        "starting": 0,
        "running": 0,
        "succeeded": 0,
        "failed": 0,
        "other": 0,
        "active": 0,
        "stale": 0,
    }
    result: dict[str, Any] = {
        "available": False,
        "source": "standalone_runs",
        "counts": counts,
        "role_runs": {},
        "recent": [],
        "error": None,
    }
    root = Path(runs_root).expanduser()
    if not root.is_dir() or root.is_symlink():
        result["error"] = "role_runs_missing"
        return result

    records: list[dict[str, Any]] = []
    had_invalid_manifest = False
    scan_truncated = False
    root_descriptor: int | None = None
    try:
        root, root_descriptor = _open_directory_snapshot(root)
        with os.scandir(root_descriptor) as entries:
            for scanned, entry in enumerate(entries, start=1):
                if scanned > max(1, int(_MAX_STANDALONE_MANIFESTS)):
                    scan_truncated = True
                    break
                if entry.is_symlink():
                    had_invalid_manifest = True
                    continue
                if not entry.is_dir(follow_symlinks=False):
                    continue
                manifest_path = root / entry.name / "manifest.json"
                if manifest_path.is_symlink() or not manifest_path.is_file():
                    had_invalid_manifest = True
                    continue
                try:
                    raw = _read_manifest_at(root_descriptor, entry.name)
                    manifest = json.loads(raw.decode("utf-8"))
                except (OSError, UnicodeError, ValueError):
                    had_invalid_manifest = True
                    continue
                if not isinstance(manifest, Mapping):
                    had_invalid_manifest = True
                    continue
                records.append(dict(manifest))
    except (OSError, RuntimeError, ValueError):
        result["error"] = "role_runs_unavailable"
        return result
    finally:
        if root_descriptor is not None:
            os.close(root_descriptor)

    current = time.time() if now is None else float(now)
    records.sort(
        key=lambda item: _iso_timestamp(
            _bounded_iso_timestamp(item.get("started_at"))
        )
        or 0.0,
        reverse=True,
    )
    role_runs: dict[str, dict[str, int]] = {}
    recent: list[dict[str, Any]] = []
    active_statuses = {"starting", "running"}
    known_statuses = {"starting", "running", "succeeded", "failed"}

    for manifest in records:
        raw_status = manifest.get("status")
        status = raw_status if isinstance(raw_status, str) and raw_status in known_statuses else "other"
        counts[status] += 1
        active = status in active_statuses
        if active:
            counts["active"] += 1
        heartbeat = _iso_timestamp(
            _bounded_iso_timestamp(manifest.get("heartbeat_at"))
        )
        stale = active and (heartbeat is None or current - heartbeat > 120.0)
        if stale:
            counts["stale"] += 1

        raw_role = manifest.get("role")
        mapped = role_mappings.get(raw_role) if isinstance(raw_role, str) else None
        role_id = mapped if isinstance(mapped, str) and mapped else "unmapped"
        bucket = role_runs.setdefault(
            role_id,
            {"total": 0, "succeeded": 0, "failed": 0, "active": 0},
        )
        bucket["total"] += 1
        if status == "succeeded":
            bucket["succeeded"] += 1
        elif status == "failed":
            bucket["failed"] += 1
        if active:
            bucket["active"] += 1

        if len(recent) < max(1, int(limit)):
            recent.append(
                {
                    "role_id": role_id,
                    "status": status,
                    "output_valid": manifest.get("output_valid") is True,
                    "is_stale": stale,
                    "started_at": _bounded_iso_timestamp(manifest.get("started_at")),
                    "completed_at": _bounded_iso_timestamp(
                        manifest.get("completed_at")
                    ),
                }
            )

    result.update(
        {
            "available": bool(records) or not had_invalid_manifest,
            "role_runs": dict(sorted(role_runs.items())),
            "recent": recent,
            "error": (
                "role_runs_truncated"
                if scan_truncated
                else "invalid_run_manifest" if had_invalid_manifest else None
            ),
        }
    )
    return result


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        projected = float(value)
    except (OverflowError, ValueError):
        return None
    return projected if math.isfinite(projected) else None


def _quota_bucket(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, Mapping):
        return None
    used = _finite_number(value.get("used_percent"))
    if used is None:
        return None
    used = max(0.0, min(100.0, used))
    result: dict[str, Any] = {
        "used_percent": used,
        "remaining_percent": 100.0 - used,
    }
    window = _finite_number(value.get("window_minutes"))
    if window is not None and window.is_integer() and 1 <= window <= 525_600:
        result["window_minutes"] = int(window)
    resets_at = _finite_number(value.get("resets_at"))
    if resets_at is not None and 0 <= resets_at <= 10_000_000_000:
        result["resets_at"] = int(resets_at) if resets_at.is_integer() else resets_at
    return result


def _bounded_string(value: Any, maximum: int) -> str | None:
    if not isinstance(value, str):
        return None
    projected = value.strip()
    if not projected or len(projected) > maximum:
        return None
    return projected


def _open_relative_directory(
    root_descriptor: int, relative_parts: tuple[str, ...]
) -> int:
    flags = (
        os.O_RDONLY
        | os.O_DIRECTORY
        | os.O_NOFOLLOW
        | getattr(os, "O_CLOEXEC", 0)
    )
    descriptor = os.dup(root_descriptor)
    try:
        for part in relative_parts:
            child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        return descriptor
    except Exception:
        os.close(descriptor)
        raise


def _open_relative_quota_file(
    root_descriptor: int, relative_parts: tuple[str, ...]
) -> tuple[int, os.stat_result]:
    if not relative_parts:
        raise OSError("missing quota path")
    directory_descriptor = _open_relative_directory(
        root_descriptor, relative_parts[:-1]
    )
    file_descriptor: int | None = None
    try:
        flags = (
            os.O_RDONLY
            | os.O_NOFOLLOW
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NONBLOCK", 0)
        )
        file_descriptor = os.open(
            relative_parts[-1], flags, dir_fd=directory_descriptor
        )
        opened = os.fstat(file_descriptor)
        if (
            not stat.S_ISREG(opened.st_mode)
            or opened.st_size > _MAX_QUOTA_FILE_BYTES
        ):
            raise OSError("invalid quota log object")
        return file_descriptor, opened
    except Exception:
        if file_descriptor is not None:
            os.close(file_descriptor)
        raise
    finally:
        os.close(directory_descriptor)


def _discover_open_quota_files(
    sessions: Path,
    root_descriptor: int,
    file_limit: int,
) -> tuple[list[tuple[int, float, int]], bool, bool, bool]:
    selected: list[tuple[int, int, int, float, int]] = []
    directories: list[tuple[str, ...]] = [()]
    visited = 0
    sequence = 0
    truncated = False
    had_invalid = False
    selection_truncated = False
    discovery_limit = min(
        max(1, int(_MAX_QUOTA_DISCOVERY_ENTRIES)),
        max(64, file_limit * 8),
    )

    try:
        while directories and not truncated:
            relative_directory = directories.pop()
            directory_descriptor: int | None = None
            try:
                directory_descriptor = _open_relative_directory(
                    root_descriptor, relative_directory
                )
                with os.scandir(directory_descriptor) as entries:
                    for entry in entries:
                        visited += 1
                        if visited > discovery_limit:
                            truncated = True
                            break
                        relative = relative_directory + (entry.name,)
                        if entry.is_symlink():
                            had_invalid = True
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            directories.append(relative)
                            continue
                        if (
                            not entry.is_file(follow_symlinks=False)
                            or not entry.name.lower().endswith(".jsonl")
                        ):
                            continue
                        candidate = sessions.joinpath(*relative)
                        if candidate.is_symlink():
                            had_invalid = True
                            continue
                        try:
                            descriptor, opened = _open_relative_quota_file(
                                root_descriptor, relative
                            )
                        except OSError:
                            had_invalid = True
                            continue
                        sequence += 1
                        item = (
                            opened.st_mtime_ns,
                            sequence,
                            descriptor,
                            opened.st_mtime,
                            opened.st_size,
                        )
                        if len(selected) < file_limit:
                            heapq.heappush(selected, item)
                        else:
                            selection_truncated = True
                            if item[:2] > selected[0][:2]:
                                displaced = heapq.heapreplace(selected, item)
                                os.close(displaced[2])
                            else:
                                os.close(descriptor)
            except OSError:
                had_invalid = True
            finally:
                if directory_descriptor is not None:
                    os.close(directory_descriptor)
    except Exception:
        for _, _, descriptor, _, _ in selected:
            os.close(descriptor)
        raise

    ordered = sorted(selected, key=lambda item: item[:2], reverse=True)
    return [
        (descriptor, mtime, size)
        for _, _, descriptor, mtime, size in ordered
    ], truncated, had_invalid, selection_truncated


def _read_open_quota_file(descriptor: int, maximum: int | None = None) -> bytes:
    read_limit = _MAX_QUOTA_FILE_BYTES
    request_limited = False
    if maximum is not None:
        remaining = max(0, int(maximum))
        request_limited = remaining <= read_limit
        read_limit = min(read_limit, remaining)
    os.lseek(descriptor, 0, os.SEEK_SET)
    chunks: list[bytes] = []
    total = 0
    while total <= read_limit:
        chunk = os.read(
            descriptor,
            min(65_536, read_limit + 1 - total),
        )
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    if total > read_limit:
        if request_limited:
            raise _QuotaBudgetExceeded("quota request byte budget exceeded")
        raise _QuotaFileLimitExceeded("quota log per-file byte limit exceeded")
    return b"".join(chunks)


def read_codex_quota_snapshot(
    *, codex_home: Path, max_files: int = 2_500
) -> dict[str, Any]:
    """Read only aggregate rate-limit fields from optional local session logs."""

    result: dict[str, Any] = {
        "available": False,
        "source": "codex_quota",
        "models": [],
        "error": None,
    }
    sessions = Path(codex_home).expanduser() / "sessions"
    if not sessions.is_dir() or sessions.is_symlink():
        result["error"] = "codex_sessions_missing"
        return result
    root_descriptor: int | None = None
    try:
        requested_file_limit = min(max(1, int(max_files)), _MAX_QUOTA_FILES)
        open_file_budget = max(2, int(_MAX_QUOTA_OPEN_FILES))
        file_limit = min(
            requested_file_limit,
            open_file_budget - 1,
        )
        sessions, root_descriptor = _open_directory_snapshot(sessions)
        (
            opened_files,
            discovery_truncated,
            had_invalid,
            selection_truncated,
        ) = _discover_open_quota_files(sessions, root_descriptor, file_limit)
    except (OSError, RuntimeError, ValueError, OverflowError):
        result["error"] = "codex_snapshot_unavailable"
        return result
    finally:
        if root_descriptor is not None:
            os.close(root_descriptor)

    latest: dict[str, dict[str, Any]] = {}
    total_bytes = 0
    total_records = 0
    budget_limited = selection_truncated
    open_descriptors = {descriptor for descriptor, _, _ in opened_files}
    stop_processing = False
    try:
        for descriptor, opened_mtime, opened_size in opened_files:
            if stop_processing:
                break
            try:
                if (
                    opened_size > _MAX_QUOTA_TOTAL_BYTES
                    or total_bytes > _MAX_QUOTA_TOTAL_BYTES - opened_size
                ):
                    budget_limited = True
                    stop_processing = True
                    continue
                remaining_bytes = _MAX_QUOTA_TOTAL_BYTES - total_bytes
                raw = _read_open_quota_file(descriptor, remaining_bytes)
                total_bytes += len(raw)
            except (_QuotaBudgetExceeded, _QuotaFileLimitExceeded):
                budget_limited = True
                stop_processing = True
                continue
            except OSError:
                had_invalid = True
                continue
            finally:
                os.close(descriptor)
                open_descriptors.discard(descriptor)

            current_model: str | None = None
            lines = raw.decode("utf-8", errors="replace").splitlines()
            for line in lines:
                if not line.strip():
                    continue
                total_records += 1
                if total_records > max(1, int(_MAX_QUOTA_TOTAL_RECORDS)):
                    budget_limited = True
                    stop_processing = True
                    break
                try:
                    record = json.loads(line)
                except (ValueError, RecursionError):
                    had_invalid = True
                    continue
                if not isinstance(record, Mapping):
                    had_invalid = True
                    continue
                payload = record.get("payload")
                if not isinstance(payload, Mapping):
                    payload = {}
                if record.get("type") == "turn_context":
                    value = payload.get("model") or payload.get("model_slug")
                    projected_model = _bounded_string(value, _MAX_MODEL_LENGTH)
                    if projected_model is not None:
                        current_model = projected_model
                limits = payload.get("rate_limits") or payload.get("rateLimits")
                if not isinstance(limits, Mapping):
                    continue
                primary = _quota_bucket(limits.get("primary"))
                secondary = _quota_bucket(limits.get("secondary"))
                if primary is None and secondary is None:
                    continue
                model = next(
                    (
                        projected
                        for candidate in (
                            limits.get("model"),
                            payload.get("model"),
                            current_model,
                        )
                        if (
                            projected := _bounded_string(candidate, _MAX_MODEL_LENGTH)
                        )
                        is not None
                    ),
                    "unknown",
                )
                if (
                    model not in latest
                    and len(latest) >= max(1, int(_MAX_QUOTA_INTERNAL_MODELS))
                ):
                    budget_limited = True
                    continue
                observed_at = next(
                    (
                        projected
                        for candidate in (
                            record.get("timestamp"),
                            payload.get("timestamp"),
                        )
                        if (
                            projected := _bounded_string(
                                candidate, _MAX_TIMESTAMP_LENGTH
                            )
                        )
                        is not None
                        and _iso_timestamp(projected) is not None
                    ),
                    None,
                )
                observed_timestamp = _iso_timestamp(observed_at) or opened_mtime
                previous = latest.get(model)
                if (
                    previous is not None
                    and previous["_observed_timestamp"] > observed_timestamp
                ):
                    continue
                plan_type = next(
                    (
                        projected
                        for candidate in (
                            limits.get("plan_type"),
                            limits.get("plan"),
                        )
                        if (
                            projected := _bounded_string(
                                candidate, _MAX_PLAN_TYPE_LENGTH
                            )
                        )
                        is not None
                    ),
                    None,
                )
                latest[model] = {
                    "model": model,
                    "plan_type": plan_type,
                    "observed_at": observed_at,
                    "primary": primary,
                    "secondary": secondary,
                    "_observed_timestamp": observed_timestamp,
                }
    finally:
        for descriptor in open_descriptors:
            os.close(descriptor)

    models: list[dict[str, Any]] = []
    for snapshot in latest.values():
        snapshot = dict(snapshot)
        snapshot.pop("_observed_timestamp", None)
        models.append(snapshot)
    models.sort(
        key=lambda item: (
            min(
                [
                    bucket["remaining_percent"]
                    for bucket in (item.get("primary"), item.get("secondary"))
                    if isinstance(bucket, Mapping)
                ]
                or [101.0]
            ),
            item["model"],
        )
    )
    model_limit = max(1, int(_MAX_QUOTA_MODELS))
    if len(models) > model_limit:
        budget_limited = True
    models = models[:model_limit]
    result["models"] = models
    result["available"] = bool(models) or not (
        discovery_truncated or had_invalid or budget_limited
    )
    if discovery_truncated:
        result["error"] = "codex_discovery_truncated"
    elif had_invalid or budget_limited:
        result["error"] = "codex_snapshot_partial"
    return result
