"""Authenticated local-first content draft lifecycle; no publishing side effects."""
from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from starlette.background import BackgroundTask

from mrhub.api.dependencies import require_user
from mrhub.api.routes.models import build_model_router
from mrhub.config import get_settings
from mrhub.content.openmontage import build_openmontage_handoff_bundle
from mrhub.content.repository import ContentDraftRepository, MediaAttachmentError
from mrhub.media.repository import MAX_OUTPUT_BYTES, MediaAssetRepository
from mrhub.prompts.registry import DEFAULT_PROMPT_REGISTRY
from mrhub.providers.base import ProviderError, ProviderRequest
from mrhub.providers.router import ModelRequest
from mrhub.security.audit import AuditLogger
from mrhub.security.auth import AuthenticatedUser

router = APIRouter(prefix="/content/drafts", tags=["content"], dependencies=[Depends(require_user)])
Platform = Literal["instagram", "telegram", "generic"]
ContentType = Literal["caption", "script", "reel_script", "reel", "post_text", "video_brief"]
ContentFormat = Literal["standard", "article", "news"]
DraftStatus = Literal["draft", "approved", "archived"]


class ContentDraftCreate(BaseModel):
    platform: Platform
    content_type: ContentType
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20_000)
    hashtags: list[str] = Field(default_factory=list, max_length=30)
    media_asset_id: UUID | None = None

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Draft title must not be blank")
        return value.strip()

    @field_validator("body")
    @classmethod
    def body_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Draft body must not be blank")
        return value.strip()

    @field_validator("hashtags")
    @classmethod
    def normalize_hashtags(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value or len(value) > 60 for value in normalized):
            raise ValueError("Each hashtag must contain 1 to 60 characters")
        return normalized


class ContentDraftUpdate(BaseModel):
    platform: Platform | None = None
    content_type: ContentType | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    body: str | None = Field(default=None, min_length=1, max_length=20_000)
    hashtags: list[str] | None = Field(default=None, max_length=30)
    media_asset_id: UUID | None = None

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Draft title must not be blank")
        return value.strip() if value is not None else None

    @field_validator("body")
    @classmethod
    def body_must_not_be_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Draft body must not be blank")
        return value.strip() if value is not None else None

    @field_validator("hashtags")
    @classmethod
    def normalize_hashtags(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        normalized = [value.strip() for value in values]
        if any(not value or len(value) > 60 for value in normalized):
            raise ValueError("Each hashtag must contain 1 to 60 characters")
        return normalized


class ContentDraftGenerateRequest(BaseModel):
    """Bounded request for a local-model draft; it never approves or publishes."""

    model_config = ConfigDict(extra="forbid")

    platform: Platform
    content_type: ContentType
    content_format: ContentFormat = "standard"
    brief: str = Field(min_length=10, max_length=4_000)
    language: str = Field(default="Persian", min_length=2, max_length=40)
    audience: str = Field(default="", max_length=300)
    tone: str = Field(default="clear, useful and natural", max_length=160)
    call_to_action: str = Field(default="", max_length=300)
    constraints: list[str] = Field(default_factory=list, max_length=10)
    source_notes: list[str] = Field(default_factory=list, max_length=10)
    max_output_tokens: int = Field(default=2_048, ge=256, le=4_096, strict=True)
    timeout_seconds: float = Field(default=90.0, ge=5.0, le=180.0)

    @field_validator("brief")
    @classmethod
    def normalize_brief(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 10 or "\x00" in normalized:
            raise ValueError("Content brief must contain 10 to 4000 valid characters")
        return normalized

    @field_validator("language", "tone")
    @classmethod
    def normalize_required_text_fields(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or "\x00" in normalized:
            raise ValueError(
                "Content generation fields must not be blank or contain NUL characters"
            )
        return normalized

    @field_validator("audience", "call_to_action")
    @classmethod
    def normalize_optional_text_fields(cls, value: str) -> str:
        normalized = value.strip()
        if "\x00" in normalized:
            raise ValueError("Content generation fields must not contain NUL characters")
        return normalized

    @field_validator("constraints", "source_notes")
    @classmethod
    def validate_bounded_items(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(
            not value or len(value) > 1_000 or "\x00" in value
            for value in normalized
        ):
            raise ValueError(
                "Content generation list items must contain 1 to 1000 valid characters"
            )
        return normalized

    @model_validator(mode="after")
    def validate_platform_content_type(self) -> ContentDraftGenerateRequest:
        if self.content_type == "reel":
            raise ValueError(
                "Reel media drafts require an uploaded asset; generate a reel_script instead"
            )
        if self.content_format != "standard" and self.content_type != "post_text":
            raise ValueError("Structured article/news formats require post_text content type")
        return self


class GeneratedContentDraft(BaseModel):
    """Strict model output; extra keys and unstructured prose are rejected."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20_000)
    hashtags: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("title", "body")
    @classmethod
    def normalize_generated_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or "\x00" in normalized:
            raise ValueError("Generated content text is empty or invalid")
        return normalized

    @field_validator("hashtags")
    @classmethod
    def normalize_generated_hashtags(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value or len(value) > 60 or "\x00" in value for value in normalized):
            raise ValueError("Generated hashtags must contain 1 to 60 valid characters")
        return normalized


class GeneratedArticleSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    heading: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=6_000)

    @field_validator("heading", "body")
    @classmethod
    def normalize_section_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or "\x00" in normalized:
            raise ValueError("Generated article section text is empty or invalid")
        return normalized


class GeneratedArticleDraft(BaseModel):
    """Strict structured output for article and news drafts."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=2_000)
    sections: list[GeneratedArticleSection] = Field(min_length=2, max_length=10)
    seo_title: str = Field(min_length=1, max_length=200)
    seo_description: str = Field(min_length=1, max_length=300)
    fact_check_items: list[str] = Field(default_factory=list, max_length=20)
    hashtags: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("title", "summary", "seo_title", "seo_description")
    @classmethod
    def normalize_article_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or "\x00" in normalized:
            raise ValueError("Generated article text is empty or invalid")
        return normalized

    @field_validator("fact_check_items")
    @classmethod
    def normalize_fact_check_items(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value or len(value) > 500 or "\x00" in value for value in normalized):
            raise ValueError("Fact-check items must contain 1 to 500 valid characters")
        return normalized

    @field_validator("hashtags")
    @classmethod
    def normalize_article_hashtags(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value or len(value) > 60 or "\x00" in value for value in normalized):
            raise ValueError("Generated hashtags must contain 1 to 60 valid characters")
        return normalized

    @model_validator(mode="after")
    def enforce_body_limit(self) -> GeneratedArticleDraft:
        assembled = "\n\n".join(
            [self.summary]
            + [f"## {section.heading}\n\n{section.body}" for section in self.sections]
        )
        if len(assembled) > 20_000:
            raise ValueError("Generated article body exceeds the storage limit")
        return self


def _article_body(generated: GeneratedArticleDraft) -> str:
    return "\n\n".join(
        [generated.summary]
        + [f"## {section.heading}\n\n{section.body}" for section in generated.sections]
    )


def _repository() -> ContentDraftRepository:
    return ContentDraftRepository(get_settings().database_path)


def _audit(
    repository: ContentDraftRepository,
    user: AuthenticatedUser,
    event: str,
    draft_id: str,
    reason: str,
) -> None:
    AuditLogger(repository.tasks).record(
        event_type=event,
        outcome="success",
        subject_type="content_draft",
        subject_id=draft_id,
        actor_type="user",
        actor_id=user.user_id,
        metadata={"reason_code": reason},
    )


def _duplicate_conflict() -> HTTPException:
    return HTTPException(
        status_code=409,
        detail="An identical draft already exists for this owner and platform/content type",
    )


@router.post("", status_code=201)
def create_draft(
    payload: ContentDraftCreate,
    user: Annotated[AuthenticatedUser, Depends(require_user)],
) -> dict[str, object]:
    repository = _repository()
    try:
        record = repository.create(user.user_id, user.user_id, **payload.model_dump())
    except MediaAttachmentError as exc:
        raise HTTPException(status_code=422, detail="Invalid media attachment") from exc
    except sqlite3.IntegrityError as exc:
        duplicate = repository.find_duplicate(
            user.user_id,
            repository._hash(
                payload.platform,
                payload.content_type,
                payload.body,
                payload.hashtags,
                str(payload.media_asset_id) if payload.media_asset_id is not None else None,
            ),
        )
        if duplicate is not None:
            raise _duplicate_conflict() from exc
        raise HTTPException(status_code=422, detail="Content draft violates a storage constraint") from exc
    _audit(repository, user, "content.draft_created", str(record["draft_id"]), "draft_created")
    return record




@router.post("/generate", status_code=201)
def generate_content_draft(
    payload: ContentDraftGenerateRequest,
    user: Annotated[AuthenticatedUser, Depends(require_user)],
) -> dict[str, object]:
    """Generate one unapproved draft using an explicitly configured local model only."""
    settings = get_settings()
    if not settings.local_inference_enabled or not settings.local_inference_model:
        raise HTTPException(status_code=503, detail="local_content_generation_unavailable")

    brief_data = payload.model_dump(mode="json")
    brief_data.pop("max_output_tokens", None)
    brief_data.pop("timeout_seconds", None)
    prompt_name = (
        "content.draft" if payload.content_format == "standard"
        else "content.article_draft"
    )
    prompt = DEFAULT_PROMPT_REGISTRY.render(
        prompt_name,
        version=1,
        variables={
            "brief_json": json.dumps(
                brief_data,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
        },
    )
    try:
        model_router = build_model_router(
            provider_mode="local",
            include_stub=False,
            max_timeout_seconds=payload.timeout_seconds,
        )
        response = model_router.generate(
            ModelRequest(prefer_local=True),
            ProviderRequest(
                input_text=prompt.text,
                max_output_tokens=payload.max_output_tokens,
                timeout_seconds=payload.timeout_seconds,
            ),
        )
    except ProviderError as exc:
        raise HTTPException(status_code=503, detail=exc.code) from exc
    except LookupError as exc:
        raise HTTPException(
            status_code=503, detail="local_content_generation_unavailable"
        ) from exc

    try:
        if payload.content_format == "standard":
            generated = GeneratedContentDraft.model_validate_json(response.output_text)
            draft_title = generated.title
            draft_body = generated.body
            draft_hashtags = generated.hashtags
            content_metadata: dict[str, object] = {
                "content_format": "standard",
                "source_notes": payload.source_notes,
                "source_notes_status": "owner_supplied_unverified",
                "fact_check_required": True,
                "sources_verified": False,
            }
        else:
            generated_article = GeneratedArticleDraft.model_validate_json(response.output_text)
            draft_title = generated_article.title
            draft_body = _article_body(generated_article)
            draft_hashtags = generated_article.hashtags
            content_metadata = {
                "content_format": payload.content_format,
                "structure_status": "current",
                "summary": generated_article.summary,
                "sections": [
                    section.model_dump(mode="json")
                    for section in generated_article.sections
                ],
                "seo": {
                    "title": generated_article.seo_title,
                    "description": generated_article.seo_description,
                },
                "fact_check_items": generated_article.fact_check_items,
                "source_notes": payload.source_notes,
                "source_notes_status": "owner_supplied_unverified",
                "fact_check_required": True,
                "sources_verified": False,
            }
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=502, detail="content_generation_invalid_model_output"
        ) from exc

    repository = _repository()
    try:
        record = repository.create(
            user.user_id,
            user.user_id,
            platform=payload.platform,
            content_type=payload.content_type,
            title=draft_title,
            body=draft_body,
            hashtags=draft_hashtags,
            content_metadata=content_metadata,
        )
    except sqlite3.IntegrityError as exc:
        duplicate = repository.find_duplicate(
            user.user_id,
            repository._hash(
                payload.platform,
                payload.content_type,
                draft_body,
                draft_hashtags,
                content_metadata=content_metadata,
            ),
        )
        if duplicate is not None:
            raise _duplicate_conflict() from exc
        raise HTTPException(
            status_code=422, detail="Generated content violates a storage constraint"
        ) from exc

    _audit(
        repository,
        user,
        "content.draft_generated",
        str(record["draft_id"]),
        "local_model_generated_unapproved_draft",
    )
    return {
        "draft": record,
        "generation": {
            "provider": response.provider,
            "model": response.model,
            "local": True,
            "prompt_template": prompt.metadata(),
            "approved": False,
            "published": False,
            "fact_check_required": True,
            "sources_verified": False,
            "source_notes_count": len(payload.source_notes),
        },
    }


@router.get("")
def list_drafts(
    user: Annotated[AuthenticatedUser, Depends(require_user)],
    limit: int = Query(default=50, ge=1, le=100),
    status: DraftStatus | None = None,
) -> dict[str, object]:
    records = _repository().list_drafts(user.user_id, limit, status)
    return {"drafts": records, "count": len(records)}


@router.get("/{draft_id}/versions")
def list_draft_versions(
    draft_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(require_user)],
) -> dict[str, object]:
    versions = _repository().versions(user.user_id, draft_id)
    if versions is None:
        raise HTTPException(status_code=404, detail="Content draft not found")
    return {"versions": versions, "count": len(versions)}


@router.get("/{draft_id}")
def get_draft(
    draft_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(require_user)],
) -> dict[str, object]:
    record = _repository().get(user.user_id, draft_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Content draft not found")
    return record


@router.get("/{draft_id}/openmontage-export")
def export_openmontage_handoff(
    draft_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(require_user)],
) -> FileResponse:
    """Export a video draft as a portable, owner-scoped OpenMontage agent handoff."""
    repository = _repository()
    draft = repository.get(user.user_id, draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="Content draft not found")
    if draft.get("content_type") not in {"video_brief", "reel_script", "reel"}:
        raise HTTPException(status_code=422, detail="OpenMontage export requires a video draft")

    temporary_directory = Path(tempfile.mkdtemp(prefix="mrhub-openmontage-"))
    try:
        asset_record = None
        verified_asset_path = None
        asset_id = draft.get("media_asset_id")
        if asset_id is not None:
            media_repository = MediaAssetRepository(get_settings().database_path)
            asset_record = media_repository.get(user.user_id, UUID(str(asset_id)))
            if asset_record is None:
                raise HTTPException(status_code=409, detail="media_asset_unavailable")
            verified_asset_path = temporary_directory / "verified-source"
            try:
                media_repository.create_verified_snapshot(asset_record, verified_asset_path)
            except (OSError, ValueError):
                raise HTTPException(status_code=409, detail="media_asset_integrity_failed") from None

        title_slug = "".join(
            character.lower() if character.isalnum() else "-"
            for character in str(draft.get("title", "video"))
        ).strip("-")
        title_slug = "-".join(part for part in title_slug.split("-") if part)[:48] or "video"
        archive_path = temporary_directory / f"{title_slug}-openmontage-handoff.zip"
        try:
            build_openmontage_handoff_bundle(
                draft,
                archive_path,
                asset_record=asset_record,
                verified_asset_path=verified_asset_path,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="openmontage_handoff_invalid") from exc
        if archive_path.stat().st_size > MAX_OUTPUT_BYTES:
            raise HTTPException(status_code=413, detail="openmontage_handoff_too_large")

        _audit(
            repository,
            user,
            "content.draft_openmontage_exported",
            str(draft_id),
            "openmontage_handoff_exported",
        )
        return FileResponse(
            archive_path,
            media_type="application/zip",
            filename=archive_path.name,
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
            background=BackgroundTask(shutil.rmtree, temporary_directory, ignore_errors=True),
        )
    except Exception:
        shutil.rmtree(temporary_directory, ignore_errors=True)
        raise


@router.patch("/{draft_id}")
def update_draft(
    draft_id: UUID,
    payload: ContentDraftUpdate,
    user: Annotated[AuthenticatedUser, Depends(require_user)],
) -> dict[str, object]:
    submitted = payload.model_dump(exclude_unset=True)
    if not submitted or any(
        value is None for key, value in submitted.items() if key != "media_asset_id"
    ):
        raise HTTPException(status_code=422, detail="Provide at least one supported field")
    repository = _repository()
    try:
        record = repository.update(user.user_id, user.user_id, draft_id, submitted)
    except sqlite3.IntegrityError as exc:
        raise _duplicate_conflict() from exc
    except MediaAttachmentError as exc:
        raise HTTPException(status_code=422, detail="Invalid media attachment") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if record is None:
        raise HTTPException(status_code=404, detail="Content draft not found")
    _audit(repository, user, "content.draft_updated", str(draft_id), "draft_updated")
    return record


@router.post("/{draft_id}/approve")
def approve_draft(
    draft_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(require_user)],
) -> dict[str, object]:
    repository = _repository()
    try:
        record = repository.approve(user.user_id, draft_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if record is None:
        raise HTTPException(status_code=404, detail="Content draft not found")
    _audit(repository, user, "content.draft_approved", str(draft_id), "draft_approved")
    return record


@router.post("/{draft_id}/revoke-approval")
def revoke_draft_approval(
    draft_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(require_user)],
) -> dict[str, object]:
    repository = _repository()
    try:
        record = repository.revoke_approval(user.user_id, draft_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if record is None:
        raise HTTPException(status_code=404, detail="Content draft not found")
    _audit(repository, user, "content.draft_approval_revoked", str(draft_id), "approval_revoked")
    return record


@router.post("/{draft_id}/archive")
def archive_draft(
    draft_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(require_user)],
) -> dict[str, object]:
    repository = _repository()
    record = repository.archive(user.user_id, draft_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Content draft not found")
    _audit(repository, user, "content.draft_archived", str(draft_id), "draft_archived")
    return record


@router.post("/{draft_id}/restore")
def restore_draft(
    draft_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(require_user)],
) -> dict[str, object]:
    repository = _repository()
    try:
        record = repository.restore(user.user_id, draft_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if record is None:
        raise HTTPException(status_code=404, detail="Content draft not found")
    _audit(repository, user, "content.draft_restored", str(draft_id), "draft_restored")
    return record


@router.delete("/{draft_id}", status_code=204)
def delete_draft(
    draft_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(require_user)],
) -> Response:
    repository = _repository()
    if not repository.delete(user.user_id, draft_id):
        raise HTTPException(status_code=404, detail="Content draft not found")
    _audit(repository, user, "content.draft_deleted", str(draft_id), "draft_deleted")
    return Response(status_code=204)
