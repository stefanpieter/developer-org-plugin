"""Authenticated, read-only API for the developer organisation plugin.

Hermes mounts this router below ``/api/plugins/developer-org-plugin`` and applies
its normal dashboard authentication before a route runs.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from types import ModuleType
from typing import Any, Iterator

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

PLUGIN_VERSION = "0.1.1"
router = APIRouter()


def _load_sibling(name: str) -> ModuleType:
    path = Path(__file__).resolve().with_name(f"{name}.py")
    module_name = f"{__name__}_{name}"
    existing = sys.modules.get(module_name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError("plugin backend component is unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    return module


_pack_loader = _load_sibling("pack_loader")
_telemetry = _load_sibling("telemetry")
_selected_profile: ContextVar[tuple[str, Path] | None] = ContextVar(
    "developer_org_selected_profile", default=None
)


def _profile_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message},
        headers={"Cache-Control": "no-store"},
    )


@contextmanager
def _profile_scope(profile: str | None) -> Iterator[None]:
    """Scope one synchronous API operation to a validated Hermes profile."""

    requested = (profile or "").strip()
    if not requested or requested.casefold() == "current":
        yield
        return

    from hermes_cli import profiles as profiles_mod
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    try:
        canonical = profiles_mod.normalize_profile_name(requested)
        profiles_mod.validate_profile_name(canonical)
    except (TypeError, ValueError):
        raise _profile_error(
            400, "invalid_profile", "The requested profile is invalid."
        ) from None
    if canonical != "default" and not profiles_mod.profile_exists(canonical):
        raise _profile_error(
            404, "profile_not_found", "The requested profile does not exist."
        )

    profile_home = profiles_mod.get_profile_dir(canonical)
    home_token = set_hermes_home_override(str(profile_home))
    profile_token = _selected_profile.set((canonical, profile_home))
    try:
        yield
    finally:
        _selected_profile.reset(profile_token)
        reset_hermes_home_override(home_token)


def settings_from_config(config: Any) -> dict[str, str]:
    """Select only ``settings.pack_path`` from this plugin's config entry."""

    plugins = config.get("plugins") if isinstance(config, Mapping) else None
    entries = plugins.get("entries") if isinstance(plugins, Mapping) else None
    entry = entries.get("developer-org-plugin") if isinstance(entries, Mapping) else None
    settings = entry.get("settings") if isinstance(entry, Mapping) else None
    pack_path = settings.get("pack_path") if isinstance(settings, Mapping) else None
    return {"pack_path": pack_path} if isinstance(pack_path, str) else {}


def _runtime_settings() -> dict[str, Any]:
    """Read this plugin's non-secret settings subtree from config.yaml."""

    try:
        from hermes_cli.config import load_config_readonly

        config = load_config_readonly() or {}
    except Exception:
        return {}
    return settings_from_config(config)


def _runtime_home() -> Path:
    from hermes_constants import get_hermes_home

    return get_hermes_home()


def _runtime_state_db() -> Path:
    return _runtime_home() / "state.db"


def _runtime_runs_root() -> Path:
    return _runtime_home() / "role-runs" / "runs"


def _runtime_codex_home() -> Path:
    selected = _selected_profile.get()
    if selected is not None and selected[0] != "default":
        return selected[1] / ".codex"
    return Path.home() / ".codex"


def _configured_pack() -> dict[str, Any]:
    try:
        return _pack_loader.load_configured_organization_pack(_runtime_settings())
    except _pack_loader.PackValidationError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": exc.code, "message": str(exc)},
            headers={"Cache-Control": "no-store"},
        ) from None
    except Exception:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "pack_unavailable",
                "message": "Organisation pack is unavailable.",
            },
            headers={"Cache-Control": "no-store"},
        ) from None


def build_summary(
    *,
    days: int = 30,
    include_quota: bool = True,
    profile: str | None = None,
) -> dict[str, Any]:
    """Build one aggregate response from the configured pack and local readers."""

    with _profile_scope(profile):
        pack = _configured_pack()
        mappings = pack["role_mappings"]
        delegates = _telemetry.collect_delegate_metrics(
            db_path=_runtime_state_db(),
            role_mappings=mappings,
            days=days,
        )
        standalone = _telemetry.read_standalone_run_summary(
            runs_root=_runtime_runs_root(),
            role_mappings=mappings,
        )
        quota = (
            _telemetry.read_codex_quota_snapshot(codex_home=_runtime_codex_home())
            if include_quota
            else None
        )
        return {
            "version": PLUGIN_VERSION,
            "pack": pack,
            "telemetry": {
                "delegates": delegates,
                "standalone_runs": standalone,
                "codex_quota": quota,
            },
        }


@router.get("/pack")
def pack(profile: str | None = None) -> dict[str, Any]:
    with _profile_scope(profile):
        return _configured_pack()


@router.get("/telemetry/delegates")
def delegate_metrics(
    days: int = Query(30, ge=1, le=3650),
    profile: str | None = None,
) -> dict[str, Any]:
    with _profile_scope(profile):
        configured = _configured_pack()
        return _telemetry.collect_delegate_metrics(
            db_path=_runtime_state_db(),
            role_mappings=configured["role_mappings"],
            days=days,
        )


@router.get("/telemetry/standalone-runs")
def standalone_runs(
    limit: int = Query(8, ge=1, le=50), profile: str | None = None
) -> dict[str, Any]:
    with _profile_scope(profile):
        configured = _configured_pack()
        return _telemetry.read_standalone_run_summary(
            runs_root=_runtime_runs_root(),
            role_mappings=configured["role_mappings"],
            limit=limit,
        )


@router.get("/telemetry/codex-quota")
def codex_quota(profile: str | None = None) -> dict[str, Any]:
    with _profile_scope(profile):
        return _telemetry.read_codex_quota_snapshot(codex_home=_runtime_codex_home())


@router.get("/assets/{asset_name}")
def asset(asset_name: str, profile: str | None = None) -> Response:
    with _profile_scope(profile):
        settings = _runtime_settings()
        configured_path = settings.get("pack_path")
        try:
            content, media_type = _pack_loader.read_organization_pack_asset(
                configured_path, asset_name
            )
        except Exception:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "asset_not_found",
                    "message": "Organisation asset is unavailable.",
                },
                headers={"Cache-Control": "no-store"},
            ) from None
        return Response(
            content=content,
            media_type=media_type,
            headers={
                "Cache-Control": "private, no-store",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "X-Content-Type-Options": "nosniff",
            },
        )


@router.get("/summary")
def summary(
    days: int = Query(30, ge=1, le=3650),
    include_quota: bool = Query(True),
    profile: str | None = None,
) -> dict[str, Any]:
    return build_summary(days=days, include_quota=include_quota, profile=profile)
