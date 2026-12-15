"""Knowledge base endpoints: upload, browse, chunk preview and retrieval."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile, status

from app.api.deps import AdminUser, CurrentUser, DbSession, OperatorUser
from app.schemas.common import Page
from app.schemas.knowledge import (
    KnowledgeChunkResponse,
    KnowledgeDocumentResponse,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
    KnowledgeStats,
    KnowledgeUploadSummary,
)
from app.services.knowledge_service import KnowledgeService

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.get("/stats", response_model=KnowledgeStats, summary="Knowledge base totals")
def get_stats(user: CurrentUser, db: DbSession) -> KnowledgeStats:
    return KnowledgeService(db).stats(user)


@router.get(
    "/documents",
    response_model=Page[KnowledgeDocumentResponse],
    summary="List knowledge documents",
)
def list_documents(
    user: CurrentUser,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=200)] = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    tag: Annotated[str | None, Query(max_length=40)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Page[KnowledgeDocumentResponse]:
    return KnowledgeService(db).list_documents(
        user, query=q, status=status_filter, tag=tag, page=page, page_size=page_size
    )


@router.post(
    "/documents",
    response_model=KnowledgeUploadSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a runbook or document (TXT, MD, PDF, DOCX)",
)
def upload_document(
    request: Request,
    user: OperatorUser,
    db: DbSession,
    file: Annotated[UploadFile, File(description="TXT, MD, PDF or DOCX document")],
    title: Annotated[str | None, Form(max_length=255)] = None,
    description: Annotated[str, Form(max_length=2000)] = "",
    tags: Annotated[str | None, Form(max_length=400)] = None,
) -> KnowledgeUploadSummary:
    raw = file.file.read()
    tag_list = [tag.strip() for tag in (tags or "").split(",") if tag.strip()][:20]
    return KnowledgeService(db).ingest(
        user,
        filename=file.filename or "document.txt",
        raw=raw,
        title=title,
        description=description,
        tags=tag_list,
        request=request,
    )


@router.get(
    "/documents/{document_id}",
    response_model=KnowledgeDocumentResponse,
    summary="Get one knowledge document",
)
def get_document(
    user: CurrentUser, db: DbSession, document_id: uuid.UUID
) -> KnowledgeDocumentResponse:
    return KnowledgeService(db).get_document(user, document_id)


@router.get(
    "/documents/{document_id}/chunks",
    response_model=Page[KnowledgeChunkResponse],
    summary="Preview the chunks generated for a document",
)
def list_chunks(
    user: CurrentUser,
    db: DbSession,
    document_id: uuid.UUID,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[KnowledgeChunkResponse]:
    return KnowledgeService(db).list_chunks(user, document_id, page=page, page_size=page_size)


@router.delete(
    "/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a knowledge document (admin)",
)
def delete_document(
    request: Request, user: AdminUser, db: DbSession, document_id: uuid.UUID
) -> Response:
    KnowledgeService(db).delete_document(user, document_id, request=request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/search",
    response_model=KnowledgeSearchResponse,
    summary="Hybrid retrieval over the knowledge base",
)
def search_knowledge(
    user: CurrentUser, db: DbSession, payload: KnowledgeSearchRequest
) -> KnowledgeSearchResponse:
    return KnowledgeService(db).search(
        user,
        query=payload.query,
        top_k=payload.top_k,
        document_ids=payload.document_ids,
    )
