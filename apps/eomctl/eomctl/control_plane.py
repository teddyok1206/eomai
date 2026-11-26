"""Reviewed operator commands for the Codex execution control plane."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Literal

import typer
from eom_catalog_service.knowledge_item_v07_activation import KnowledgeItemV07Activation
from eom_content_pack import ContentPackError
from eom_orchestrator.control_bootstrap import (
    bootstrap_knowledge_analysis_control_plane,
    bootstrap_standard_control_plane,
)
from eom_orchestrator.control_service import ControlPlaneError
from eom_orchestrator.customer_support_bootstrap import (
    bootstrap_customer_support_control_plane,
)
from eom_orchestrator.database import build_engine
from eom_orchestrator.kakao_support_bootstrap import (
    bootstrap_kakao_concepts,
    bootstrap_kakao_reports,
)
from eom_orchestrator.knowledge_item_bootstrap import bootstrap_knowledge_item_control_plane
from eom_orchestrator.legacy_item_editorial_compatibility_bootstrap import (
    bootstrap_legacy_item_editorial_compatibility_control_plane,
)
from eom_orchestrator.legacy_item_extraction_bootstrap import (
    bootstrap_legacy_item_extraction_control_plane,
)
from eom_orchestrator.pdf_document_review_bootstrap import (
    bootstrap_pdf_document_review_control_plane,
)
from eom_orchestrator.settings import Settings

from eomctl.codex_runtime import codex_runtime_app
from eomctl.inference_transfer_controls import inference_transfer_control_app
from eomctl.shared_slots import shared_slots_app

control_plane_app = typer.Typer(no_args_is_help=True)
control_plane_app.add_typer(codex_runtime_app, name="codex-runtime")
control_plane_app.add_typer(inference_transfer_control_app, name="inference-transfer")
control_plane_app.add_typer(shared_slots_app, name="shared-slots")
KAKAO_SUPPORT_INSTRUCTION_OPTION = typer.Option(
    ..., "--instruction-path", exists=True, file_okay=True, dir_okay=False, resolve_path=True
)
STANDARD_CONFIG_DIRECTORY_OPTION = typer.Option(
    ...,
    "--config-directory",
    exists=True,
    file_okay=False,
    dir_okay=True,
    resolve_path=True,
    help="Reviewed absolute standard-item bootstrap directory",
)
KNOWLEDGE_ANALYSIS_CONFIG_DIRECTORY_OPTION = typer.Option(
    ...,
    "--config-directory",
    exists=True,
    file_okay=False,
    dir_okay=True,
    resolve_path=True,
    help="Reviewed absolute knowledge-analysis bootstrap directory",
)
KNOWLEDGE_ITEM_CONFIG_DIRECTORY_OPTION = typer.Option(
    ...,
    "--config-directory",
    exists=True,
    file_okay=False,
    dir_okay=True,
    resolve_path=True,
    help="Reviewed absolute knowledge-grounded-item bootstrap directory",
)
LEGACY_ITEM_EXTRACTION_CONFIG_DIRECTORY_OPTION = typer.Option(
    ...,
    "--config-directory",
    exists=True,
    file_okay=False,
    dir_okay=True,
    resolve_path=True,
    help="Reviewed absolute legacy-item-extraction bootstrap directory",
)
LEGACY_ITEM_EDITORIAL_COMPATIBILITY_CONFIG_DIRECTORY_OPTION = typer.Option(
    ...,
    "--config-directory",
    exists=True,
    file_okay=False,
    dir_okay=True,
    resolve_path=True,
    help="Reviewed absolute legacy-item editorial-compatibility bootstrap directory",
)
CUSTOMER_SUPPORT_CONFIG_DIRECTORY_OPTION = typer.Option(
    ...,
    "--config-directory",
    exists=True,
    file_okay=False,
    dir_okay=True,
    resolve_path=True,
    help="Reviewed absolute customer-support bootstrap directory",
)
PDF_DOCUMENT_REVIEW_CONFIG_DIRECTORY_OPTION = typer.Option(
    ...,
    "--config-directory",
    exists=True,
    file_okay=False,
    dir_okay=True,
    resolve_path=True,
    help="Reviewed absolute PDF document-review bootstrap directory",
)
STANDARD_CONTENT_DIRECTORY_OPTION = typer.Option(
    None,
    "--content-directory",
    exists=True,
    file_okay=False,
    dir_okay=True,
    resolve_path=True,
    help=(
        "Reviewed canonical content directory required by standard-item "
        "reviewed-reference bootstraps"
    ),
)
V07_SOURCE_ROOT_OPTION = typer.Option(
    ..., "--source-root", exists=True, file_okay=False, dir_okay=True, resolve_path=True
)


@control_plane_app.command("bootstrap-standard")
def bootstrap_standard(
    source_commit: str = typer.Option(..., "--source-commit"),
    actor_id: str = typer.Option(..., "--actor-id"),
    evaluation_cases_total: int = typer.Option(..., "--evaluation-cases-total", min=1, max=10000),
    config_directory: Path = STANDARD_CONFIG_DIRECTORY_OPTION,
    content_directory: Path | None = STANDARD_CONTENT_DIRECTORY_OPTION,
) -> None:
    """Publish the reviewed standard preset and stale-by-default fixed account bindings."""

    engine = build_engine()
    try:
        result = bootstrap_standard_control_plane(
            engine,
            config_directory=config_directory,
            content_directory=content_directory,
            source_commit=source_commit,
            actor_id=actor_id,
            evaluation_cases_total=evaluation_cases_total,
            settings=Settings.from_environment(),
        )
    except ControlPlaneError as exc:
        typer.echo(json.dumps({"status": "FAILED", "error_code": exc.code}, sort_keys=True))
        raise typer.Exit(1) from None
    finally:
        engine.dispose()
    typer.echo(
        json.dumps(
            {"status": "SUCCEEDED", **result.model_dump(mode="json")},
            ensure_ascii=True,
            sort_keys=True,
        )
    )


@control_plane_app.command("bootstrap-knowledge-analysis")
def bootstrap_knowledge_analysis(
    source_commit: str = typer.Option(..., "--source-commit"),
    actor_id: str = typer.Option(..., "--actor-id"),
    evaluation_cases_total: int = typer.Option(..., "--evaluation-cases-total", min=1, max=10000),
    config_directory: Path = KNOWLEDGE_ANALYSIS_CONFIG_DIRECTORY_OPTION,
) -> None:
    """Publish the reviewed support-only knowledge-analysis preset without running Codex."""

    engine = build_engine()
    try:
        result = bootstrap_knowledge_analysis_control_plane(
            engine,
            config_directory=config_directory,
            source_commit=source_commit,
            actor_id=actor_id,
            evaluation_cases_total=evaluation_cases_total,
            settings=Settings.from_environment(),
        )
    except ControlPlaneError as exc:
        typer.echo(json.dumps({"status": "FAILED", "error_code": exc.code}, sort_keys=True))
        raise typer.Exit(1) from None
    finally:
        engine.dispose()
    typer.echo(
        json.dumps(
            {"status": "SUCCEEDED", **result.model_dump(mode="json")},
            ensure_ascii=True,
            sort_keys=True,
        )
    )


@control_plane_app.command("bootstrap-legacy-item-extraction")
def bootstrap_legacy_item_extraction(
    source_commit: str = typer.Option(..., "--source-commit"),
    actor_id: str = typer.Option(..., "--actor-id"),
    evaluation_cases_total: int = typer.Option(..., "--evaluation-cases-total", min=1, max=10000),
    config_directory: Path = LEGACY_ITEM_EXTRACTION_CONFIG_DIRECTORY_OPTION,
) -> None:
    """Publish the reviewed source-only extraction preset without invoking Codex."""

    engine = build_engine()
    try:
        result = bootstrap_legacy_item_extraction_control_plane(
            engine,
            config_directory=config_directory,
            source_commit=source_commit,
            actor_id=actor_id,
            evaluation_cases_total=evaluation_cases_total,
            settings=Settings.from_environment(),
        )
    except ControlPlaneError as exc:
        typer.echo(json.dumps({"status": "FAILED", "error_code": exc.code}, sort_keys=True))
        raise typer.Exit(1) from None
    finally:
        engine.dispose()
    typer.echo(
        json.dumps(
            {"status": "SUCCEEDED", **result.model_dump(mode="json")},
            ensure_ascii=True,
            sort_keys=True,
        )
    )


@control_plane_app.command("bootstrap-legacy-item-editorial-compatibility")
def bootstrap_legacy_item_editorial_compatibility(
    source_commit: str = typer.Option(..., "--source-commit"),
    actor_id: str = typer.Option(..., "--actor-id"),
    evaluation_cases_total: int = typer.Option(..., "--evaluation-cases-total", min=1, max=10000),
    config_directory: Path = LEGACY_ITEM_EDITORIAL_COMPATIBILITY_CONFIG_DIRECTORY_OPTION,
) -> None:
    """Publish the source-only team-authority compatibility preset without invoking Codex."""

    engine = build_engine()
    try:
        result = bootstrap_legacy_item_editorial_compatibility_control_plane(
            engine,
            config_directory=config_directory,
            source_commit=source_commit,
            actor_id=actor_id,
            evaluation_cases_total=evaluation_cases_total,
            settings=Settings.from_environment(),
        )
    except ControlPlaneError as exc:
        typer.echo(json.dumps({"status": "FAILED", "error_code": exc.code}, sort_keys=True))
        raise typer.Exit(1) from None
    finally:
        engine.dispose()
    typer.echo(
        json.dumps(
            {"status": "SUCCEEDED", **result.model_dump(mode="json")},
            ensure_ascii=True,
            sort_keys=True,
        )
    )


@control_plane_app.command("bootstrap-customer-support")
def bootstrap_customer_support(
    source_commit: str = typer.Option(..., "--source-commit"),
    actor_id: str = typer.Option(..., "--actor-id"),
    config_directory: Path = CUSTOMER_SUPPORT_CONFIG_DIRECTORY_OPTION,
) -> None:
    """Publish the evaluated read-only customer-support preset without invoking Codex."""

    engine = build_engine()
    try:
        result = bootstrap_customer_support_control_plane(
            engine,
            config_directory=config_directory,
            source_commit=source_commit,
            actor_id=actor_id,
            settings=Settings.from_environment(),
        )
    except ControlPlaneError as exc:
        typer.echo(json.dumps({"status": "FAILED", "error_code": exc.code}, sort_keys=True))
        raise typer.Exit(1) from None
    finally:
        engine.dispose()
    typer.echo(
        json.dumps(
            {"status": "SUCCEEDED", **result.model_dump(mode="json")},
            ensure_ascii=True,
            sort_keys=True,
        )
    )


@control_plane_app.command("bootstrap-kakao-concepts")
def bootstrap_kakao_concept_command(
    source_commit: str = typer.Option(..., "--source-commit"),
    actor_id: str = typer.Option(..., "--actor-id"),
    created_at: str = typer.Option(..., "--created-at"),
    base_preset_revision_id: str = typer.Option(..., "--base-preset-revision-id"),
    base_preset_sha256: str = typer.Option(..., "--base-preset-sha256"),
    instruction_path: Path = KAKAO_SUPPORT_INSTRUCTION_OPTION,
) -> None:
    """Publish the source-only shared-slot concept preset; never run a model or change auth."""
    _bootstrap_kakao_support_command(
        purpose="concepts",
        source_commit=source_commit,
        actor_id=actor_id,
        created_at=created_at,
        base_preset_revision_id=base_preset_revision_id,
        base_preset_sha256=base_preset_sha256,
        instruction_path=instruction_path,
    )


@control_plane_app.command("bootstrap-kakao-reports")
def bootstrap_kakao_report_command(
    source_commit: str = typer.Option(..., "--source-commit"),
    actor_id: str = typer.Option(..., "--actor-id"),
    created_at: str = typer.Option(..., "--created-at"),
    base_preset_revision_id: str = typer.Option(..., "--base-preset-revision-id"),
    base_preset_sha256: str = typer.Option(..., "--base-preset-sha256"),
    instruction_path: Path = KAKAO_SUPPORT_INSTRUCTION_OPTION,
) -> None:
    """Publish the private report preset without claiming slots or enabling collection."""
    _bootstrap_kakao_support_command(
        purpose="reports",
        source_commit=source_commit,
        actor_id=actor_id,
        created_at=created_at,
        base_preset_revision_id=base_preset_revision_id,
        base_preset_sha256=base_preset_sha256,
        instruction_path=instruction_path,
    )


def _bootstrap_kakao_support_command(
    *,
    purpose: Literal["concepts", "reports"],
    source_commit: str,
    actor_id: str,
    created_at: str,
    base_preset_revision_id: str,
    base_preset_sha256: str,
    instruction_path: Path,
) -> None:
    publish = bootstrap_kakao_concepts if purpose == "concepts" else bootstrap_kakao_reports
    engine = build_engine()
    try:
        try:
            timestamp = datetime.fromisoformat(created_at)
        except ValueError as error:
            raise ControlPlaneError(
                "CONTROL_BOOTSTRAP_INVALID", "UTC publication time required"
            ) from error
        result = publish(
            engine,
            instruction_path=instruction_path,
            source_commit=source_commit,
            actor_id=actor_id,
            created_at=timestamp,
            base_preset_revision_id=base_preset_revision_id,
            base_preset_sha256=base_preset_sha256,
            settings=Settings.from_environment(),
        )
    except ControlPlaneError as error:
        typer.echo(json.dumps({"status": "FAILED", "error_code": error.code}, sort_keys=True))
        raise typer.Exit(1) from None
    finally:
        engine.dispose()
    typer.echo(
        json.dumps({"status": "SUCCEEDED", **result.model_dump(mode="json")}, sort_keys=True)
    )


@control_plane_app.command("bootstrap-pdf-document-review")
def bootstrap_pdf_document_review(
    source_commit: str = typer.Option(..., "--source-commit"),
    actor_id: str = typer.Option(..., "--actor-id"),
    config_directory: Path = PDF_DOCUMENT_REVIEW_CONFIG_DIRECTORY_OPTION,
) -> None:
    """Publish the evaluated immutable PDF review preset without invoking Codex."""

    engine = build_engine()
    try:
        result = bootstrap_pdf_document_review_control_plane(
            engine,
            config_directory=config_directory,
            source_commit=source_commit,
            actor_id=actor_id,
            settings=Settings.from_environment(),
        )
    except ControlPlaneError as exc:
        typer.echo(json.dumps({"status": "FAILED", "error_code": exc.code}, sort_keys=True))
        raise typer.Exit(1) from None
    finally:
        engine.dispose()
    typer.echo(
        json.dumps(
            {"status": "SUCCEEDED", **result.model_dump(mode="json")},
            ensure_ascii=True,
            sort_keys=True,
        )
    )


@control_plane_app.command("bootstrap-knowledge-item")
def bootstrap_knowledge_item(
    source_commit: str = typer.Option(..., "--source-commit"),
    actor_id: str = typer.Option(..., "--actor-id"),
    evaluation_cases_total: int = typer.Option(..., "--evaluation-cases-total", min=1, max=10000),
    config_directory: Path = KNOWLEDGE_ITEM_CONFIG_DIRECTORY_OPTION,
) -> None:
    """Publish the reviewed Graph-backed item preset without invoking Codex."""

    engine = build_engine()
    try:
        result = bootstrap_knowledge_item_control_plane(
            engine,
            config_directory=config_directory,
            source_commit=source_commit,
            actor_id=actor_id,
            evaluation_cases_total=evaluation_cases_total,
            settings=Settings.from_environment(),
        )
    except ControlPlaneError as exc:
        typer.echo(json.dumps({"status": "FAILED", "error_code": exc.code}, sort_keys=True))
        raise typer.Exit(1) from None
    finally:
        engine.dispose()
    typer.echo(
        json.dumps(
            {"status": "SUCCEEDED", **result.model_dump(mode="json")},
            ensure_ascii=True,
            sort_keys=True,
        )
    )


@control_plane_app.command("activate-v07-authoring")
def activate_v07_authoring(
    source_root: Path = V07_SOURCE_ROOT_OPTION,
    source_commit: str = typer.Option(..., "--source-commit"),
    actor_id: str = typer.Option(..., "--actor-id"),
    environment: str = typer.Option(..., "--environment"),
) -> None:
    """Switch the exact reviewed v07 Pack and Graph authoring prompts, without model calls."""

    engine = build_engine()
    try:
        result = KnowledgeItemV07Activation(engine).activate(
            source_root=source_root,
            source_commit=source_commit,
            actor_id=actor_id,
            environment=environment,
        )
    except (ControlPlaneError, ContentPackError) as exc:
        typer.echo(json.dumps({"status": "FAILED", "error_code": exc.code}, sort_keys=True))
        raise typer.Exit(1) from None
    finally:
        engine.dispose()
    typer.echo(json.dumps({"status": "SUCCEEDED", **asdict(result)}, sort_keys=True))
