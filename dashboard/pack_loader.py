"""Safe loader for versioned external organisation packs."""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

PLUGIN_VERSION = "0.1.1"
PACK_SCHEMA_VERSION = "1.0.0"
_MAX_YAML_BYTES = 1_048_576
_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_ASSET_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_DISPLAY_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_ASSET_MEDIA_TYPES = {
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
}
_MAX_SECTIONS = 256
_MAX_ROLES = 2_048
_MAX_ROLE_MAPPINGS = 1_024
_MAX_LINKS = 128
_MAX_ASSETS = 256
_MAX_ASSET_INVENTORY_FILES = 4_096
_MAX_ROLE_DETAIL_ITEMS = 64
_MAX_WORKFLOW_STEPS = 32
_MAX_VERIFICATION_LEVELS = 16
_MAX_INVOKE_ROWS = 128
_MAX_ALIAS_GROUPS = 128
_MAX_PROPOSED_CAPABILITIES = 128

_ERROR_MESSAGES = {
    "pack_path_not_configured": "Organisation pack is not configured.",
    "unsafe_pack_path": "Organisation pack path is not safe.",
    "pack_not_found": "Organisation pack is unavailable.",
    "unsafe_pack_file": "Organisation pack contains an unsafe file reference.",
    "invalid_pack_file": "Organisation pack contains an invalid data file.",
    "invalid_pack_metadata": "Organisation pack metadata is invalid.",
    "unsupported_schema_version": "Organisation pack schema is not supported.",
    "incompatible_plugin_version": "Organisation pack is incompatible with this plugin.",
    "invalid_org_chart": "Organisation chart data is invalid.",
    "invalid_role_mappings": "Organisation role mappings are invalid.",
    "invalid_theme": "Organisation theme data is invalid.",
    "invalid_links": "Organisation links data is invalid.",
}


class PackValidationError(ValueError):
    """A public, path-sanitised organisation-pack validation failure."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(_ERROR_MESSAGES.get(code, "Organisation pack is invalid."))


class _PackFileNotFound(PackValidationError):
    """Internal missing-file signal retaining the sanitised public error."""

    def __init__(self):
        super().__init__("invalid_pack_file")


def _pack_root(configured_path: str | Path) -> Path:
    if not isinstance(configured_path, (str, Path)) or not str(configured_path).strip():
        raise PackValidationError("pack_path_not_configured")
    try:
        raw = Path(configured_path).expanduser()
    except (OSError, RuntimeError, ValueError):
        raise PackValidationError("pack_not_found") from None
    if not raw.is_absolute() or ".." in raw.parts:
        raise PackValidationError("unsafe_pack_path")
    try:
        if raw.is_symlink():
            raise PackValidationError("unsafe_pack_path")
        # Resolve ancestor aliases only. The final component remains subject to
        # the descriptor walk's O_NOFOLLOW check, including after a path race.
        canonical_parent = raw.parent.resolve(strict=True)
    except PackValidationError:
        raise
    except (OSError, RuntimeError, ValueError):
        raise PackValidationError("pack_not_found") from None
    return canonical_parent / raw.name


def _contained_file(root: Path, value: Any, *, required: bool) -> Path | None:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.strip()) > 1_024
    ):
        if required:
            raise PackValidationError("invalid_pack_metadata")
        return None
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts:
        raise PackValidationError("unsafe_pack_file")

    candidate = root.joinpath(relative)
    cursor = root
    for part in relative.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise PackValidationError("unsafe_pack_file")
    if not candidate.exists():
        if required:
            raise PackValidationError("invalid_pack_file")
        return None
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, RuntimeError, ValueError):
        raise PackValidationError("unsafe_pack_file") from None
    if not resolved.is_file():
        raise PackValidationError("invalid_pack_file")
    return resolved


def _read_yaml(path: Path) -> Mapping[str, Any]:
    try:
        raw = path.read_bytes()
        if len(raw) > _MAX_YAML_BYTES:
            raise PackValidationError("invalid_pack_file")
        value = yaml.safe_load(raw.decode("utf-8"))
    except PackValidationError:
        raise
    except (OSError, UnicodeError, yaml.YAMLError):
        raise PackValidationError("invalid_pack_file") from None
    if not isinstance(value, Mapping):
        raise PackValidationError("invalid_pack_file")
    return value


def _required_string(value: Any, code: str, *, maximum: int = 4_096) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise PackValidationError(code)
    return value.strip()


def _validate_metadata(
    metadata: Mapping[str, Any],
) -> tuple[str, str, str, Mapping[str, Any]]:
    if metadata.get("schema_version") != PACK_SCHEMA_VERSION:
        raise PackValidationError("unsupported_schema_version")
    pack_id = _required_string(metadata.get("id"), "invalid_pack_metadata")
    if not _ID_PATTERN.fullmatch(pack_id):
        raise PackValidationError("invalid_pack_metadata")
    label = _required_string(
        metadata.get("label"), "invalid_pack_metadata", maximum=256
    )
    compatibility = _required_string(
        metadata.get("plugin_compatibility"),
        "invalid_pack_metadata",
        maximum=256,
    )
    try:
        compatible = Version(PLUGIN_VERSION) in SpecifierSet(compatibility)
    except (InvalidSpecifier, InvalidVersion):
        raise PackValidationError("invalid_pack_metadata") from None
    if not compatible:
        raise PackValidationError("incompatible_plugin_version")
    files = metadata.get("files", {})
    if not isinstance(files, Mapping):
        raise PackValidationError("invalid_pack_metadata")
    return pack_id, label, compatibility, files


def _optional_string(
    source: Mapping[str, Any], key: str, code: str, *, maximum: int = 4_096
) -> str | None:
    if key not in source:
        return None
    return _required_string(source.get(key), code, maximum=maximum)


def _validate_string_list(
    value: Any,
    code: str,
    *,
    item_maximum: int = 512,
    maximum_items: int = _MAX_ROLE_DETAIL_ITEMS,
) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum_items:
        raise PackValidationError(code)
    return [
        _required_string(item, code, maximum=item_maximum)
        for item in value
    ]


def _validate_runtime_policy(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise PackValidationError("invalid_org_chart")
    result: dict[str, Any] = {}
    for key in (
        "default_execution_mode",
        "worktree_strategy",
        "context_length_policy",
        "context_policy",
    ):
        projected = _optional_string(
            value, key, "invalid_org_chart", maximum=256
        )
        if projected is not None:
            result[key] = projected
    if "allowed_execution_modes" in value:
        allowed_execution_modes = _validate_string_list(
            value.get("allowed_execution_modes"),
            "invalid_org_chart",
            item_maximum=128,
            maximum_items=16,
        )
        if len(set(allowed_execution_modes)) != len(allowed_execution_modes):
            raise PackValidationError("invalid_org_chart")
        result["allowed_execution_modes"] = allowed_execution_modes
    if "side_effects_allowed" in value:
        side_effects_allowed = value.get("side_effects_allowed")
        if not isinstance(side_effects_allowed, bool):
            raise PackValidationError("invalid_org_chart")
        result["side_effects_allowed"] = side_effects_allowed
    return result


def _validate_role(value: Any, seen: set[str]) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise PackValidationError("invalid_org_chart")
    role_id = _required_string(value.get("id"), "invalid_org_chart")
    if not _ID_PATTERN.fullmatch(role_id) or role_id in seen:
        raise PackValidationError("invalid_org_chart")
    seen.add(role_id)
    label = _required_string(value.get("label"), "invalid_org_chart", maximum=256)
    title = _required_string(value.get("title"), "invalid_org_chart", maximum=256)
    summary = _required_string(
        value.get("summary"), "invalid_org_chart", maximum=4_096
    )
    result: dict[str, Any] = {
        "id": role_id,
        "label": label,
        "title": title,
        "summary": summary,
    }
    for key in (
        "position",
        "model",
        "mission",
        "reports_to",
        "activation",
    ):
        projected = _optional_string(value, key, "invalid_org_chart")
        if projected is not None:
            result[key] = projected
    for key in ("responsibilities", "tool_focus", "invoke_for"):
        if key in value:
            result[key] = _validate_string_list(value.get(key), "invalid_org_chart")
    if "runtime_policy" in value:
        result["runtime_policy"] = _validate_runtime_policy(
            value.get("runtime_policy")
        )
    return result


def _validate_overview(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise PackValidationError("invalid_org_chart")
    result: dict[str, Any] = {
        key: projected
        for key in ("title", "description")
        if (
            projected := _optional_string(
                value, key, "invalid_org_chart", maximum=4_096
            )
        )
        is not None
    }
    if "badges" in value:
        result["badges"] = _validate_string_list(
            value.get("badges"),
            "invalid_org_chart",
            item_maximum=128,
            maximum_items=16,
        )
    return result


def _validate_verification_levels(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list) or len(value) > _MAX_VERIFICATION_LEVELS:
        raise PackValidationError("invalid_org_chart")
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for level in value:
        if not isinstance(level, Mapping):
            raise PackValidationError("invalid_org_chart")
        level_id = _required_string(
            level.get("id"), "invalid_org_chart", maximum=64
        )
        if not _DISPLAY_ID_PATTERN.fullmatch(level_id) or level_id in seen:
            raise PackValidationError("invalid_org_chart")
        seen.add(level_id)
        result.append(
            {
                "id": level_id,
                "label": _required_string(
                    level.get("label"), "invalid_org_chart", maximum=256
                ),
                "detail": _required_string(
                    level.get("detail"), "invalid_org_chart", maximum=2_048
                ),
            }
        )
    return result


def _validate_invoke_matrix(
    value: Any, role_ids: set[str]
) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > _MAX_INVOKE_ROWS:
        raise PackValidationError("invalid_org_chart")
    result: list[dict[str, Any]] = []
    for row in value:
        if not isinstance(row, Mapping):
            raise PackValidationError("invalid_org_chart")
        primary_role_id = _required_string(
            row.get("primary_role_id"), "invalid_org_chart", maximum=64
        )
        supporting_role_ids = _validate_string_list(
            row.get("supporting_role_ids"),
            "invalid_org_chart",
            item_maximum=64,
            maximum_items=16,
        )
        if (
            primary_role_id not in role_ids
            or any(role_id not in role_ids for role_id in supporting_role_ids)
            or len(set(supporting_role_ids)) != len(supporting_role_ids)
        ):
            raise PackValidationError("invalid_org_chart")
        result.append(
            {
                "primary_role_id": primary_role_id,
                "supporting_role_ids": supporting_role_ids,
                "trigger": _required_string(
                    row.get("trigger"), "invalid_org_chart", maximum=2_048
                ),
                "verification": _required_string(
                    row.get("verification"), "invalid_org_chart", maximum=2_048
                ),
            }
        )
    return result


def _validate_role_aliases(
    value: Any, role_ids: set[str]
) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > _MAX_ALIAS_GROUPS:
        raise PackValidationError("invalid_org_chart")
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for group in value:
        if not isinstance(group, Mapping):
            raise PackValidationError("invalid_org_chart")
        role_id = _required_string(
            group.get("role_id"), "invalid_org_chart", maximum=64
        )
        aliases = _validate_string_list(
            group.get("aliases"), "invalid_org_chart", item_maximum=256
        )
        if (
            role_id not in role_ids
            or role_id in seen
            or len(set(aliases)) != len(aliases)
        ):
            raise PackValidationError("invalid_org_chart")
        seen.add(role_id)
        result.append(
            {
                "role_id": role_id,
                "aliases": aliases,
            }
        )
    return result


def _validate_proposed_capabilities(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list) or len(value) > _MAX_PROPOSED_CAPABILITIES:
        raise PackValidationError("invalid_org_chart")
    result: list[dict[str, str]] = []
    for proposal in value:
        if not isinstance(proposal, Mapping):
            raise PackValidationError("invalid_org_chart")
        result.append(
            {
                "name": _required_string(
                    proposal.get("name"), "invalid_org_chart", maximum=256
                ),
                "detail": _required_string(
                    proposal.get("detail"), "invalid_org_chart", maximum=2_048
                ),
            }
        )
    return result


def _validate_org_chart(
    document: Mapping[str, Any],
) -> tuple[dict[str, Any], set[str], dict[str, int]]:
    lead = document.get("lead")
    sections = document.get("sections")
    if not isinstance(sections, list) or len(sections) > _MAX_SECTIONS:
        raise PackValidationError("invalid_org_chart")
    role_ids: set[str] = set()
    projected_lead = _validate_role(lead, role_ids)
    section_ids: set[str] = set()
    role_count = 1
    projected_sections: list[dict[str, Any]] = []
    for section in sections:
        if not isinstance(section, Mapping):
            raise PackValidationError("invalid_org_chart")
        section_id = _required_string(section.get("id"), "invalid_org_chart")
        if not _ID_PATTERN.fullmatch(section_id) or section_id in section_ids:
            raise PackValidationError("invalid_org_chart")
        section_ids.add(section_id)
        section_label = _required_string(
            section.get("label"), "invalid_org_chart", maximum=256
        )
        roles = section.get("roles")
        if not isinstance(roles, list):
            raise PackValidationError("invalid_org_chart")
        projected_roles: list[dict[str, Any]] = []
        for role in roles:
            projected_roles.append(_validate_role(role, role_ids))
            role_count += 1
            if role_count > _MAX_ROLES:
                raise PackValidationError("invalid_org_chart")
        projected_section: dict[str, Any] = {
            "id": section_id,
            "label": section_label,
            "roles": projected_roles,
        }
        for key in ("description", "lane"):
            projected = _optional_string(
                section, key, "invalid_org_chart", maximum=2_048
            )
            if projected is not None:
                projected_section[key] = projected
        projected_sections.append(projected_section)
    organization: dict[str, Any] = {
        "lead": projected_lead,
        "sections": projected_sections,
    }
    if "overview" in document:
        organization["overview"] = _validate_overview(document.get("overview"))
    if "workflow_steps" in document:
        organization["workflow_steps"] = _validate_string_list(
            document.get("workflow_steps"),
            "invalid_org_chart",
            item_maximum=512,
            maximum_items=_MAX_WORKFLOW_STEPS,
        )
    if "verification_levels" in document:
        organization["verification_levels"] = _validate_verification_levels(
            document.get("verification_levels")
        )
    if "invoke_matrix" in document:
        organization["invoke_matrix"] = _validate_invoke_matrix(
            document.get("invoke_matrix"), role_ids
        )
    if "role_aliases" in document:
        organization["role_aliases"] = _validate_role_aliases(
            document.get("role_aliases"), role_ids
        )
    if "proposed_capabilities" in document:
        organization["proposed_capabilities"] = _validate_proposed_capabilities(
            document.get("proposed_capabilities")
        )
    return (
        organization,
        role_ids,
        {"sections": len(sections), "roles": role_count},
    )


def _validate_role_mappings(
    document: Mapping[str, Any], role_ids: set[str]
) -> dict[str, str]:
    mappings = document.get("mappings", {})
    if not isinstance(mappings, Mapping) or len(mappings) > _MAX_ROLE_MAPPINGS:
        raise PackValidationError("invalid_role_mappings")
    result: dict[str, str] = {}
    for source, target in mappings.items():
        if (
            not isinstance(source, str)
            or not source.strip()
            or len(source.strip()) > 256
            or not isinstance(target, str)
            or target not in role_ids
        ):
            raise PackValidationError("invalid_role_mappings")
        result[source.strip()] = target
    return result


def _validate_theme(document: Mapping[str, Any]) -> dict[str, str]:
    theme = document.get("theme", {})
    if not isinstance(theme, Mapping):
        raise PackValidationError("invalid_theme")
    result: dict[str, str] = {}
    for key in ("accent", "density", "header_asset"):
        if key not in theme:
            continue
        field = _required_string(theme.get(key), "invalid_theme", maximum=64)
        if key == "header_asset" and not _ASSET_ID_PATTERN.fullmatch(field):
            raise PackValidationError("invalid_theme")
        result[key] = field
    return result


def _validate_links(document: Mapping[str, Any]) -> list[dict[str, str]]:
    links = document.get("links", [])
    if not isinstance(links, list) or len(links) > _MAX_LINKS:
        raise PackValidationError("invalid_links")
    result: list[dict[str, str]] = []
    for value in links:
        if not isinstance(value, Mapping):
            raise PackValidationError("invalid_links")
        label = _required_string(value.get("label"), "invalid_links", maximum=256)
        url = _required_string(value.get("url"), "invalid_links", maximum=2_048)
        parsed = urlparse(url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username
            or parsed.password
        ):
            raise PackValidationError("invalid_links")
        result.append({"label": label, "url": url})
    return result


def _asset_inventory(root: Path) -> list[str]:
    assets = root / "assets"
    if not assets.exists():
        return []
    if assets.is_symlink() or not assets.is_dir():
        raise PackValidationError("unsafe_pack_file")
    inventory: list[str] = []
    for scanned, candidate in enumerate(assets.rglob("*"), start=1):
        if scanned > _MAX_ASSET_INVENTORY_FILES:
            raise PackValidationError("invalid_pack_file")
        if candidate.is_symlink():
            raise PackValidationError("unsafe_pack_file")
        if candidate.is_file():
            try:
                candidate.resolve(strict=True).relative_to(root)
            except (OSError, RuntimeError, ValueError):
                raise PackValidationError("unsafe_pack_file") from None
            inventory.append(candidate.relative_to(root).as_posix())
    return sorted(inventory)


def _named_assets(root: Path, value: Any) -> dict[str, tuple[Path, str]]:
    if value is None:
        return {}
    if not isinstance(value, Mapping) or len(value) > _MAX_ASSETS:
        raise PackValidationError("invalid_pack_metadata")
    result: dict[str, tuple[Path, str]] = {}
    for name, raw_path in value.items():
        if not isinstance(name, str) or not _ASSET_ID_PATTERN.fullmatch(name):
            raise PackValidationError("invalid_pack_metadata")
        if not isinstance(raw_path, str) or len(raw_path) > 1_024:
            raise PackValidationError("invalid_pack_metadata")
        relative = Path(raw_path)
        if not relative.parts or relative.parts[0] != "assets":
            raise PackValidationError("unsafe_pack_file")
        path = _contained_file(root, raw_path, required=True)
        assert path is not None
        media_type = _ASSET_MEDIA_TYPES.get(path.suffix.lower())
        if media_type is None:
            raise PackValidationError("invalid_pack_file")
        try:
            if path.stat().st_size > 5_242_880:
                raise PackValidationError("invalid_pack_file")
        except OSError:
            raise PackValidationError("invalid_pack_file") from None
        result[name] = (path, media_type)
    return result


def resolve_organization_pack_asset(
    configured_path: str | Path, asset_name: str
) -> tuple[bytes, str]:
    """Read one declared image for compatibility callers without returning a path."""

    return read_organization_pack_asset(configured_path, asset_name)


def _open_pack_root_nofollow(root: Path) -> int:
    if (
        os.name != "posix"
        or not hasattr(os, "O_NOFOLLOW")
        or os.open not in os.supports_dir_fd
    ):
        raise PackValidationError("unsafe_pack_file")
    flags = (
        os.O_RDONLY
        | os.O_DIRECTORY
        | os.O_NOFOLLOW
        | getattr(os, "O_CLOEXEC", 0)
    )
    descriptor: int | None = None
    try:
        descriptor = os.open(root.anchor, flags)
        for part in root.parts[1:]:
            child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        opened = os.fstat(descriptor)
        if not stat.S_ISDIR(opened.st_mode):
            raise PackValidationError("pack_not_found")
        return descriptor
    except FileNotFoundError:
        if descriptor is not None:
            os.close(descriptor)
        raise PackValidationError("pack_not_found") from None
    except PackValidationError:
        if descriptor is not None:
            os.close(descriptor)
        raise
    except OSError:
        if descriptor is not None:
            os.close(descriptor)
        raise PackValidationError("unsafe_pack_file") from None


def _read_anchored_file(root_descriptor: int, relative: Path, maximum: int) -> bytes:
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise PackValidationError("unsafe_pack_file")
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
    directory_descriptor = os.dup(root_descriptor)
    file_descriptor: int | None = None
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, directory_flags, dir_fd=directory_descriptor)
            os.close(directory_descriptor)
            directory_descriptor = child
        file_descriptor = os.open(
            relative.parts[-1], file_flags, dir_fd=directory_descriptor
        )
        opened = os.fstat(file_descriptor)
        if not stat.S_ISREG(opened.st_mode) or opened.st_size > maximum:
            raise PackValidationError("invalid_pack_file")
        chunks: list[bytes] = []
        total = 0
        while total <= maximum:
            chunk = os.read(file_descriptor, min(65_536, maximum + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > maximum:
            raise PackValidationError("invalid_pack_file")
        return b"".join(chunks)
    except PackValidationError:
        raise
    except FileNotFoundError:
        raise _PackFileNotFound() from None
    except OSError:
        raise PackValidationError("unsafe_pack_file") from None
    finally:
        if file_descriptor is not None:
            os.close(file_descriptor)
        os.close(directory_descriptor)


def _yaml_mapping_from_bytes(raw: bytes) -> Mapping[str, Any]:
    try:
        value = yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeError, yaml.YAMLError):
        raise PackValidationError("invalid_pack_file") from None
    if not isinstance(value, Mapping):
        raise PackValidationError("invalid_pack_file")
    return value


def _document_relative_path(value: Any, *, required: bool) -> Path | None:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.strip()) > 1_024
    ):
        if required:
            raise PackValidationError("invalid_pack_metadata")
        return None
    relative = Path(value.strip())
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise PackValidationError("unsafe_pack_file")
    return relative


def _read_optional_anchored_document(
    root_descriptor: int, relative: Path | None
) -> bytes | None:
    if relative is None:
        return None
    try:
        return _read_anchored_file(root_descriptor, relative, _MAX_YAML_BYTES)
    except _PackFileNotFound:
        return None


def _asset_declarations(value: Any) -> dict[str, tuple[Path, str]]:
    if value is None:
        return {}
    if not isinstance(value, Mapping) or len(value) > _MAX_ASSETS:
        raise PackValidationError("invalid_pack_metadata")
    result: dict[str, tuple[Path, str]] = {}
    for name, raw_path in value.items():
        if not isinstance(name, str) or not _ASSET_ID_PATTERN.fullmatch(name):
            raise PackValidationError("invalid_pack_metadata")
        if not isinstance(raw_path, str) or len(raw_path) > 1_024:
            raise PackValidationError("invalid_pack_metadata")
        relative = Path(raw_path)
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or not relative.parts
            or relative.parts[0] != "assets"
        ):
            raise PackValidationError("unsafe_pack_file")
        media_type = _ASSET_MEDIA_TYPES.get(relative.suffix.lower())
        if media_type is None:
            raise PackValidationError("invalid_pack_file")
        result[name] = (relative, media_type)
    return result


def read_organization_pack_asset(
    configured_path: str | Path, asset_name: str
) -> tuple[bytes, str]:
    """Read a declared image through anchored, no-follow descriptors."""

    root = _pack_root(configured_path)
    root_descriptor = _open_pack_root_nofollow(root)
    try:
        metadata = _yaml_mapping_from_bytes(
            _read_anchored_file(root_descriptor, Path("pack.yaml"), _MAX_YAML_BYTES)
        )
        _validate_metadata(metadata)
        assets = _asset_declarations(metadata.get("assets", {}))
        if not isinstance(asset_name, str) or asset_name not in assets:
            raise PackValidationError("invalid_pack_file")
        relative, media_type = assets[asset_name]
        return _read_anchored_file(root_descriptor, relative, 5_242_880), media_type
    finally:
        os.close(root_descriptor)


def _open_anchored_directory(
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


def _validate_anchored_regular_file(
    root_descriptor: int, relative: Path, maximum: int
) -> None:
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise PackValidationError("unsafe_pack_file")
    directory_descriptor = _open_anchored_directory(
        root_descriptor, tuple(relative.parts[:-1])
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
            relative.parts[-1], flags, dir_fd=directory_descriptor
        )
        opened = os.fstat(file_descriptor)
        if not stat.S_ISREG(opened.st_mode) or opened.st_size > maximum:
            raise PackValidationError("invalid_pack_file")
    except PackValidationError:
        raise
    except OSError:
        raise PackValidationError("unsafe_pack_file") from None
    finally:
        if file_descriptor is not None:
            os.close(file_descriptor)
        os.close(directory_descriptor)


def _asset_inventory_anchored(root_descriptor: int) -> list[str]:
    try:
        assets_descriptor = _open_anchored_directory(root_descriptor, ("assets",))
    except FileNotFoundError:
        return []
    except OSError:
        raise PackValidationError("unsafe_pack_file") from None
    os.close(assets_descriptor)

    inventory: list[str] = []
    directories: list[tuple[str, ...]] = [("assets",)]
    scanned = 0
    while directories:
        relative_directory = directories.pop()
        directory_descriptor: int | None = None
        try:
            directory_descriptor = _open_anchored_directory(
                root_descriptor, relative_directory
            )
            with os.scandir(directory_descriptor) as entries:
                for entry in entries:
                    scanned += 1
                    if scanned > _MAX_ASSET_INVENTORY_FILES:
                        raise PackValidationError("invalid_pack_file")
                    if entry.is_symlink():
                        raise PackValidationError("unsafe_pack_file")
                    relative = relative_directory + (entry.name,)
                    if entry.is_dir(follow_symlinks=False):
                        directories.append(relative)
                    elif entry.is_file(follow_symlinks=False):
                        inventory.append(Path(*relative).as_posix())
                    else:
                        raise PackValidationError("invalid_pack_file")
        except PackValidationError:
            raise
        except OSError:
            raise PackValidationError("unsafe_pack_file") from None
        finally:
            if directory_descriptor is not None:
                os.close(directory_descriptor)
    return sorted(inventory)


def _run_non_authoritative_containment_probe(
    root: Path, relative: Path, *, required: bool
) -> None:
    """Retain legacy race-test callbacks without trusting their path result."""

    try:
        _contained_file(root, relative.as_posix(), required=required)
    except PackValidationError:
        pass


def load_organization_pack(configured_path: str | Path) -> dict[str, Any]:
    """Load all declared documents through one anchored root descriptor."""

    root = _pack_root(configured_path)
    root_descriptor = _open_pack_root_nofollow(root)
    try:
        metadata_raw = _read_anchored_file(
            root_descriptor, Path("pack.yaml"), _MAX_YAML_BYTES
        )
        metadata = _yaml_mapping_from_bytes(metadata_raw)
        pack_id, label, compatibility, files = _validate_metadata(metadata)

        org_relative = _document_relative_path(
            files.get("org_chart", "org-chart.yaml"), required=True
        )
        assert org_relative is not None
        mappings_relative = _document_relative_path(
            files.get("role_mappings", "role-mappings.yaml"), required=False
        )
        theme_relative = _document_relative_path(
            files.get("theme", "theme.yaml"), required=False
        )
        links_relative = _document_relative_path(
            files.get("links", "links.yaml"), required=False
        )

        org_raw = _read_anchored_file(
            root_descriptor, org_relative, _MAX_YAML_BYTES
        )
        mappings_raw = _read_optional_anchored_document(
            root_descriptor, mappings_relative
        )
        theme_raw = _read_optional_anchored_document(root_descriptor, theme_relative)
        links_raw = _read_optional_anchored_document(root_descriptor, links_relative)

        organization, role_ids, counts = _validate_org_chart(
            _yaml_mapping_from_bytes(org_raw)
        )
        role_mappings = (
            _validate_role_mappings(_yaml_mapping_from_bytes(mappings_raw), role_ids)
            if mappings_raw is not None
            else {}
        )
        theme = (
            _validate_theme(_yaml_mapping_from_bytes(theme_raw))
            if theme_raw is not None
            else {}
        )
        links = (
            _validate_links(_yaml_mapping_from_bytes(links_raw))
            if links_raw is not None
            else []
        )
        named_assets = _asset_declarations(metadata.get("assets", {}))
        for relative, _ in named_assets.values():
            _validate_anchored_regular_file(
                root_descriptor, relative, 5_242_880
            )
        if theme.get("header_asset") not in {None, *named_assets}:
            raise PackValidationError("invalid_theme")
        _asset_inventory_anchored(root_descriptor)

        for relative, required in (
            (Path("pack.yaml"), True),
            (org_relative, True),
            (mappings_relative, False),
            (theme_relative, False),
            (links_relative, False),
        ):
            if relative is not None:
                _run_non_authoritative_containment_probe(
                    root, relative, required=required
                )
    finally:
        os.close(root_descriptor)

    return {
        "schema_version": PACK_SCHEMA_VERSION,
        "id": pack_id,
        "label": label,
        "plugin_compatibility": compatibility,
        "organization": organization,
        "role_mappings": role_mappings,
        "theme": theme,
        "links": links,
        "assets": {
            name: {"media_type": media_type}
            for name, (_, media_type) in sorted(named_assets.items())
        },
        "counts": counts,
    }


def load_configured_organization_pack(settings: Mapping[str, Any]) -> dict[str, Any]:
    """Load the path held in this plugin's non-secret settings mapping."""

    if not isinstance(settings, Mapping):
        raise PackValidationError("pack_path_not_configured")
    return load_organization_pack(settings.get("pack_path", ""))
