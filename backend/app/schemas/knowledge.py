"""Knowledge base and retrieval schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.db.models.knowledge import KnowledgeChunk, KnowledgeDocument


class KnowledgeDocumentResponse(BaseModel):
    id: uuid.UUID
    title: str
    filename: str
    doc_type: str
    description: str
    tags: list[str]
    size_bytes: int
    checksum: str
    status: str
    chunk_count: int
    error_message: str | None
    is_sample: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, document: KnowledgeDocument) -> KnowledgeDocumentResponse:
        return cls(
            id=document.id,
            title=document.title,
            filename=document.filename,
            doc_type=document.doc_type,
            description=document.description,
            tags=list(document.tags or []),
            size_bytes=document.size_bytes,
            checksum=document.checksum,
            status=document.status,
            chunk_count=document.chunk_count,
            error_message=document.error_message,
            is_sample=document.is_sample,
            created_at=document.created_at,
            updated_at=document.updated_at,
        )


class KnowledgeChunkResponse(BaseModel):
    id: uuid.UUID
    chunk_index: int
    content: str
    section_title: str | None
    page_number: int | None
    char_count: int
    token_estimate: int
    quality_score: float | None

    @classmethod
    def of(cls, chunk: KnowledgeChunk) -> KnowledgeChunkResponse:
        return cls(
            id=chunk.id,
            chunk_index=chunk.chunk_index,
            content=chunk.content,
            section_title=chunk.section_title,
            page_number=chunk.page_number,
            char_count=chunk.char_count,
            token_estimate=chunk.token_estimate,
            quality_score=chunk.quality_score,
        )


class KnowledgeUploadSummary(BaseModel):
    document: KnowledgeDocumentResponse
    chunks_created: int
    redactions: int
    extraction_note: str | None = None


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    top_k: int = Field(default=6, ge=1, le=20)
    document_ids: list[uuid.UUID] | None = None


class KnowledgeHit(BaseModel):
    document_id: uuid.UUID
    document_title: str
    chunk_id: uuid.UUID
    chunk_index: int
    section_title: str | None
    page_number: int | None
    content: str
    score: float
    vector_score: float
    keyword_score: float


class KnowledgeSearchResponse(BaseModel):
    query: str
    took_ms: int
    hits: list[KnowledgeHit]


class KnowledgeStats(BaseModel):
    documents: int
    chunks: int
    total_chars: int
    by_status: dict[str, int]
    by_type: dict[str, int]
    top_tags: list[dict[str, int | str]]
