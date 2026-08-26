from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
PACK_LOADER_PATH = REPO_ROOT / "dashboard" / "pack_loader.py"
DEMO_PACK = REPO_ROOT / "demo-pack"


def load_pack_loader():
    assert PACK_LOADER_PATH.is_file(), "production pack loader is missing"
    module_name = "developer_org_plugin_pack_loader_test"
    spec = importlib.util.spec_from_file_location(module_name, PACK_LOADER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def write_demo_pack(root: Path) -> Path:
    pack = root / "demo-pack"
    pack.mkdir()
    (pack / "assets").mkdir()
    (pack / "pack.yaml").write_text(
        yaml.safe_dump(
            {
                "schema_version": "1.0.0",
                "id": "demo-engineering",
                "label": "Demo Engineering",
                "plugin_compatibility": ">=0.1.0,<0.2.0",
                "files": {
                    "org_chart": "org-chart.yaml",
                    "role_mappings": "role-mappings.yaml",
                    "theme": "theme.yaml",
                    "links": "links.yaml",
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (pack / "org-chart.yaml").write_text(
        yaml.safe_dump(
            {
                "lead": {
                    "id": "delivery-lead",
                    "label": "Delivery Lead",
                    "title": "Engineering lead",
                    "summary": "Coordinates the demo engineering group.",
                },
                "sections": [
                    {
                        "id": "build",
                        "label": "Build",
                        "roles": [
                            {
                                "id": "software-developer",
                                "label": "Software Developer",
                                "title": "Implementation",
                                "summary": "Builds reviewed changes.",
                            }
                        ],
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (pack / "role-mappings.yaml").write_text(
        yaml.safe_dump(
            {"mappings": {"Developer": "software-developer"}},
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (pack / "theme.yaml").write_text(
        yaml.safe_dump(
            {"theme": {"accent": "primary", "density": "comfortable"}},
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (pack / "links.yaml").write_text(
        yaml.safe_dump({"links": []}, sort_keys=False),
        encoding="utf-8",
    )
    return pack


def test_loads_configured_compatible_pack_and_counts_roles(tmp_path: Path):
    loader = load_pack_loader()
    pack = write_demo_pack(tmp_path)

    loaded = loader.load_configured_organization_pack({"pack_path": str(pack)})

    assert loaded["schema_version"] == "1.0.0"
    assert loaded["id"] == "demo-engineering"
    assert loaded["label"] == "Demo Engineering"
    assert loaded["organization"]["lead"]["id"] == "delivery-lead"
    assert loaded["role_mappings"] == {"Developer": "software-developer"}
    assert loaded["theme"] == {"accent": "primary", "density": "comfortable"}
    assert loaded["links"] == []
    assert loaded["counts"] == {"sections": 1, "roles": 2}
    assert "pack_path" not in loaded
    assert "source" not in loaded


def test_repository_demo_pack_exercises_complete_optional_rich_contract():
    loader = load_pack_loader()

    loaded = loader.load_organization_pack(DEMO_PACK)
    organization = loaded["organization"]
    roles = [organization["lead"]] + [
        role
        for section in organization["sections"]
        for role in section["roles"]
    ]

    assert loaded["counts"] == {"sections": 3, "roles": 7}
    assert organization["overview"]["title"] == "Hermes agent org chart"
    assert len(organization["workflow_steps"]) == 8
    assert [level["id"] for level in organization["verification_levels"]] == [
        "V1",
        "V2",
        "V3",
        "V4",
    ]
    assert len(organization["invoke_matrix"]) == 9
    assert len(organization["role_aliases"]) == 4
    assert organization["proposed_capabilities"]
    assert all(section.get("description") and section.get("lane") for section in organization["sections"])
    for role in roles:
        assert set(
            (
                "position",
                "model",
                "mission",
                "reports_to",
                "activation",
                "responsibilities",
                "tool_focus",
                "invoke_for",
                "runtime_policy",
            )
        ) <= set(role)


def test_load_projects_optional_rich_org_chart_fields(tmp_path: Path):
    loader = load_pack_loader()
    pack = write_demo_pack(tmp_path)
    chart_path = pack / "org-chart.yaml"
    chart = yaml.safe_load(chart_path.read_text(encoding="utf-8"))
    chart.update(
        {
            "overview": {
                "title": "Hermes agent org chart",
                "description": "A pack-defined operating model.",
                "badges": ["Lead-directed", "Verification gated"],
            },
            "workflow_steps": ["Route the request", "Verify the result"],
            "verification_levels": [
                {
                    "id": "V1",
                    "label": "Logical verification",
                    "detail": "Check behavior and implementation logic.",
                }
            ],
            "invoke_matrix": [
                {
                    "primary_role_id": "software-developer",
                    "supporting_role_ids": ["delivery-lead"],
                    "trigger": "A reviewed change is ready to build.",
                    "verification": "Run the required checks.",
                }
            ],
            "role_aliases": [
                {
                    "role_id": "software-developer",
                    "aliases": ["Builder", "Implementer"],
                }
            ],
            "proposed_capabilities": [
                {
                    "name": "Accessibility specialist",
                    "detail": "Proposed for focused accessibility reviews.",
                }
            ],
        }
    )
    chart["lead"].update(
        {
            "position": "Executive lead",
            "model": "Host-selected model",
            "mission": "Own delivery from request through evidence.",
            "reports_to": "Operator",
            "activation": "Always active",
            "responsibilities": ["Route work", "Confirm completion"],
            "tool_focus": ["Planning", "Verification"],
            "invoke_for": ["Orchestration"],
            "runtime_policy": {
                "default_execution_mode": "persistent_role_instance",
                "worktree_strategy": "shared",
                "allowed_execution_modes": [
                    "persistent_role_instance",
                    "delegated_subagent",
                ],
                "context_length_policy": "max_supported",
                "context_policy": "full_context",
                "side_effects_allowed": True,
            },
        }
    )
    chart["sections"][0].update(
        {
            "description": "Roles that build and verify changes.",
            "lane": "Delivery",
        }
    )
    chart["sections"][0]["roles"][0].update(
        {
            "position": "Implementation specialist",
            "model": "Pack-selected model policy",
            "mission": "Build approved changes.",
            "reports_to": "Delivery Lead",
            "activation": "After approval",
            "responsibilities": ["Write tests", "Implement changes"],
            "tool_focus": ["Code", "Tests"],
            "invoke_for": ["Feature work", "Bug fixes"],
            "runtime_policy": {
                "default_execution_mode": "standalone_fresh_session",
                "worktree_strategy": "isolated_required",
            },
        }
    )
    chart_path.write_text(yaml.safe_dump(chart, sort_keys=False), encoding="utf-8")

    loaded = loader.load_organization_pack(pack)["organization"]

    assert loaded["overview"] == chart["overview"]
    assert loaded["workflow_steps"] == chart["workflow_steps"]
    assert loaded["verification_levels"] == chart["verification_levels"]
    assert loaded["invoke_matrix"] == chart["invoke_matrix"]
    assert loaded["role_aliases"] == chart["role_aliases"]
    assert loaded["proposed_capabilities"] == chart["proposed_capabilities"]
    assert loaded["lead"]["runtime_policy"] == chart["lead"]["runtime_policy"]
    assert loaded["sections"][0]["description"] == chart["sections"][0]["description"]
    assert loaded["sections"][0]["lane"] == chart["sections"][0]["lane"]
    assert loaded["sections"][0]["roles"][0] == chart["sections"][0]["roles"][0]


def test_rejects_duplicate_runtime_allowed_execution_modes(tmp_path: Path):
    loader = load_pack_loader()
    pack = write_demo_pack(tmp_path)
    chart_path = pack / "org-chart.yaml"
    chart = yaml.safe_load(chart_path.read_text(encoding="utf-8"))
    chart["lead"]["runtime_policy"] = {
        "allowed_execution_modes": [
            "standalone_fresh_session",
            "standalone_fresh_session",
        ]
    }
    chart_path.write_text(yaml.safe_dump(chart, sort_keys=False), encoding="utf-8")

    with pytest.raises(loader.PackValidationError) as caught:
        loader.load_organization_pack(pack)

    assert caught.value.code == "invalid_org_chart"
    assert str(pack) not in str(caught.value)


@pytest.mark.parametrize(
    "invalid_case",
    [
        "workflow_cardinality",
        "role_list_cardinality",
        "unknown_invoke_role",
        "unknown_alias_role",
        "duplicate_verification_id",
    ],
)
def test_rejects_excessive_or_inconsistent_rich_org_chart_fields(
    tmp_path: Path, invalid_case: str
):
    loader = load_pack_loader()
    pack = write_demo_pack(tmp_path)
    chart_path = pack / "org-chart.yaml"
    chart = yaml.safe_load(chart_path.read_text(encoding="utf-8"))

    if invalid_case == "workflow_cardinality":
        chart["workflow_steps"] = [f"Step {index}" for index in range(33)]
    elif invalid_case == "role_list_cardinality":
        chart["lead"]["responsibilities"] = [
            f"Responsibility {index}" for index in range(65)
        ]
    elif invalid_case == "unknown_invoke_role":
        chart["invoke_matrix"] = [
            {
                "primary_role_id": "unpublished-role",
                "supporting_role_ids": ["delivery-lead"],
                "trigger": "A trigger",
                "verification": "A verification gate",
            }
        ]
    elif invalid_case == "unknown_alias_role":
        chart["role_aliases"] = [
            {"role_id": "unpublished-role", "aliases": ["Unknown"]}
        ]
    else:
        chart["verification_levels"] = [
            {"id": "V1", "label": "First", "detail": "First detail"},
            {"id": "V1", "label": "Duplicate", "detail": "Duplicate detail"},
        ]
    chart_path.write_text(yaml.safe_dump(chart, sort_keys=False), encoding="utf-8")

    with pytest.raises(loader.PackValidationError) as caught:
        loader.load_organization_pack(pack)

    assert caught.value.code == "invalid_org_chart"
    assert str(pack) not in str(caught.value)


@pytest.mark.parametrize("operation", ["load", "asset"])
def test_pack_operations_accept_symlinked_ancestor(
    tmp_path: Path, operation: str
):
    loader = load_pack_loader()
    physical_parent = tmp_path / "physical-parent"
    physical_parent.mkdir()
    pack = write_demo_pack(physical_parent)
    alias_parent = tmp_path / "alias-parent"
    alias_parent.symlink_to(physical_parent, target_is_directory=True)
    configured = alias_parent / pack.name

    assert alias_parent.is_symlink()
    assert not configured.is_symlink()
    assert configured.resolve(strict=True) == pack.resolve(strict=True)

    if operation == "load":
        loaded = loader.load_organization_pack(configured)

        assert loaded["id"] == "demo-engineering"
        assert loaded["counts"] == {"sections": 1, "roles": 2}
        return

    asset = pack / "assets" / "diagram.svg"
    asset.write_bytes(b"<svg/>\n")
    metadata = yaml.safe_load((pack / "pack.yaml").read_text(encoding="utf-8"))
    metadata["assets"] = {"diagram": "assets/diagram.svg"}
    (pack / "pack.yaml").write_text(
        yaml.safe_dump(metadata, sort_keys=False), encoding="utf-8"
    )

    content, media_type = loader.read_organization_pack_asset(configured, "diagram")

    assert content == b"<svg/>\n"
    assert media_type == "image/svg+xml"


def test_unresolvable_symlinked_ancestor_reports_pack_not_found(tmp_path: Path):
    loader = load_pack_loader()
    missing_target = tmp_path / "private-missing-root-sentinel"
    alias_parent = tmp_path / "broken-ancestor-alias"
    alias_parent.symlink_to(missing_target, target_is_directory=True)
    configured = alias_parent / "demo-pack"

    with pytest.raises(loader.PackValidationError) as caught:
        loader.load_organization_pack(configured)

    assert caught.value.code == "pack_not_found"
    assert str(alias_parent) not in str(caught.value)
    assert str(missing_target) not in str(caught.value)


def test_rejects_unsupported_pack_schema_version(tmp_path: Path):
    loader = load_pack_loader()
    pack = write_demo_pack(tmp_path)
    metadata = yaml.safe_load((pack / "pack.yaml").read_text(encoding="utf-8"))
    metadata["schema_version"] = "2.0.0"
    (pack / "pack.yaml").write_text(yaml.safe_dump(metadata), encoding="utf-8")

    with pytest.raises(loader.PackValidationError) as caught:
        loader.load_organization_pack(pack)

    assert caught.value.code == "unsupported_schema_version"
    assert str(pack) not in str(caught.value)


def test_rejects_plugin_incompatible_pack(tmp_path: Path):
    loader = load_pack_loader()
    pack = write_demo_pack(tmp_path)
    metadata = yaml.safe_load((pack / "pack.yaml").read_text(encoding="utf-8"))
    metadata["plugin_compatibility"] = ">=0.2.0,<0.3.0"
    (pack / "pack.yaml").write_text(yaml.safe_dump(metadata), encoding="utf-8")

    with pytest.raises(loader.PackValidationError) as caught:
        loader.load_organization_pack(pack)

    assert caught.value.code == "incompatible_plugin_version"
    assert "0.1.1" not in str(caught.value)


def test_rejects_configured_pack_path_with_traversal(tmp_path: Path):
    loader = load_pack_loader()
    pack = write_demo_pack(tmp_path)
    configured = pack.parent / "unused" / ".." / pack.name

    with pytest.raises(loader.PackValidationError) as caught:
        loader.load_configured_organization_pack({"pack_path": str(configured)})

    assert caught.value.code == "unsafe_pack_path"
    assert str(tmp_path) not in str(caught.value)


def test_rejects_relative_configured_pack_path():
    loader = load_pack_loader()

    with pytest.raises(loader.PackValidationError) as caught:
        loader.load_organization_pack(Path("relative-pack"))

    assert caught.value.code == "unsafe_pack_path"
    assert "relative-pack" not in str(caught.value)


def test_rejects_final_configured_pack_root_symlink(tmp_path: Path):
    loader = load_pack_loader()
    pack = write_demo_pack(tmp_path)
    linked_pack = tmp_path / "linked-pack"
    linked_pack.symlink_to(pack, target_is_directory=True)

    with pytest.raises(loader.PackValidationError) as caught:
        loader.load_organization_pack(linked_pack)

    assert caught.value.code == "unsafe_pack_path"
    assert str(pack) not in str(caught.value)


def test_rejects_pack_file_symlink_escape(tmp_path: Path):
    loader = load_pack_loader()
    pack = write_demo_pack(tmp_path)
    outside = tmp_path / "outside.yaml"
    outside.write_text("lead: {}\nsections: []\n", encoding="utf-8")
    (pack / "org-chart.yaml").unlink()
    (pack / "org-chart.yaml").symlink_to(outside)

    with pytest.raises(loader.PackValidationError) as caught:
        loader.load_organization_pack(pack)

    assert caught.value.code == "unsafe_pack_file"
    assert str(outside) not in str(caught.value)


def test_rejects_file_mapping_that_escapes_pack_directory(tmp_path: Path):
    loader = load_pack_loader()
    pack = write_demo_pack(tmp_path)
    metadata = yaml.safe_load((pack / "pack.yaml").read_text(encoding="utf-8"))
    metadata["files"]["theme"] = "../outside.yaml"
    (pack / "pack.yaml").write_text(yaml.safe_dump(metadata), encoding="utf-8")
    (tmp_path / "outside.yaml").write_text("theme: {}\n", encoding="utf-8")

    with pytest.raises(loader.PackValidationError) as caught:
        loader.load_organization_pack(pack)

    assert caught.value.code == "unsafe_pack_file"
    assert str(tmp_path) not in str(caught.value)


def test_named_pack_asset_is_contained_without_exposing_its_source_path(tmp_path: Path):
    loader = load_pack_loader()
    pack = write_demo_pack(tmp_path)
    asset = pack / "assets" / "diagram-mark.svg"
    asset.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8">'
        '<path fill="currentColor" d="M1 1h6v6H1z"/></svg>\n',
        encoding="utf-8",
    )
    metadata = yaml.safe_load((pack / "pack.yaml").read_text(encoding="utf-8"))
    metadata["assets"] = {"diagram_mark": "assets/diagram-mark.svg"}
    (pack / "pack.yaml").write_text(yaml.safe_dump(metadata), encoding="utf-8")

    loaded = loader.load_organization_pack(pack)
    content, media_type = loader.resolve_organization_pack_asset(pack, "diagram_mark")

    assert loaded["assets"] == {
        "diagram_mark": {"media_type": "image/svg+xml"}
    }
    assert content == asset.read_bytes()
    assert not isinstance(content, Path)
    assert media_type == "image/svg+xml"
    assert str(pack) not in str(loaded)


def test_loaded_pack_projects_public_fields_at_every_nested_boundary(tmp_path: Path):
    loader = load_pack_loader()
    pack = write_demo_pack(tmp_path)
    sentinel = "PRIVATE-PACK-SENTINEL"

    metadata_path = pack / "pack.yaml"
    metadata = yaml.safe_load(metadata_path.read_text(encoding="utf-8"))
    metadata["private"] = sentinel
    metadata["files"]["private"] = sentinel
    metadata["asset_private"] = sentinel
    metadata["assets"] = {"diagram_mark": "assets/private-pack-sentinel.svg"}
    metadata_path.write_text(yaml.safe_dump(metadata), encoding="utf-8")
    (pack / "assets" / "private-pack-sentinel.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg"><!-- {sentinel} --></svg>\n',
        encoding="utf-8",
    )

    organization_path = pack / "org-chart.yaml"
    organization = yaml.safe_load(organization_path.read_text(encoding="utf-8"))
    organization["private"] = sentinel
    organization["lead"]["private"] = sentinel
    organization["sections"][0]["private"] = sentinel
    organization["sections"][0]["roles"][0]["private"] = sentinel
    organization_path.write_text(yaml.safe_dump(organization), encoding="utf-8")

    mappings_path = pack / "role-mappings.yaml"
    mappings = yaml.safe_load(mappings_path.read_text(encoding="utf-8"))
    mappings["private"] = sentinel
    mappings_path.write_text(yaml.safe_dump(mappings), encoding="utf-8")

    theme_path = pack / "theme.yaml"
    theme = yaml.safe_load(theme_path.read_text(encoding="utf-8"))
    theme["private"] = sentinel
    theme["theme"]["private"] = sentinel
    theme_path.write_text(yaml.safe_dump(theme), encoding="utf-8")

    links_path = pack / "links.yaml"
    links = {
        "private": sentinel,
        "links": [
            {
                "label": "Public documentation",
                "url": "https://example.invalid/docs",
                "private": sentinel,
            }
        ],
    }
    links_path.write_text(yaml.safe_dump(links), encoding="utf-8")

    loaded = loader.load_organization_pack(pack)

    assert set(loaded) == {
        "schema_version",
        "id",
        "label",
        "plugin_compatibility",
        "organization",
        "role_mappings",
        "theme",
        "links",
        "assets",
        "counts",
    }
    assert loaded["organization"] == {
        "lead": {
            "id": "delivery-lead",
            "label": "Delivery Lead",
            "title": "Engineering lead",
            "summary": "Coordinates the demo engineering group.",
        },
        "sections": [
            {
                "id": "build",
                "label": "Build",
                "roles": [
                    {
                        "id": "software-developer",
                        "label": "Software Developer",
                        "title": "Implementation",
                        "summary": "Builds reviewed changes.",
                    }
                ],
            }
        ],
    }
    assert loaded["role_mappings"] == {"Developer": "software-developer"}
    assert loaded["theme"] == {"accent": "primary", "density": "comfortable"}
    assert loaded["links"] == [
        {"label": "Public documentation", "url": "https://example.invalid/docs"}
    ]
    assert loaded["assets"] == {
        "diagram_mark": {"media_type": "image/svg+xml"}
    }
    assert sentinel not in json.dumps(loaded)


@pytest.mark.parametrize(
    ("document_name", "document_kind", "attack"),
    [
        ("pack.yaml", "metadata", "file"),
        ("org-chart.yaml", "organization", "file"),
        ("role-mappings.yaml", "mappings", "file"),
        ("theme.yaml", "theme", "file"),
        ("links.yaml", "links", "file"),
        ("org-chart.yaml", "organization", "directory"),
        ("role-mappings.yaml", "mappings", "directory"),
        ("theme.yaml", "theme", "directory"),
        ("links.yaml", "links", "directory"),
        (None, None, "asset-cardinality"),
    ],
    ids=[
        "pack-file-swap",
        "organization-file-swap",
        "mappings-file-swap",
        "theme-file-swap",
        "links-file-swap",
        "organization-directory-swap",
        "mappings-directory-swap",
        "theme-directory-swap",
        "links-directory-swap",
        "asset-inventory-cardinality",
    ],
)
def test_pack_loader_rejects_yaml_symlink_swap_after_containment_check(
    tmp_path: Path,
    document_name: str | None,
    document_kind: str | None,
    attack: str,
):
    loader = load_pack_loader()
    pack = write_demo_pack(tmp_path)

    if attack == "asset-cardinality":
        setattr(loader, "_MAX_ASSET_INVENTORY_FILES", 2)
        (pack / "assets" / "extra-one.svg").write_text("<svg/>\n", encoding="utf-8")
        (pack / "assets" / "extra-two.svg").write_text("<svg/>\n", encoding="utf-8")
        (pack / "assets" / "extra-three.svg").write_text("<svg/>\n", encoding="utf-8")

        with pytest.raises(loader.PackValidationError) as caught:
            loader.load_organization_pack(pack)

        assert caught.value.code == "invalid_pack_file"
        return

    assert document_name is not None and document_kind is not None
    sentinel = f"PRIVATE-{document_kind.upper()}-RACE-SENTINEL"
    metadata_path = pack / "pack.yaml"
    metadata = yaml.safe_load(metadata_path.read_text(encoding="utf-8"))
    source_documents = {
        "organization": yaml.safe_load(
            (pack / "org-chart.yaml").read_text(encoding="utf-8")
        ),
        "mappings": yaml.safe_load(
            (pack / "role-mappings.yaml").read_text(encoding="utf-8")
        ),
        "theme": yaml.safe_load((pack / "theme.yaml").read_text(encoding="utf-8")),
        "links": yaml.safe_load((pack / "links.yaml").read_text(encoding="utf-8")),
    }
    if document_kind == "metadata":
        outside_document = dict(metadata)
        outside_document["label"] = sentinel
    elif document_kind == "organization":
        outside_document = source_documents[document_kind]
        outside_document["lead"]["label"] = sentinel
        outside_document["lead"]["summary"] = sentinel
        outside_document["sections"][0]["label"] = sentinel
        for role in outside_document["sections"][0]["roles"]:
            role["label"] = sentinel
            role["summary"] = sentinel
    elif document_kind == "mappings":
        outside_document = {
            "mappings": {
                sentinel: "software-developer",
                "Developer": "software-developer",
            }
        }
    elif document_kind == "theme":
        outside_document = {"theme": {"accent": sentinel, "density": "comfortable"}}
    else:
        outside_document = {
            "links": [{"label": sentinel, "url": "https://example.invalid/docs"}]
        }

    file_keys = {
        "org-chart.yaml": "org_chart",
        "role-mappings.yaml": "role_mappings",
        "theme.yaml": "theme",
        "links.yaml": "links",
    }
    target_relative = Path(document_name)
    target_path = pack / target_relative
    outside = tmp_path / f"outside-{document_name}"
    outside.write_text(
        yaml.safe_dump(outside_document, sort_keys=False), encoding="utf-8"
    )
    nested: Path | None = None
    nested_safe: Path | None = None
    outside_directory: Path | None = None
    if attack == "directory":
        nested = pack / "documents"
        nested.mkdir()
        nested_safe = pack / "documents-safe"
        target_relative = Path("documents") / document_name
        target_path.rename(pack / target_relative)
        target_path = pack / target_relative
        metadata["files"][file_keys[document_name]] = target_relative.as_posix()
        metadata_path.write_text(
            yaml.safe_dump(metadata, sort_keys=False), encoding="utf-8"
        )
        outside_directory = tmp_path / f"outside-{document_kind}-directory"
        outside_directory.mkdir()
        outside = outside_directory / document_name
        outside.write_text(
            yaml.safe_dump(outside_document, sort_keys=False), encoding="utf-8"
        )

    swapped = False

    def perform_swap():
        nonlocal swapped
        if swapped:
            return
        if attack == "directory":
            assert nested is not None and nested_safe is not None
            assert outside_directory is not None
            nested.rename(nested_safe)
            nested.symlink_to(outside_directory, target_is_directory=True)
        else:
            target_path.unlink()
            target_path.symlink_to(outside)
        swapped = True

    original_contained = loader._contained_file

    def swap_after_containment(root: Path, value, *, required: bool):
        result = original_contained(root, value, required=required)
        if Path(str(value)) == target_relative:
            perform_swap()
        return result

    original_anchored_read = loader._read_anchored_file

    def swap_before_anchored_read(root_descriptor: int, relative: Path, maximum: int):
        if relative == target_relative:
            perform_swap()
        return original_anchored_read(root_descriptor, relative, maximum)

    setattr(loader, "_contained_file", swap_after_containment)
    setattr(loader, "_read_anchored_file", swap_before_anchored_read)

    try:
        loaded = loader.load_organization_pack(pack)
    except loader.PackValidationError as exc:
        assert swapped is True
        assert sentinel not in str(exc)
        return

    assert swapped is True
    assert sentinel not in json.dumps(loaded)


@pytest.mark.parametrize("operation", ["load", "asset"])
def test_pack_root_snapshot_rejects_replacement_symlink(
    tmp_path: Path, operation: str
):
    loader = load_pack_loader()
    target_parent = tmp_path / "target-parent"
    outside_parent = tmp_path / "outside-parent"
    target_parent.mkdir()
    outside_parent.mkdir()
    target = write_demo_pack(target_parent)
    outside = write_demo_pack(outside_parent)
    sentinel = b"PRIVATE-PACK-ROOT-SENTINEL"

    outside_metadata = yaml.safe_load(
        (outside / "pack.yaml").read_text(encoding="utf-8")
    )
    outside_metadata["label"] = sentinel.decode("ascii")
    (outside / "pack.yaml").write_text(
        yaml.safe_dump(outside_metadata, sort_keys=False), encoding="utf-8"
    )
    if operation == "asset":
        for pack, content in ((target, b"SAFE-ASSET"), (outside, sentinel)):
            asset = pack / "assets" / "diagram.svg"
            asset.write_bytes(content)
            metadata = yaml.safe_load(
                (pack / "pack.yaml").read_text(encoding="utf-8")
            )
            metadata["assets"] = {"diagram": "assets/diagram.svg"}
            (pack / "pack.yaml").write_text(
                yaml.safe_dump(metadata, sort_keys=False), encoding="utf-8"
            )

    original_is_symlink = Path.is_symlink
    swapped = False

    def replace_root_after_link_check(path: Path):
        nonlocal swapped
        result = original_is_symlink(path)
        if path == target and not result and not swapped:
            target.rename(target_parent / "target-safe")
            target.symlink_to(outside, target_is_directory=True)
            swapped = True
        return result

    setattr(Path, "is_symlink", replace_root_after_link_check)
    try:
        try:
            if operation == "load":
                result = loader.load_organization_pack(target)
                encoded = json.dumps(result).encode("utf-8")
            else:
                encoded, _ = loader.read_organization_pack_asset(target, "diagram")
        except loader.PackValidationError:
            encoded = b""
    finally:
        setattr(Path, "is_symlink", original_is_symlink)

    assert swapped is True
    assert sentinel not in encoded


def test_compatibility_asset_helper_returns_opened_bytes_after_path_replacement(
    tmp_path: Path,
):
    loader = load_pack_loader()
    pack = write_demo_pack(tmp_path)
    safe_bytes = b"SAFE-COMPATIBILITY-ASSET"
    sentinel = b"PRIVATE-COMPATIBILITY-ASSET-SENTINEL"
    asset = pack / "assets" / "diagram.svg"
    asset.write_bytes(safe_bytes)
    outside = tmp_path / "outside.svg"
    outside.write_bytes(sentinel)
    metadata = yaml.safe_load((pack / "pack.yaml").read_text(encoding="utf-8"))
    metadata["assets"] = {"diagram": "assets/diagram.svg"}
    (pack / "pack.yaml").write_text(
        yaml.safe_dump(metadata, sort_keys=False), encoding="utf-8"
    )
    swapped = False

    def replace_asset():
        nonlocal swapped
        if not swapped:
            asset.unlink()
            asset.symlink_to(outside)
            swapped = True

    original_contained = loader._contained_file

    def swap_after_containment(root: Path, value, *, required: bool):
        result = original_contained(root, value, required=required)
        if value == "assets/diagram.svg":
            replace_asset()
        return result

    original_anchored_read = loader._read_anchored_file

    def swap_after_anchored_read(root_descriptor: int, relative: Path, maximum: int):
        content = original_anchored_read(root_descriptor, relative, maximum)
        if relative == Path("assets/diagram.svg"):
            replace_asset()
        return content

    setattr(loader, "_contained_file", swap_after_containment)
    setattr(loader, "_read_anchored_file", swap_after_anchored_read)

    content, media_type = loader.resolve_organization_pack_asset(pack, "diagram")
    served = content.read_bytes() if isinstance(content, Path) else content

    assert swapped is True
    assert served == safe_bytes
    assert sentinel not in served
    assert not isinstance(content, Path)
    assert media_type == "image/svg+xml"


def test_pack_load_keeps_one_root_snapshot_through_asset_inventory(tmp_path: Path):
    loader = load_pack_loader()
    target_parent = tmp_path / "target-parent"
    replacement_parent = tmp_path / "replacement-parent"
    target_parent.mkdir()
    replacement_parent.mkdir()
    target = write_demo_pack(target_parent)
    replacement = write_demo_pack(replacement_parent)
    asset = target / "assets" / "diagram.svg"
    asset.write_text("<svg/>\n", encoding="utf-8")
    metadata = yaml.safe_load((target / "pack.yaml").read_text(encoding="utf-8"))
    metadata["assets"] = {"diagram": "assets/diagram.svg"}
    (target / "pack.yaml").write_text(
        yaml.safe_dump(metadata, sort_keys=False), encoding="utf-8"
    )
    original_open_root = loader._open_pack_root_nofollow
    swapped = False

    def replace_with_regular_directory_after_root_open(root: Path):
        nonlocal swapped
        descriptor = original_open_root(root)
        if not swapped:
            target.rename(target_parent / "target-safe")
            replacement.rename(target)
            swapped = True
        return descriptor

    setattr(loader, "_open_pack_root_nofollow", replace_with_regular_directory_after_root_open)

    loaded = loader.load_organization_pack(target)

    assert swapped is True
    assert loaded["assets"] == {"diagram": {"media_type": "image/svg+xml"}}
