from __future__ import annotations

import asyncio
import importlib.util
import json
import re
import shutil
import sqlite3
import sys
from contextvars import ContextVar, Token
from pathlib import Path
from types import ModuleType

from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_API_PATH = REPO_ROOT / "dashboard" / "plugin_api.py"
DEMO_PACK = REPO_ROOT / "demo-pack"


def load_plugin_api():
    module_name = "developer_org_plugin_api_test"
    spec = importlib.util.spec_from_file_location(module_name, PLUGIN_API_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def make_api_session_db(path: Path) -> None:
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
        ("private-parent", "{}", None, 1_800_000_000.0, 1_800_000_200.0),
    )
    connection.execute(
        """
        INSERT INTO sessions
          (id, model_config, parent_session_id, started_at, ended_at,
           input_tokens, output_tokens, reasoning_tokens)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "private-child",
            json.dumps({"delegated_role": "Developer"}),
            "private-parent",
            1_800_000_120.0,
            1_800_000_180.0,
            12,
            3,
            1,
        ),
    )
    connection.execute(
        "INSERT INTO messages (session_id, role, content, tool_calls, timestamp) VALUES (?, ?, ?, ?, ?)",
        (
            "private-parent",
            "assistant",
            "private API fixture body",
            json.dumps([{"function": {"name": "delegate_task", "arguments": "{}"}}]),
            1_800_000_110.0,
        ),
    )
    connection.commit()
    connection.close()


def test_demo_pack_summary_api_round_trip_is_read_only_and_sanitised(tmp_path: Path):
    api = load_plugin_api()
    database = tmp_path / "state.db"
    make_api_session_db(database)
    runs_root = tmp_path / "runs"
    run_dir = runs_root / "one"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": "private-run",
                "status": "succeeded",
                "role": "Reviewer",
                "output_valid": True,
                "started_at": "2027-01-15T08:00:00Z",
                "completed_at": "2027-01-15T08:01:00Z",
                "heartbeat_at": "2027-01-15T08:01:00Z",
                "packet_path": "private/packet.md",
            }
        ),
        encoding="utf-8",
    )
    api._runtime_settings = lambda: {"pack_path": str(DEMO_PACK)}
    api._runtime_state_db = lambda: database
    api._runtime_runs_root = lambda: runs_root
    api._runtime_codex_home = lambda: tmp_path / "codex-not-present"
    app = FastAPI()
    app.include_router(api.router, prefix="/api/plugins/developer-org-plugin")
    client = TestClient(app)

    response = client.get(
        "/api/plugins/developer-org-plugin/summary",
        params={"days": 3650, "include_quota": "false"},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["version"] == "0.1.0"
    assert payload["pack"]["id"] == "demo-engineering"
    assert payload["pack"]["label"] == "Demo Engineering"
    assert payload["pack"]["counts"] == {"sections": 1, "roles": 3}
    assert payload["telemetry"]["delegates"]["role_sessions"] == {
        "application-developer": 1
    }
    assert payload["telemetry"]["standalone_runs"]["role_runs"] == {
        "quality-reviewer": {
            "total": 1,
            "succeeded": 1,
            "failed": 0,
            "active": 0,
        }
    }
    assert payload["telemetry"]["codex_quota"] is None
    encoded = json.dumps(payload)
    for private_value in (
        str(tmp_path),
        str(DEMO_PACK),
        "private-parent",
        "private-child",
        "private API fixture body",
        "private/packet.md",
    ):
        assert private_value not in encoded
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 1


def test_pack_path_is_read_only_from_canonical_plugin_settings():
    api = load_plugin_api()
    config = {
        "pack_path": "/ignored/global/value",
        "plugins": {
            "entries": {
                "developer-org-plugin": {
                    "pack_path": "/ignored/legacy/value",
                    "settings": {
                        "pack_path": "/generic/organisation-pack",
                        "unrelated": "not returned",
                    },
                },
                "another-plugin": {
                    "settings": {"pack_path": "/ignored/cross-plugin/value"}
                },
            }
        },
    }

    assert api.settings_from_config(config) == {
        "pack_path": "/generic/organisation-pack"
    }


def test_pack_error_response_is_sanitised_and_not_cacheable(tmp_path: Path):
    api = load_plugin_api()
    missing = tmp_path / "private-pack-location"
    api._runtime_settings = lambda: {"pack_path": str(missing)}
    app = FastAPI()
    app.include_router(api.router, prefix="/api/plugins/developer-org-plugin")
    client = TestClient(app)

    response = client.get("/api/plugins/developer-org-plugin/pack")

    assert response.status_code == 503
    assert response.json() == {
        "detail": {
            "code": "pack_not_found",
            "message": "Organisation pack is unavailable.",
        }
    }
    assert response.headers["cache-control"] == "no-store"
    assert str(tmp_path) not in response.text


def test_plugin_api_declares_get_routes_only():
    api = load_plugin_api()
    routes = [route for route in api.router.routes if isinstance(route, APIRoute)]

    assert routes
    assert all(route.methods == {"GET"} for route in routes)


def test_named_pack_asset_route_serves_only_declared_contained_image(tmp_path: Path):
    api = load_plugin_api()
    pack = tmp_path / "pack"
    shutil.copytree(DEMO_PACK, pack)
    asset = pack / "assets" / "diagram-mark.svg"
    asset.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8">'
        '<path fill="currentColor" d="M1 1h6v6H1z"/></svg>\n',
        encoding="utf-8",
    )
    metadata = yaml.safe_load((pack / "pack.yaml").read_text(encoding="utf-8"))
    metadata["assets"] = {"diagram_mark": "assets/diagram-mark.svg"}
    (pack / "pack.yaml").write_text(yaml.safe_dump(metadata), encoding="utf-8")
    api._runtime_settings = lambda: {"pack_path": str(pack)}
    app = FastAPI()
    app.include_router(api.router, prefix="/api/plugins/developer-org-plugin")
    client = TestClient(app)

    response = client.get(
        "/api/plugins/developer-org-plugin/assets/diagram_mark"
    )

    assert response.status_code == 200, response.text
    assert response.content == asset.read_bytes()
    assert response.headers["content-type"] == "image/svg+xml"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    missing = client.get(
        "/api/plugins/developer-org-plugin/assets/not_declared"
    )
    assert missing.status_code == 404
    assert missing.json() == {
        "detail": {
            "code": "asset_not_found",
            "message": "Organisation asset is unavailable.",
        }
    }
    assert str(tmp_path) not in missing.text


def test_asset_response_keeps_opened_bytes_when_declared_file_becomes_symlink(
    tmp_path: Path,
):
    api = load_plugin_api()
    pack = tmp_path / "pack"
    shutil.copytree(DEMO_PACK, pack)
    asset = pack / "assets" / "diagram-mark.svg"
    safe_bytes = b'<svg xmlns="http://www.w3.org/2000/svg"><path/></svg>\n'
    asset.write_bytes(safe_bytes)
    metadata = yaml.safe_load((pack / "pack.yaml").read_text(encoding="utf-8"))
    metadata["assets"] = {"diagram_mark": "assets/diagram-mark.svg"}
    (pack / "pack.yaml").write_text(yaml.safe_dump(metadata), encoding="utf-8")
    outside = tmp_path / "private-sentinel.svg"
    outside.write_bytes(b"PRIVATE-ASSET-SENTINEL")
    api._runtime_settings = lambda: {"pack_path": str(pack)}

    response = api.asset("diagram_mark")
    asset.unlink()
    asset.symlink_to(outside)
    messages = []

    async def consume_response():
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            messages.append(message)

        await response(
            {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.4"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": "/assets/diagram_mark",
                "raw_path": b"/assets/diagram_mark",
                "query_string": b"",
                "root_path": "",
                "headers": [],
                "client": ("testclient", 50000),
                "server": ("testserver", 80),
                "extensions": {},
            },
            receive,
            send,
        )

    asyncio.run(consume_response())
    body = b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.response.body"
    )

    assert body == safe_bytes
    assert b"PRIVATE-ASSET-SENTINEL" not in body


def test_quota_api_degrades_deep_json_recursion_without_http_500(tmp_path: Path):
    api = load_plugin_api()
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    nested = '{"nested":' * 1_500 + "0" + "}" * 1_500
    (sessions / "deep.jsonl").write_text(nested + "\n", encoding="utf-8")
    api._runtime_codex_home = lambda: tmp_path
    app = FastAPI()
    app.include_router(api.router, prefix="/api/plugins/developer-org-plugin")
    client = TestClient(app, raise_server_exceptions=False)

    response = client.get("/api/plugins/developer-org-plugin/telemetry/codex-quota")

    assert response.status_code == 200
    assert response.json() == {
        "available": False,
        "source": "codex_quota",
        "models": [],
        "error": "codex_snapshot_partial",
    }
    assert str(tmp_path) not in response.text


def test_shared_remote_profile_scopes_every_profile_owned_api_operation(
    tmp_path: Path, monkeypatch
):
    default_home = tmp_path / "hermes"
    worker_home = default_home / "profiles" / "worker"
    os_home = tmp_path / "user-home"

    def write_profile(home: Path, name: str, marker: str) -> None:
        pack = tmp_path / f"{name}-pack"
        shutil.copytree(DEMO_PACK, pack)
        metadata_path = pack / "pack.yaml"
        metadata = yaml.safe_load(metadata_path.read_text(encoding="utf-8"))
        metadata["id"] = f"{name}-engineering"
        metadata["label"] = f"{name.title()} Engineering"
        metadata_path.write_text(yaml.safe_dump(metadata), encoding="utf-8")
        (pack / "assets" / "diagram-mark.svg").write_bytes(marker.encode())

        home.mkdir(parents=True)
        (home / "config.yaml").write_text(
            yaml.safe_dump(
                {
                    "plugins": {
                        "entries": {
                            "developer-org-plugin": {
                                "settings": {"pack_path": str(pack)}
                            }
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        (home / "state.db").write_text(marker, encoding="utf-8")
        runs = home / "role-runs" / "runs"
        runs.mkdir(parents=True)
        (runs / "scope.txt").write_text(marker, encoding="utf-8")

    write_profile(default_home, "default", "DEFAULT_ONLY")
    write_profile(worker_home, "worker", "WORKER_ONLY")
    default_codex = os_home / ".codex"
    default_codex.mkdir(parents=True)
    (default_codex / "scope.txt").write_text("DEFAULT_ONLY", encoding="utf-8")
    worker_codex = worker_home / ".codex"
    worker_codex.mkdir()
    (worker_codex / "scope.txt").write_text("WORKER_ONLY", encoding="utf-8")

    active_home = ContextVar("test_active_hermes_home", default=str(default_home))

    def get_hermes_home() -> Path:
        return Path(active_home.get())

    def set_hermes_home_override(path: str) -> Token:
        return active_home.set(path)

    def reset_hermes_home_override(token: Token) -> None:
        active_home.reset(token)

    def load_config_readonly() -> dict[str, object]:
        config_path = get_hermes_home() / "config.yaml"
        return yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}

    def normalize_profile_name(name: str) -> str:
        canonical = str(name).strip().lower()
        if not canonical:
            raise ValueError("profile name cannot be empty")
        return canonical

    def validate_profile_name(name: str) -> None:
        if name != "default" and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name) is None:
            raise ValueError("invalid profile name")

    def get_profile_dir(name: str) -> Path:
        canonical = normalize_profile_name(name)
        if canonical == "default":
            return default_home
        return default_home / "profiles" / canonical

    def profile_exists(name: str) -> bool:
        canonical = normalize_profile_name(name)
        return canonical == "default" or get_profile_dir(canonical).is_dir()

    fake_constants = ModuleType("hermes_constants")
    vars(fake_constants).update(
        get_hermes_home=get_hermes_home,
        set_hermes_home_override=set_hermes_home_override,
        reset_hermes_home_override=reset_hermes_home_override,
    )
    fake_profiles = ModuleType("hermes_cli.profiles")
    vars(fake_profiles).update(
        normalize_profile_name=normalize_profile_name,
        validate_profile_name=validate_profile_name,
        get_profile_dir=get_profile_dir,
        profile_exists=profile_exists,
    )
    fake_config = ModuleType("hermes_cli.config")
    vars(fake_config).update(load_config_readonly=load_config_readonly)
    fake_hermes_cli = ModuleType("hermes_cli")
    fake_hermes_cli.__path__ = []
    vars(fake_hermes_cli).update(config=fake_config, profiles=fake_profiles)

    monkeypatch.setenv("HOME", str(os_home))
    monkeypatch.setenv("HERMES_HOME", str(default_home))
    monkeypatch.setitem(sys.modules, "hermes_constants", fake_constants)
    monkeypatch.setitem(sys.modules, "hermes_cli", fake_hermes_cli)
    monkeypatch.setitem(sys.modules, "hermes_cli.config", fake_config)
    monkeypatch.setitem(sys.modules, "hermes_cli.profiles", fake_profiles)
    api = load_plugin_api()

    def delegate_fixture(*, db_path, **_kwargs):
        return {"scope": Path(db_path).read_text(encoding="utf-8")}

    def standalone_fixture(*, runs_root, **_kwargs):
        return {
            "scope": (Path(runs_root) / "scope.txt").read_text(encoding="utf-8")
        }

    def quota_fixture(*, codex_home, **_kwargs):
        return {
            "scope": (Path(codex_home) / "scope.txt").read_text(encoding="utf-8")
        }

    api._telemetry.collect_delegate_metrics = delegate_fixture
    api._telemetry.read_standalone_run_summary = standalone_fixture
    api._telemetry.read_codex_quota_snapshot = quota_fixture
    app = FastAPI()
    app.include_router(api.router, prefix="/api/plugins/developer-org-plugin")
    client = TestClient(app, raise_server_exceptions=False)

    def profile_payload(profile: str | None) -> dict[str, object]:
        params = {"profile": profile} if profile is not None else {}
        summary_response = client.get(
            "/api/plugins/developer-org-plugin/summary", params=params
        )
        assert summary_response.status_code == 200, summary_response.text
        summary_payload = summary_response.json()
        pack_response = client.get("/api/plugins/developer-org-plugin/pack", params=params)
        delegates_response = client.get(
            "/api/plugins/developer-org-plugin/telemetry/delegates", params=params
        )
        runs_response = client.get(
            "/api/plugins/developer-org-plugin/telemetry/standalone-runs", params=params
        )
        quota_response = client.get(
            "/api/plugins/developer-org-plugin/telemetry/codex-quota", params=params
        )
        asset_response = client.get(
            "/api/plugins/developer-org-plugin/assets/diagram_mark", params=params
        )
        for response in (
            pack_response,
            delegates_response,
            runs_response,
            quota_response,
            asset_response,
        ):
            assert response.status_code == 200, response.text
        return {
            "pack": pack_response.json()["label"],
            "delegates": delegates_response.json()["scope"],
            "runs": runs_response.json()["scope"],
            "quota": quota_response.json()["scope"],
            "asset": asset_response.content.decode(),
            "summary_pack": summary_payload["pack"]["label"],
            "summary_delegates": summary_payload["telemetry"]["delegates"]["scope"],
            "summary_runs": summary_payload["telemetry"]["standalone_runs"]["scope"],
            "summary_quota": summary_payload["telemetry"]["codex_quota"]["scope"],
        }

    default_payload = profile_payload(None)
    explicit_default_payload = profile_payload("default")
    worker_payload = profile_payload("worker")

    assert set(default_payload.values()) == {"Default Engineering", "DEFAULT_ONLY"}
    assert explicit_default_payload == default_payload
    assert set(worker_payload.values()) == {"Worker Engineering", "WORKER_ONLY"}
    assert "WORKER_ONLY" not in json.dumps(default_payload)
    assert "DEFAULT_ONLY" not in json.dumps(worker_payload)

    route_paths = [
        "/pack",
        "/telemetry/delegates",
        "/telemetry/standalone-runs",
        "/telemetry/codex-quota",
        "/assets/diagram_mark",
        "/summary",
    ]
    for route_path in route_paths:
        unsafe = client.get(
            "/api/plugins/developer-org-plugin" + route_path,
            params={"profile": "../worker"},
        )
        unknown = client.get(
            "/api/plugins/developer-org-plugin" + route_path,
            params={"profile": "missing-profile"},
        )
        assert unsafe.status_code == 400, unsafe.text
        assert unknown.status_code == 404, unknown.text
        assert "DEFAULT_ONLY" not in unsafe.text + unknown.text
        assert "WORKER_ONLY" not in unsafe.text + unknown.text
