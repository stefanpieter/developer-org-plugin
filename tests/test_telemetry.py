from __future__ import annotations

import importlib.util
import json
import math
import os
import sqlite3
import sys
import tracemalloc
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
TELEMETRY_PATH = REPO_ROOT / "dashboard" / "telemetry.py"


def load_telemetry():
    module_name = "developer_org_plugin_telemetry_test"
    spec = importlib.util.spec_from_file_location(module_name, TELEMETRY_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def make_session_db(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            model_config TEXT,
            parent_session_id TEXT,
            started_at REAL NOT NULL,
            ended_at REAL,
            input_tokens INTEGER DEFAULT 0,
            output_tokens INTEGER DEFAULT 0,
            cache_read_tokens INTEGER DEFAULT 0,
            cache_write_tokens INTEGER DEFAULT 0,
            reasoning_tokens INTEGER DEFAULT 0
        );
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT,
            tool_calls TEXT,
            timestamp REAL NOT NULL
        );
        """
    )
    connection.execute(
        "INSERT INTO sessions (id, model_config, parent_session_id, started_at, ended_at) VALUES (?, ?, ?, ?, ?)",
        ("parent-private-id", "{}", None, 100.0, 200.0),
    )
    calls = [
        {
            "type": "function",
            "function": {
                "name": "delegate_task",
                "arguments": json.dumps({"goal": "confidential launch wording"}),
            },
        }
    ]
    connection.execute(
        "INSERT INTO messages (session_id, role, content, tool_calls, timestamp) VALUES (?, ?, ?, ?, ?)",
        (
            "parent-private-id",
            "assistant",
            "private transcript body",
            json.dumps(calls),
            110.0,
        ),
    )
    children = [
        (
            "child-private-one",
            {"delegated_role": "Builder", "execution_mode": "delegated"},
            None,
            20,
            5,
            2,
        ),
        (
            "child-private-two",
            {"session_metadata": {"delegated_role": "Internal Alias"}},
            180.0,
            10,
            2,
            1,
        ),
    ]
    for session_id, model_config, ended_at, input_tokens, output_tokens, reasoning_tokens in children:
        connection.execute(
            """
            INSERT INTO sessions
              (id, model_config, parent_session_id, started_at, ended_at,
               input_tokens, output_tokens, reasoning_tokens)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                json.dumps(model_config),
                "parent-private-id",
                120.0,
                ended_at,
                input_tokens,
                output_tokens,
                reasoning_tokens,
            ),
        )
    connection.commit()
    connection.close()


def test_delegate_metrics_are_aggregate_mapped_and_read_only(tmp_path: Path):
    telemetry = load_telemetry()
    database = tmp_path / "state.db"
    make_session_db(database)

    result = telemetry.collect_delegate_metrics(
        db_path=database,
        role_mappings={"Builder": "application-developer"},
        days=None,
    )

    assert result == {
        "available": True,
        "source": "session_db",
        "window_days": None,
        "delegate_calls": 1,
        "sessions_with_delegate_calls": 1,
        "child_sessions": 2,
        "active_child_sessions": 1,
        "unattributed_child_sessions": 0,
        "unmapped_child_sessions": 1,
        "role_sessions": {"application-developer": 1, "unmapped": 1},
        "token_totals": {
            "input": 30,
            "output": 7,
            "cache_read": 0,
            "cache_write": 0,
            "reasoning": 3,
            "total": 40,
        },
        "error": None,
    }
    encoded = json.dumps(result)
    assert "private transcript body" not in encoded
    assert "confidential launch wording" not in encoded
    assert "parent-private-id" not in encoded
    assert "child-private-one" not in encoded
    assert "Internal Alias" not in encoded
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 3
        assert connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 1


def test_delegate_message_row_cap_marks_retained_counts_partial(tmp_path: Path):
    telemetry = load_telemetry()
    database = tmp_path / "state.db"
    make_session_db(database)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT INTO messages (session_id, role, content, tool_calls, timestamp) VALUES (?, ?, ?, ?, ?)",
            (
                "second-parent",
                "assistant",
                None,
                json.dumps([{"function": {"name": "delegate_task"}}]),
                111.0,
            ),
        )
    setattr(telemetry, "_MAX_DELEGATE_MESSAGE_ROWS", 1)

    result = telemetry.collect_delegate_metrics(
        db_path=database,
        role_mappings={"Builder": "application-developer"},
        days=None,
    )

    assert result["available"] is True
    assert result["delegate_calls"] == 1
    assert result["sessions_with_delegate_calls"] == 1
    assert result["error"] == "session_db_partial"


def test_delegate_child_row_cap_marks_retained_counts_partial(tmp_path: Path):
    telemetry = load_telemetry()
    database = tmp_path / "state.db"
    make_session_db(database)
    setattr(telemetry, "_MAX_DELEGATE_ROWS", 1)

    result = telemetry.collect_delegate_metrics(
        db_path=database,
        role_mappings={"Builder": "application-developer"},
        days=None,
    )

    assert result["available"] is True
    assert result["child_sessions"] == 1
    assert result["token_totals"]["total"] == 13
    assert result["error"] == "session_db_partial"


@pytest.mark.parametrize(
    ("tool_calls_case", "expected_delegate_calls"),
    [
        ("truncated", 2),
        ("invalid", 0),
        ("invalid-shape", 0),
        ("oversized", 0),
    ],
)
def test_delegate_tool_call_omissions_mark_retained_counts_partial(
    tmp_path: Path,
    tool_calls_case: str,
    expected_delegate_calls: int,
):
    telemetry = load_telemetry()
    database = tmp_path / "state.db"
    make_session_db(database)
    delegate_call = {"function": {"name": "delegate_task"}}
    if tool_calls_case == "truncated":
        setattr(telemetry, "_MAX_TOOL_CALLS_PER_MESSAGE", 2)
        tool_calls = json.dumps([delegate_call, delegate_call, delegate_call])
    elif tool_calls_case == "invalid":
        tool_calls = "{not-json"
    elif tool_calls_case == "invalid-shape":
        tool_calls = json.dumps({"unexpected": "shape"})
    else:
        tool_calls = "[]" + (" " * telemetry._MAX_JSON_FIELD_BYTES)
    connection = sqlite3.connect(database)
    connection.execute("UPDATE messages SET tool_calls = ?", (tool_calls,))
    connection.commit()
    connection.close()

    result = telemetry.collect_delegate_metrics(
        db_path=database,
        role_mappings={"Builder": "application-developer"},
        days=None,
    )

    assert result["available"] is True
    assert result["delegate_calls"] == expected_delegate_calls
    assert result["error"] == "session_db_partial"


def test_delegate_oversized_session_id_marks_unique_session_count_partial(
    tmp_path: Path,
):
    telemetry = load_telemetry()
    database = tmp_path / "state.db"
    make_session_db(database)
    connection = sqlite3.connect(database)
    connection.execute(
        "UPDATE messages SET session_id = ?",
        ("s" * (telemetry._MAX_IDENTIFIER_BYTES + 1),),
    )
    connection.commit()
    connection.close()

    result = telemetry.collect_delegate_metrics(
        db_path=database,
        role_mappings={"Builder": "application-developer"},
        days=None,
    )

    assert result["available"] is True
    assert result["delegate_calls"] == 1
    assert result["sessions_with_delegate_calls"] == 0
    assert result["error"] == "session_db_partial"


def test_standalone_run_summary_maps_roles_without_exposing_manifest_paths(tmp_path: Path):
    telemetry = load_telemetry()
    runs_root = tmp_path / "runs"
    first = runs_root / "run-one"
    second = runs_root / "run-two"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    (first / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": "private-run-one",
                "status": "succeeded",
                "role": "Reviewer",
                "packet_path": "private/packet/one.md",
                "output_path": "private/output/one.md",
                "session_id": "private-session-one",
                "output_valid": True,
                "started_at": "2027-01-15T08:00:00Z",
                "completed_at": "2027-01-15T08:03:00Z",
                "heartbeat_at": "2027-01-15T08:03:00Z",
                "errors": [],
            }
        ),
        encoding="utf-8",
    )
    (second / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": "private-run-two",
                "status": "running",
                "role": "Unpublished Specialist",
                "packet_path": "private/packet/two.md",
                "output_path": "private/output/two.md",
                "session_id": "private-session-two",
                "output_valid": False,
                "started_at": "2027-01-15T09:00:00Z",
                "completed_at": None,
                "heartbeat_at": "2027-01-15T09:00:00Z",
                "errors": ["private filesystem detail"],
            }
        ),
        encoding="utf-8",
    )

    result = telemetry.read_standalone_run_summary(
        runs_root=runs_root,
        role_mappings={"Reviewer": "quality-reviewer"},
        limit=5,
        now=1_800_003_800.0,
    )

    assert result == {
        "available": True,
        "source": "standalone_runs",
        "counts": {
            "starting": 0,
            "running": 1,
            "succeeded": 1,
            "failed": 0,
            "other": 0,
            "active": 1,
            "stale": 1,
        },
        "role_runs": {
            "quality-reviewer": {"total": 1, "succeeded": 1, "failed": 0, "active": 0},
            "unmapped": {"total": 1, "succeeded": 0, "failed": 0, "active": 1},
        },
        "recent": [
            {
                "role_id": "unmapped",
                "status": "running",
                "output_valid": False,
                "is_stale": True,
                "started_at": "2027-01-15T09:00:00Z",
                "completed_at": None,
            },
            {
                "role_id": "quality-reviewer",
                "status": "succeeded",
                "output_valid": True,
                "is_stale": False,
                "started_at": "2027-01-15T08:00:00Z",
                "completed_at": "2027-01-15T08:03:00Z",
            },
        ],
        "error": None,
    }
    encoded = json.dumps(result)
    for private_value in (
        "private-run-one",
        "private-session-one",
        "private/packet/one.md",
        "private filesystem detail",
        "Unpublished Specialist",
    ):
        assert private_value not in encoded


def test_standalone_empty_directory_is_available_measured_zero(tmp_path: Path):
    telemetry = load_telemetry()
    runs_root = tmp_path / "runs"
    runs_root.mkdir()

    result = telemetry.read_standalone_run_summary(
        runs_root=runs_root.resolve(),
        role_mappings={},
    )

    assert result == {
        "available": True,
        "source": "standalone_runs",
        "counts": {
            "starting": 0,
            "running": 0,
            "succeeded": 0,
            "failed": 0,
            "other": 0,
            "active": 0,
            "stale": 0,
        },
        "role_runs": {},
        "recent": [],
        "error": None,
    }


def test_standalone_manifest_scan_cap_marks_retained_counts_truncated(tmp_path: Path):
    telemetry = load_telemetry()
    runs_root = tmp_path / "runs"
    for index in range(3):
        run_dir = runs_root / f"run-{index}"
        run_dir.mkdir(parents=True)
        (run_dir / "manifest.json").write_text(
            json.dumps({"status": "succeeded", "role": "Reviewer"}),
            encoding="utf-8",
        )
    setattr(telemetry, "_MAX_STANDALONE_MANIFESTS", 2)

    result = telemetry.read_standalone_run_summary(
        runs_root=runs_root,
        role_mappings={"Reviewer": "quality-reviewer"},
    )

    assert result["available"] is True
    assert result["counts"]["succeeded"] == 2
    assert result["role_runs"]["quality-reviewer"]["total"] == 2
    assert result["error"] == "role_runs_truncated"


def test_codex_quota_snapshot_returns_only_rate_limit_aggregates(tmp_path: Path):
    telemetry = load_telemetry()
    session_dir = tmp_path / "sessions" / "2027" / "01" / "15"
    session_dir.mkdir(parents=True)
    (session_dir / "sample.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "turn_context",
                        "payload": {
                            "model": "gpt-demo",
                            "authorization": "private-token-value",
                        },
                    }
                ),
                json.dumps(
                    {
                        "timestamp": "2027-01-15T09:02:00Z",
                        "type": "token_count",
                        "payload": {
                            "message": "private request body",
                            "rate_limits": {
                                "primary": {
                                    "used_percent": 64,
                                    "window_minutes": 300,
                                    "resets_at": 1_800_010_000,
                                },
                                "secondary": {
                                    "used_percent": 25,
                                    "window_minutes": 10_080,
                                    "resets_at": 1_800_600_000,
                                },
                                "plan_type": "standard",
                            },
                        },
                    }
                ),
            ]
        ),
        encoding="utf-8",
    )

    result = telemetry.read_codex_quota_snapshot(codex_home=tmp_path)

    assert result == {
        "available": True,
        "source": "codex_quota",
        "models": [
            {
                "model": "gpt-demo",
                "plan_type": "standard",
                "observed_at": "2027-01-15T09:02:00Z",
                "primary": {
                    "used_percent": 64.0,
                    "remaining_percent": 36.0,
                    "window_minutes": 300,
                    "resets_at": 1_800_010_000,
                },
                "secondary": {
                    "used_percent": 25.0,
                    "remaining_percent": 75.0,
                    "window_minutes": 10_080,
                    "resets_at": 1_800_600_000,
                },
            }
        ],
        "error": None,
    }
    encoded = json.dumps(result)
    assert "private-token-value" not in encoded
    assert "private request body" not in encoded
    assert "sample.jsonl" not in encoded
    assert str(tmp_path) not in encoded


def test_codex_empty_sessions_directory_is_available_measured_zero(tmp_path: Path):
    telemetry = load_telemetry()
    codex_home = tmp_path / "codex"
    (codex_home / "sessions").mkdir(parents=True)

    result = telemetry.read_codex_quota_snapshot(codex_home=codex_home.resolve())

    assert result == {
        "available": True,
        "source": "codex_quota",
        "models": [],
        "error": None,
    }


def test_codex_public_model_cap_marks_retained_snapshot_partial(tmp_path: Path):
    telemetry = load_telemetry()
    session_dir = tmp_path / "sessions"
    session_dir.mkdir()
    setattr(telemetry, "_MAX_QUOTA_MODELS", 2)
    records = [
        {
            "type": "token_count",
            "payload": {
                "rate_limits": {
                    "model": f"model-{index}",
                    "primary": {"used_percent": 1},
                }
            },
        }
        for index in range(3)
    ]
    (session_dir / "quota.jsonl").write_text(
        "\n".join(json.dumps(record) for record in records),
        encoding="utf-8",
    )

    result = telemetry.read_codex_quota_snapshot(codex_home=tmp_path)

    assert result["available"] is True
    assert [model["model"] for model in result["models"]] == ["model-0", "model-1"]
    assert result["error"] == "codex_snapshot_partial"


def test_codex_quota_omits_malformed_nested_values_and_bounds_models(tmp_path: Path):
    telemetry = load_telemetry()
    session_dir = tmp_path / "sessions" / "2027" / "01" / "15"
    session_dir.mkdir(parents=True)
    sentinel = "PRIVATE-QUOTA-SENTINEL"
    records = [
        {
            "timestamp": "2027-01-15T09:02:00Z",
            "type": "token_count",
            "payload": {
                "rate_limits": {
                    "model": sentinel + ("x" * 300),
                    "plan_type": sentinel + ("y" * 300),
                    "primary": {
                        "used_percent": 64,
                        "window_minutes": 10**400,
                        "resets_at": [sentinel],
                    },
                    "secondary": {
                        "used_percent": True,
                        "window_minutes": sentinel,
                        "resets_at": {"private": sentinel},
                    },
                }
            },
        }
    ]
    records.extend(
        {
            "timestamp": "2027-01-15T09:01:00Z",
            "type": "token_count",
            "payload": {
                "rate_limits": {
                    "model": f"model-{index:03d}",
                    "primary": {"used_percent": 125 if index == 0 else 1},
                }
            },
        }
        for index in range(120)
    )
    (session_dir / "sample.jsonl").write_text(
        "\n".join(json.dumps(record) for record in records),
        encoding="utf-8",
    )

    result = telemetry.read_codex_quota_snapshot(codex_home=tmp_path)

    assert result["available"] is True
    assert len(result["models"]) == 100
    malformed = next(model for model in result["models"] if model["model"] == "unknown")
    assert malformed == {
        "model": "unknown",
        "plan_type": None,
        "observed_at": "2027-01-15T09:02:00Z",
        "primary": {"used_percent": 64.0, "remaining_percent": 36.0},
        "secondary": None,
    }
    clamped = next(model for model in result["models"] if model["model"] == "model-000")
    assert clamped["primary"] == {
        "used_percent": 100.0,
        "remaining_percent": 0.0,
    }
    assert sentinel not in json.dumps(result)


def test_aggregate_telemetry_omits_malformed_manifest_strings(tmp_path: Path):
    telemetry = load_telemetry()
    sentinel = "PRIVATE-MANIFEST-TIMESTAMP-SENTINEL"
    run_dir = tmp_path / "runs" / "one"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "status": "succeeded",
                "role": "Reviewer",
                "output_valid": True,
                "started_at": sentinel,
                "completed_at": sentinel * 100,
                "heartbeat_at": "2027-01-15T09:00:00Z",
            }
        ),
        encoding="utf-8",
    )

    result = telemetry.read_standalone_run_summary(
        runs_root=tmp_path / "runs",
        role_mappings={"Reviewer": "quality-reviewer"},
        limit=8,
        now=1_800_003_800.0,
    )

    assert sentinel not in json.dumps(result)
    assert result["recent"][0]["started_at"] is None
    assert result["recent"][0]["completed_at"] is None


@pytest.mark.parametrize(
    "attack",
    ["parent-symlink", "pathname-replacement", "manifest-cardinality"],
)
def test_standalone_summary_rejects_symlinked_run_directory(
    tmp_path: Path, monkeypatch, attack: str
):
    telemetry = load_telemetry()
    sentinel = "PRIVATE-STANDALONE-RUN-SENTINEL"
    runs_root = tmp_path / "runs"
    runs_root.mkdir()
    swapped = False

    def manifest(started_at: str = "2027-01-15T09:00:00Z"):
        return {
            "status": "succeeded",
            "role": "Reviewer",
            "output_valid": True,
            "started_at": started_at,
            "completed_at": started_at,
            "heartbeat_at": "2027-01-15T09:00:00Z",
        }

    if attack == "parent-symlink":
        outside_run = tmp_path / "outside-run"
        outside_run.mkdir()
        (outside_run / "manifest.json").write_text(
            json.dumps(manifest(sentinel)), encoding="utf-8"
        )
        (runs_root / "linked-run").symlink_to(
            outside_run, target_is_directory=True
        )
    elif attack == "pathname-replacement":
        run_dir = runs_root / "one"
        run_dir.mkdir()
        manifest_path = run_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest()), encoding="utf-8")
        outside_manifest = tmp_path / "outside-manifest.json"
        outside_manifest.write_text(
            json.dumps(manifest(sentinel)), encoding="utf-8"
        )
        original_is_file = Path.is_file
        def swap_after_file_check(path: Path):
            nonlocal swapped
            result = original_is_file(path)
            if path == manifest_path and result and not swapped:
                manifest_path.unlink()
                manifest_path.symlink_to(outside_manifest)
                swapped = True
            return result

        monkeypatch.setattr(Path, "is_file", swap_after_file_check)
    else:
        setattr(telemetry, "_MAX_STANDALONE_MANIFESTS", 2)
        for index in range(3):
            run_dir = runs_root / f"run-{index}"
            run_dir.mkdir()
            (run_dir / "manifest.json").write_text(
                json.dumps(manifest()), encoding="utf-8"
            )

    result = telemetry.read_standalone_run_summary(
        runs_root=runs_root,
        role_mappings={"Reviewer": "quality-reviewer"},
        limit=8,
        now=1_800_003_800.0,
    )

    if attack == "manifest-cardinality":
        assert sum(bucket["total"] for bucket in result["role_runs"].values()) <= 2
    else:
        assert result["available"] is False
        if attack == "pathname-replacement":
            assert swapped is True
    assert sentinel not in json.dumps(result)


@pytest.mark.parametrize(
    "numeric_case",
    [
        "nonfinite",
        "negative",
        "oversized",
        "fractional",
        "accumulation",
        "row-cardinality",
    ],
)
def test_delegate_numeric_projection_handles_nonfinite_and_negative_values(
    tmp_path: Path, numeric_case: str
):
    telemetry = load_telemetry()
    database = tmp_path / "state.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            model_config TEXT,
            parent_session_id TEXT,
            started_at REAL NOT NULL,
            ended_at REAL,
            input_tokens,
            output_tokens,
            cache_read_tokens,
            cache_write_tokens,
            reasoning_tokens
        );
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            tool_calls TEXT,
            timestamp REAL NOT NULL
        );
        """
    )
    values = {
        "nonfinite": [(math.inf, 0, 0, 0, 0)],
        "negative": [(-1, 0, 0, 0, 0)],
        "oversized": [(str(2**100), 0, 0, 0, 0)],
        "fractional": [(1.5, 0, 0, 0, 0)],
        "accumulation": [
            (9_223_372_036_854_775_807, 0, 0, 0, 0),
            (1, 0, 0, 0, 0),
        ],
        "row-cardinality": [(1, 0, 0, 0, 0)] * 3,
    }[numeric_case]
    if numeric_case == "row-cardinality":
        setattr(telemetry, "_MAX_DELEGATE_ROWS", 2)
        setattr(telemetry, "_MAX_DELEGATE_MESSAGE_ROWS", 2)
    for index, token_values in enumerate(values):
        connection.execute(
            """
            INSERT INTO sessions
              (id, model_config, parent_session_id, started_at, ended_at,
               input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
               reasoning_tokens)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"child-{index}",
                json.dumps({"delegated_role": "Developer"}),
                "parent",
                100.0 + index,
                200.0 + index,
                *token_values,
            ),
        )
        if numeric_case == "row-cardinality":
            connection.execute(
                "INSERT INTO messages (session_id, tool_calls, timestamp) VALUES (?, ?, ?)",
                (
                    f"parent-{index}",
                    json.dumps(
                        [{"function": {"name": "delegate_task", "arguments": "{}"}}]
                    ),
                    100.0 + index,
                ),
            )
    connection.commit()
    connection.close()

    result = telemetry.collect_delegate_metrics(
        db_path=database,
        role_mappings={"Developer": "developer"},
        days=None,
    )

    if numeric_case == "row-cardinality":
        assert result["available"] is True
        assert result["child_sessions"] <= 2
        assert result["delegate_calls"] <= 2
    else:
        assert result["available"] is False
        assert result["error"] == "session_db_unavailable"
        assert all(value == 0 for value in result["token_totals"].values())
    assert all(
        isinstance(value, int) and 0 <= value <= 9_223_372_036_854_775_807
        for value in result["token_totals"].values()
    )


@pytest.mark.parametrize(
    "attack",
    [
        "final-path-symlink",
        "intermediate-directory-symlink",
        "rotation-delete",
        "parse-error",
    ],
)
def test_quota_reader_uses_contained_opened_files_during_replacement_and_rotation(
    tmp_path: Path, monkeypatch, attack: str
):
    telemetry = load_telemetry()
    sessions = tmp_path / "sessions"
    log_directory = sessions / "day"
    log_directory.mkdir(parents=True)
    log_path = log_directory / "current.jsonl"
    safe_model = "rotation-model" if attack == "rotation-delete" else "safe-model"
    log_path.write_text(
        json.dumps(
            {
                "type": "token_count",
                "payload": {
                    "rate_limits": {
                        "model": safe_model,
                        "primary": {"used_percent": 25},
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    changed = False
    sentinel = "PRIVATE-QUOTA-PATH-RACE-SENTINEL"

    if attack in {"final-path-symlink", "intermediate-directory-symlink"}:
        outside_directory = tmp_path / "outside"
        outside_directory.mkdir()
        outside_log = outside_directory / "current.jsonl"
        outside_log.write_text(
            json.dumps(
                {
                    "timestamp": "2027-01-15T09:00:00Z",
                    "type": "token_count",
                    "payload": {
                        "rate_limits": {
                            "model": sentinel,
                            "plan_type": sentinel,
                            "primary": {"used_percent": 75},
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        original_is_symlink = Path.is_symlink

        def replace_after_symlink_check(path: Path):
            nonlocal changed
            result = original_is_symlink(path)
            if path == log_path and not result and not changed:
                if attack == "final-path-symlink":
                    log_path.unlink()
                    log_path.symlink_to(outside_log)
                else:
                    safe_directory = sessions / "day-safe"
                    log_directory.rename(safe_directory)
                    log_directory.symlink_to(outside_directory, target_is_directory=True)
                changed = True
            return result

        monkeypatch.setattr(Path, "is_symlink", replace_after_symlink_check)
    elif attack == "rotation-delete":
        original_read_text = Path.read_text
        original_os_read = telemetry.os.read

        def delete_after_path_read(path: Path, *args, **kwargs):
            nonlocal changed
            content = original_read_text(path, *args, **kwargs)
            if path == log_path and not changed:
                log_path.unlink()
                changed = True
            return content

        def delete_after_descriptor_read(descriptor: int, amount: int):
            nonlocal changed
            content = original_os_read(descriptor, amount)
            if content and not changed:
                log_path.unlink()
                changed = True
            return content

        monkeypatch.setattr(Path, "read_text", delete_after_path_read)
        monkeypatch.setattr(telemetry.os, "read", delete_after_descriptor_read)
    else:
        log_path.write_text("{not-json\n", encoding="utf-8")
        changed = True

    result = telemetry.read_codex_quota_snapshot(codex_home=tmp_path, max_files=1)

    assert changed is True
    assert sentinel not in json.dumps(result)
    if attack == "rotation-delete":
        assert result["available"] is True
        assert result["models"][0]["model"] == "rotation-model"
    elif attack == "parse-error":
        assert result["available"] is False
        assert result["error"] == "codex_snapshot_partial"


def test_quota_discovery_is_bounded_before_sorting(tmp_path: Path, monkeypatch):
    telemetry = load_telemetry()
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    for index in range(50):
        (sessions / f"quota-{index:03d}.jsonl").write_text(
            json.dumps(
                {
                    "type": "token_count",
                    "payload": {
                        "rate_limits": {
                            "model": f"model-{index:03d}",
                            "primary": {"used_percent": 1},
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
    setattr(telemetry, "_MAX_QUOTA_DISCOVERY_ENTRIES", 8)
    original_scandir = os.scandir
    visited = 0

    class CountingScandir:
        def __init__(self, path):
            self.iterator = original_scandir(path)

        def __enter__(self):
            self.iterator.__enter__()
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return self.iterator.__exit__(exc_type, exc_value, traceback)

        def __iter__(self):
            return self

        def __next__(self):
            nonlocal visited
            entry = next(self.iterator)
            visited += 1
            return entry

        def close(self):
            self.iterator.close()

    monkeypatch.setattr(os, "scandir", CountingScandir)

    result = telemetry.read_codex_quota_snapshot(codex_home=tmp_path, max_files=1)

    assert result["available"] is True
    assert len(result["models"]) == 1
    assert visited <= 10


@pytest.mark.parametrize("sparse_path", ["messages", "children"])
def test_delegate_queries_bound_examined_work_before_predicates(
    tmp_path: Path, sparse_path: str
):
    telemetry = load_telemetry()
    database = tmp_path / "state.db"
    fixture = sqlite3.connect(database)
    fixture.executescript(
        """
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            model_config TEXT,
            parent_session_id TEXT,
            started_at REAL NOT NULL,
            ended_at REAL,
            input_tokens,
            output_tokens,
            cache_read_tokens,
            cache_write_tokens,
            reasoning_tokens
        );
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            tool_calls TEXT,
            timestamp REAL NOT NULL
        );
        """
    )
    delegate_calls = json.dumps(
        [{"function": {"name": "delegate_task", "arguments": "{}"}}]
    )
    if sparse_path == "messages":
        fixture.execute(
            """
            INSERT INTO sessions
              (id, model_config, parent_session_id, started_at, ended_at,
               input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
               reasoning_tokens)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "child",
                json.dumps({"delegated_role": "Developer"}),
                "parent",
                100.0,
                200.0,
                1,
                0,
                0,
                0,
                0,
            ),
        )
        fixture.executemany(
            "INSERT INTO messages (session_id, tool_calls, timestamp) VALUES (?, ?, ?)",
            [(f"unrelated-{index}", "[]", 100.0) for index in range(2_000)],
        )
        fixture.execute(
            "INSERT INTO messages (session_id, tool_calls, timestamp) VALUES (?, ?, ?)",
            ("delegate-parent", delegate_calls, 101.0),
        )
    else:
        fixture.execute(
            "INSERT INTO messages (session_id, tool_calls, timestamp) VALUES (?, ?, ?)",
            ("delegate-parent", delegate_calls, 101.0),
        )
        fixture.executemany(
            """
            INSERT INTO sessions
              (id, model_config, parent_session_id, started_at, ended_at,
               input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
               reasoning_tokens)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (f"parent-{index:05d}", "{}", None, 100.0, 200.0, 0, 0, 0, 0, 0)
                for index in range(2_000)
            ],
        )
        fixture.execute(
            """
            INSERT INTO sessions
              (id, model_config, parent_session_id, started_at, ended_at,
               input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
               reasoning_tokens)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "zz-child",
                json.dumps({"delegated_role": "Developer"}),
                "parent",
                101.0,
                201.0,
                1,
                0,
                0,
                0,
                0,
            ),
        )
    fixture.commit()
    fixture.close()

    setattr(telemetry, "_MAX_DELEGATE_ROWS", 8)
    setattr(telemetry, "_MAX_DELEGATE_MESSAGE_ROWS", 8)
    measured = sqlite3.connect(database)
    steps = 0

    def progress_handler():
        nonlocal steps
        steps += 1
        return 1 if steps > 1_000 else 0

    measured.set_progress_handler(progress_handler, 1)
    setattr(telemetry, "_readonly_session_connection", lambda _path: (measured, lambda: None))
    try:
        result = telemetry.collect_delegate_metrics(
            db_path=database,
            role_mappings={"Developer": "developer"},
            days=None,
        )
    finally:
        measured.set_progress_handler(None, 0)
        measured.close()

    assert result["available"] is True
    assert result["delegate_calls"] == 1
    assert result["child_sessions"] == 1
    assert steps <= 1_000


@pytest.mark.parametrize("reader", ["standalone", "quota"])
def test_telemetry_root_snapshot_rejects_replacement_symlink(
    tmp_path: Path, monkeypatch, reader: str
):
    telemetry = load_telemetry()
    sentinel = "PRIVATE-TELEMETRY-ROOT-SENTINEL"
    if reader == "standalone":
        root = tmp_path / "runs"
        outside = tmp_path / "outside-runs"
        (root / "one").mkdir(parents=True)
        (outside / "one").mkdir(parents=True)
        manifest = {
            "status": "succeeded",
            "role": "ExternalReviewer",
            "output_valid": True,
            "started_at": "2027-01-15T09:00:00Z",
            "completed_at": "2027-01-15T09:01:00Z",
            "heartbeat_at": "2027-01-15T09:01:00Z",
        }
        (outside / "one" / "manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )
    else:
        codex_home = tmp_path / "codex"
        root = codex_home / "sessions"
        outside = tmp_path / "outside-sessions"
        root.mkdir(parents=True)
        outside.mkdir()
        (outside / "quota.jsonl").write_text(
            json.dumps(
                {
                    "type": "token_count",
                    "payload": {
                        "rate_limits": {
                            "model": sentinel,
                            "primary": {"used_percent": 25},
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
    original_is_symlink = Path.is_symlink
    root_checks = 0
    swapped = False

    def replace_root_on_snapshot_check(path: Path):
        nonlocal root_checks, swapped
        result = original_is_symlink(path)
        if path == root:
            root_checks += 1
            if root_checks == 2 and not result and not swapped:
                root.rename(root.with_name(root.name + "-safe"))
                root.symlink_to(outside, target_is_directory=True)
                swapped = True
        return result

    monkeypatch.setattr(Path, "is_symlink", replace_root_on_snapshot_check)

    if reader == "standalone":
        result = telemetry.read_standalone_run_summary(
            runs_root=root,
            role_mappings={"ExternalReviewer": sentinel},
            now=1_800_003_800.0,
        )
    else:
        result = telemetry.read_codex_quota_snapshot(codex_home=codex_home)

    assert swapped is True
    assert sentinel not in json.dumps(result)


def test_delegate_bounds_private_fields_before_streaming_into_python(
    tmp_path: Path,
):
    telemetry = load_telemetry()
    database = tmp_path / "state.db"
    fixture = sqlite3.connect(database)
    fixture.executescript(
        """
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            model_config TEXT,
            parent_session_id TEXT,
            started_at REAL NOT NULL,
            ended_at REAL,
            input_tokens,
            output_tokens,
            cache_read_tokens,
            cache_write_tokens,
            reasoning_tokens
        );
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            tool_calls TEXT,
            timestamp REAL NOT NULL
        );
        """
    )
    private = "PRIVATE-LARGE-FIELD-SENTINEL" + ("x" * 4_000_000)
    fixture.execute(
        "INSERT INTO messages (session_id, tool_calls, timestamp) VALUES (?, ?, ?)",
        (private, json.dumps([]) + (" " * 4_000_000), 101.0),
    )
    fixture.execute(
        """
        INSERT INTO sessions
          (id, model_config, parent_session_id, started_at, ended_at,
           input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
           reasoning_tokens)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "child",
            json.dumps({"delegated_role": "Developer"}) + (" " * 4_000_000),
            private,
            101.0,
            201.0,
            1,
            0,
            0,
            0,
            0,
        ),
    )
    fixture.commit()
    fixture.close()
    raw_connection = sqlite3.connect(database)
    fetchall_used = False
    statements: list[str] = []

    class CursorProxy:
        def __init__(self, cursor):
            self.cursor = cursor

        def __iter__(self):
            return iter(self.cursor)

        def fetchall(self):
            nonlocal fetchall_used
            fetchall_used = True
            return self.cursor.fetchall()

    class ConnectionProxy:
        @property
        def row_factory(self):
            return raw_connection.row_factory

        @row_factory.setter
        def row_factory(self, value):
            raw_connection.row_factory = value

        def execute(self, statement, parameters=()):
            statements.append(statement)
            return CursorProxy(raw_connection.execute(statement, parameters))

    setattr(
        telemetry,
        "_readonly_session_connection",
        lambda _path: (ConnectionProxy(), lambda: None),
    )
    tracemalloc.start()
    try:
        result = telemetry.collect_delegate_metrics(
            db_path=database,
            role_mappings={"Developer": "developer"},
            days=None,
        )
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
        raw_connection.close()

    assert result["available"] is True
    assert fetchall_used is False
    assert all("length(" in statement.lower() for statement in statements)
    assert all("substr(" in statement.lower() for statement in statements)
    assert peak < 12_000_000
    assert "PRIVATE-LARGE-FIELD-SENTINEL" not in json.dumps(result)


def test_quota_enforces_request_wide_memory_model_and_descriptor_budgets(
    tmp_path: Path, monkeypatch
):
    telemetry = load_telemetry()
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    padding = "x" * 750_000
    for index in range(12):
        (sessions / f"quota-{index:02d}.jsonl").write_text(
            json.dumps(
                {
                    "type": "token_count",
                    "payload": {
                        "padding": padding,
                        "rate_limits": {
                            "model": f"model-{index:02d}",
                            "primary": {"used_percent": index},
                        },
                    },
                }
            ),
            encoding="utf-8",
        )
    setattr(telemetry, "_MAX_QUOTA_FILES", 12)
    setattr(telemetry, "_MAX_QUOTA_FILE_BYTES", 1_000_000)
    setattr(telemetry, "_MAX_QUOTA_TOTAL_BYTES", 1_500_000)
    setattr(telemetry, "_MAX_QUOTA_OPEN_FILES", 2)
    setattr(telemetry, "_MAX_QUOTA_TOTAL_RECORDS", 4)
    setattr(telemetry, "_MAX_QUOTA_INTERNAL_MODELS", 2)
    original_open = telemetry._open_relative_quota_file
    original_close = telemetry.os.close
    tracked: set[int] = set()
    peak_open = 0

    def tracked_open(root_descriptor: int, relative_parts: tuple[str, ...]):
        nonlocal peak_open
        descriptor, opened = original_open(root_descriptor, relative_parts)
        tracked.add(descriptor)
        peak_open = max(peak_open, len(tracked))
        return descriptor, opened

    def tracked_close(descriptor: int):
        tracked.discard(descriptor)
        return original_close(descriptor)

    monkeypatch.setattr(telemetry, "_open_relative_quota_file", tracked_open)
    monkeypatch.setattr(telemetry.os, "close", tracked_close)
    tracemalloc.start()
    try:
        result = telemetry.read_codex_quota_snapshot(
            codex_home=tmp_path, max_files=12
        )
        _, peak_memory = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert peak_open <= 2
    assert tracked == set()
    assert peak_memory < 12_000_000
    assert len(result["models"]) <= 2
    assert result["error"] in {
        "codex_snapshot_partial",
        "codex_discovery_truncated",
    }


def test_quota_actual_bytes_enforce_request_budget_after_selected_file_growth(
    tmp_path: Path, monkeypatch
):
    telemetry = load_telemetry()
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    log_path = sessions / "quota.jsonl"
    log_path.write_text(
        json.dumps(
            {
                "type": "token_count",
                "payload": {
                    "rate_limits": {
                        "model": "must-not-be-admitted",
                        "primary": {"used_percent": 25},
                    }
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    setattr(telemetry, "_MAX_QUOTA_FILE_BYTES", 4_096)
    setattr(telemetry, "_MAX_QUOTA_TOTAL_BYTES", 500)
    original_read = telemetry._read_open_quota_file
    grown = False

    def grow_after_discovery(descriptor: int, *args, **kwargs):
        nonlocal grown
        if not grown:
            with log_path.open("a", encoding="utf-8") as stream:
                stream.write(" " * 1_000)
            grown = True
        return original_read(descriptor, *args, **kwargs)

    monkeypatch.setattr(telemetry, "_read_open_quota_file", grow_after_discovery)

    result = telemetry.read_codex_quota_snapshot(codex_home=tmp_path, max_files=1)

    assert grown is True
    assert result["available"] is False
    assert result["models"] == []
    assert result["error"] == "codex_snapshot_partial"


def test_quota_stops_after_first_repeated_remaining_budget_overrun(
    tmp_path: Path, monkeypatch
):
    telemetry = load_telemetry()
    sessions = tmp_path / "sessions"
    sessions.mkdir()

    def write_log(name: str, model: str, mtime: int) -> Path:
        path = sessions / name
        path.write_text(
            json.dumps(
                {
                    "type": "token_count",
                    "payload": {
                        "rate_limits": {
                            "model": model,
                            "primary": {"used_percent": 25},
                        }
                    },
                }
            )
            + "\n",
            encoding="utf-8",
        )
        os.utime(path, (mtime, mtime))
        return path

    safe = write_log("safe.jsonl", "safe-model", 300)
    grow_one = write_log("grow-one.jsonl", "grown-model-one", 200)
    grow_two = write_log("grow-two.jsonl", "grown-model-two", 100)
    setattr(telemetry, "_MAX_QUOTA_FILE_BYTES", 4_096)
    setattr(telemetry, "_MAX_QUOTA_TOTAL_BYTES", 500)
    original_open = telemetry._open_relative_quota_file
    original_read = telemetry._read_open_quota_file
    original_os_read = telemetry.os.read
    original_close = telemetry.os.close
    descriptor_names: dict[int, str] = {}
    selected_descriptors: set[int] = set()
    closed_descriptors: set[int] = set()
    reader_calls: list[str] = []
    actual_bytes_read = 0

    def track_open(root_descriptor: int, relative_parts: tuple[str, ...]):
        descriptor, opened = original_open(root_descriptor, relative_parts)
        descriptor_names[descriptor] = relative_parts[-1]
        selected_descriptors.add(descriptor)
        return descriptor, opened

    def grow_then_read(descriptor: int, *args, **kwargs):
        name = descriptor_names[descriptor]
        reader_calls.append(name)
        if name == "grow-one.jsonl":
            with grow_one.open("a", encoding="utf-8") as stream:
                stream.write(" " * 1_000)
        elif name == "grow-two.jsonl":
            with grow_two.open("a", encoding="utf-8") as stream:
                stream.write(" " * 1_000)
        return original_read(descriptor, *args, **kwargs)

    def count_read(descriptor: int, amount: int):
        nonlocal actual_bytes_read
        content = original_os_read(descriptor, amount)
        if descriptor in selected_descriptors:
            actual_bytes_read += len(content)
        return content

    def track_close(descriptor: int):
        if descriptor in selected_descriptors:
            closed_descriptors.add(descriptor)
        return original_close(descriptor)

    monkeypatch.setattr(telemetry, "_open_relative_quota_file", track_open)
    monkeypatch.setattr(telemetry, "_read_open_quota_file", grow_then_read)
    monkeypatch.setattr(telemetry.os, "read", count_read)
    monkeypatch.setattr(telemetry.os, "close", track_close)

    result = telemetry.read_codex_quota_snapshot(codex_home=tmp_path, max_files=3)

    assert safe.is_file()
    assert reader_calls == ["safe.jsonl", "grow-one.jsonl"]
    assert actual_bytes_read <= 501
    assert closed_descriptors == selected_descriptors
    assert result["error"] == "codex_snapshot_partial"
    assert [model["model"] for model in result["models"]] == ["safe-model"]


def test_quota_stops_after_first_repeated_per_file_cap_overrun(
    tmp_path: Path, monkeypatch
):
    telemetry = load_telemetry()
    sessions = tmp_path / "sessions"
    sessions.mkdir()

    def write_log(name: str, model: str, mtime: int) -> Path:
        path = sessions / name
        path.write_text(
            json.dumps(
                {
                    "type": "token_count",
                    "payload": {
                        "rate_limits": {
                            "model": model,
                            "primary": {"used_percent": 25},
                        }
                    },
                }
            )
            + "\n",
            encoding="utf-8",
        )
        os.utime(path, (mtime, mtime))
        return path

    write_log("safe.jsonl", "safe-model", 500)
    grown_paths = {
        f"grow-{index}.jsonl": write_log(
            f"grow-{index}.jsonl", f"grown-model-{index}", 400 - index
        )
        for index in range(4)
    }
    setattr(telemetry, "_MAX_QUOTA_FILE_BYTES", 256)
    setattr(telemetry, "_MAX_QUOTA_TOTAL_BYTES", 1_024)
    original_open = telemetry._open_relative_quota_file
    original_read = telemetry._read_open_quota_file
    original_os_read = telemetry.os.read
    original_close = telemetry.os.close
    descriptor_names: dict[int, str] = {}
    selected_descriptors: set[int] = set()
    closed_descriptors: set[int] = set()
    reader_calls: list[str] = []
    actual_bytes_read = 0

    def track_open(root_descriptor: int, relative_parts: tuple[str, ...]):
        descriptor, opened = original_open(root_descriptor, relative_parts)
        descriptor_names[descriptor] = relative_parts[-1]
        selected_descriptors.add(descriptor)
        return descriptor, opened

    def grow_then_read(descriptor: int, *args, **kwargs):
        name = descriptor_names[descriptor]
        reader_calls.append(name)
        if name in grown_paths:
            with grown_paths[name].open("a", encoding="utf-8") as stream:
                stream.write(" " * 1_000)
        return original_read(descriptor, *args, **kwargs)

    def count_read(descriptor: int, amount: int):
        nonlocal actual_bytes_read
        content = original_os_read(descriptor, amount)
        if descriptor in selected_descriptors:
            actual_bytes_read += len(content)
        return content

    def track_close(descriptor: int):
        if descriptor in selected_descriptors:
            closed_descriptors.add(descriptor)
        return original_close(descriptor)

    monkeypatch.setattr(telemetry, "_open_relative_quota_file", track_open)
    monkeypatch.setattr(telemetry, "_read_open_quota_file", grow_then_read)
    monkeypatch.setattr(telemetry.os, "read", count_read)
    monkeypatch.setattr(telemetry.os, "close", track_close)

    result = telemetry.read_codex_quota_snapshot(codex_home=tmp_path, max_files=5)

    assert reader_calls == ["safe.jsonl", "grow-0.jsonl"]
    assert actual_bytes_read <= 1_025
    assert closed_descriptors == selected_descriptors
    assert result["error"] == "codex_snapshot_partial"
    assert [model["model"] for model in result["models"]] == ["safe-model"]
