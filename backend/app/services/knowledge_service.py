"""Knowledge base ingestion, chunking and retrieval.

Pipeline: validate → extract text → split into sections → chunk with overlap →
redact → embed → store. Retrieval is hybrid: cosine similarity over the local
embedding plus a keyword overlap score. The pool is bounded, and when pgvector
is available the same interface can push scoring into PostgreSQL.

Honesty note: the shipped embedder is a deterministic hashing model (see
``app.llm.embeddings``). It is a genuine vector-space model, not a hosted
neural embedding, and it is labelled as such in document metadata.
"""

from __future__ import annotations

import hashlib
import io
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.core.redaction import merge_counts, redact
from app.db.models.enums import DocumentStatus
from app.db.models.identity import User
from app.db.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.llm.embeddings import MODEL_NAME as EMBEDDING_MODEL
from app.llm.embeddings import cosine, embed
from app.repositories.knowledge import KnowledgeRepository
from app.schemas.common import Page
from app.schemas.knowledge import (
    KnowledgeChunkResponse,
    KnowledgeDocumentResponse,
    KnowledgeHit,
    KnowledgeSearchResponse,
    KnowledgeStats,
    KnowledgeUploadSummary,
)
from app.services.audit_service import record_audit

MAX_DOC_CHARS = 400_000
CHUNK_SIZE = 1_200
CHUNK_OVERLAP = 150
_KEYWORD_RE = re.compile(r"[a-z0-9][a-z0-9_\-./:]{2,40}")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)


@dataclass(slots=True)
class Section:
    text: str
    section_title: str | None = None
    page_number: int | None = None


def _keywords(text: str) -> set[str]:
    return set(_KEYWORD_RE.findall(text.lower()))


def extract_sections(filename: str, raw: bytes) -> list[Section]:
    """Turn an uploaded file into labelled text sections."""
    extension = Path(filename).suffix.lower()
    if extension == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:  # pragma: no cover - dependency is pinned
            raise UnprocessableError("PDF support is not installed.") from exc
        try:
            reader = PdfReader(io.BytesIO(raw))
        except Exception as exc:
            raise UnprocessableError("The PDF could not be read.") from exc
        sections: list[Section] = []
        for index, page in enumerate(reader.pages):
            text = (page.extract_text() or "").strip()
            if text:
                sections.append(Section(text=text, page_number=index + 1))
        return sections

    if extension == ".docx":
        try:
            from docx import Document as DocxDocument
        except ImportError as exc:  # pragma: no cover - dependency is pinned
            raise UnprocessableError("DOCX support is not installed.") from exc
        try:
            document = DocxDocument(io.BytesIO(raw))
        except Exception as exc:
            raise UnprocessableError("The DOCX file could not be read.") from exc
        parts = [paragraph.text.strip() for paragraph in document.paragraphs]
        text = "\n\n".join(part for part in parts if part)
        return [Section(text=text)] if text.strip() else []

    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        text = raw.decode("utf-16", errors="replace")
    else:
        text = raw.decode("utf-8", errors="replace")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return _split_headings(text)


def _split_headings(text: str) -> list[Section]:
    matches = list(_HEADING_RE.finditer(text))
    if not matches:
        return [Section(text=text)] if text.strip() else []
    sections: list[Section] = []
    preamble = text[: matches[0].start()].strip()
    if preamble:
        sections.append(Section(text=preamble, section_title="Introduction"))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end() : end].strip()
        if body:
            sections.append(Section(text=body, section_title=match.group(2).strip()[:255]))
    return sections


def chunk_sections(sections: list[Section]) -> list[Section]:
    chunks: list[Section] = []
    for section in sections:
        for text in _chunk_text(section.text):
            chunks.append(
                Section(
                    text=text,
                    section_title=section.section_title,
                    page_number=section.page_number,
                )
            )
    return chunks


def _chunk_text(text: str, *, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    if not paragraphs:
        return []
    chunks: list[str] = []
    size = max(size, 200)
    overlap = min(overlap, size // 3)
    step = max(size - overlap, 1)
    buffer = ""
    for paragraph in paragraphs:
        if len(paragraph) > size:
            if buffer:
                chunks.append(buffer)
                buffer = ""
            for start in range(0, len(paragraph), step):
                window = paragraph[start : start + size].strip()
                if window:
                    chunks.append(window)
                if start + size >= len(paragraph):
                    break
            continue
        candidate = f"{buffer}\n\n{paragraph}" if buffer else paragraph
        if len(candidate) <= size:
            buffer = candidate
        else:
            chunks.append(buffer)
            buffer = paragraph
    if buffer:
        chunks.append(buffer)
    return chunks


class KnowledgeService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.documents = KnowledgeRepository(db)

    # ------------------------------------------------------------------ reads
    def list_documents(
        self,
        actor: User,
        *,
        query: str | None = None,
        status: str | None = None,
        tag: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Page[KnowledgeDocumentResponse]:
        result = self.documents.search(
            organization_id=actor.organization_id,
            query=query,
            status=status,
            tag=tag,
            page=page,
            page_size=page_size,
        )
        items = [KnowledgeDocumentResponse.of(document) for document in result.items]
        return Page.build(items, result.total, result.page, result.page_size)

    def get_document(self, actor: User, document_id: uuid.UUID) -> KnowledgeDocumentResponse:
        return KnowledgeDocumentResponse.of(self._get_or_404(actor, document_id))

    def list_chunks(
        self, actor: User, document_id: uuid.UUID, *, page: int = 1, page_size: int = 50
    ) -> Page[KnowledgeChunkResponse]:
        document = self._get_or_404(actor, document_id)
        result = self.documents.chunks_for_document(document.id, page=page, page_size=page_size)
        items = [KnowledgeChunkResponse.of(chunk) for chunk in result.items]
        return Page.build(items, result.total, result.page, result.page_size)

    def stats(self, actor: User) -> KnowledgeStats:
        return KnowledgeStats(**self.documents.stats(actor.organization_id))

    def search(
        self,
        actor: User,
        *,
        query: str,
        top_k: int = 6,
        document_ids: list[uuid.UUID] | None = None,
    ) -> KnowledgeSearchResponse:
        started = time.perf_counter()
        query_text = query.strip()
        if not query_text:
            return KnowledgeSearchResponse(query=query, took_ms=0, hits=[])
        query_vector = embed(query_text)
        query_terms = _keywords(query_text)
        pool = self.documents.retrieval_pool(
            actor.organization_id, document_ids=document_ids
        )

        scored: list[tuple[float, float, float, KnowledgeChunk, KnowledgeDocument]] = []
        for chunk, document in pool:
            if not chunk.embedding:
                continue
            vector_score = cosine(query_vector, chunk.embedding)
            content_terms = _keywords(chunk.content)
            keyword_score = (
                len(query_terms & content_terms) / len(query_terms) if query_terms else 0.0
            )
            score = 0.65 * vector_score + 0.35 * keyword_score
            if score > 0.02:
                scored.append((score, vector_score, keyword_score, chunk, document))

        scored.sort(key=lambda item: item[0], reverse=True)
        hits = [
            KnowledgeHit(
                document_id=document.id,
                document_title=document.title,
                chunk_id=chunk.id,
                chunk_index=chunk.chunk_index,
                section_title=chunk.section_title,
                page_number=chunk.page_number,
                content=chunk.content[:1_500],
                score=round(score, 4),
                vector_score=round(vector_score, 4),
                keyword_score=round(keyword_score, 4),
            )
            for score, vector_score, keyword_score, chunk, document in scored[:top_k]
        ]
        took_ms = int((time.perf_counter() - started) * 1000)
        return KnowledgeSearchResponse(query=query_text, took_ms=took_ms, hits=hits)

    # ----------------------------------------------------------------- writes
    def ingest(
        self,
        actor: User,
        *,
        filename: str,
        raw: bytes,
        title: str | None = None,
        description: str = "",
        tags: list[str] | None = None,
        request: Request | None = None,
    ) -> KnowledgeUploadSummary:
        extension = Path(filename).suffix.lower()
        if extension not in settings.allowed_doc_extensions:
            raise UnprocessableError(
                f"Unsupported file type '{extension or 'unknown'}'. "
                f"Allowed: {', '.join(settings.allowed_doc_extensions)}."
            )
        if not raw:
            raise UnprocessableError("The uploaded file is empty.")
        if len(raw) > settings.max_upload_mb * 1024 * 1024:
            raise UnprocessableError(
                f"File is larger than the {settings.max_upload_mb} MB upload limit."
            )

        checksum = hashlib.sha256(raw).hexdigest()
        existing = self.documents.find_by_checksum(actor.organization_id, checksum)
        if existing is not None:
            raise ConflictError(
                "A document with identical content already exists.",
                details={"document_id": str(existing.id), "title": existing.title},
            )

        sections = extract_sections(filename, raw)
        joined = "\n\n".join(section.text for section in sections)
        if not joined.strip():
            raise UnprocessableError("No extractable text was found in this file.")
        if len(joined) > MAX_DOC_CHARS:
            raise UnprocessableError(
                f"Extracted text exceeds {MAX_DOC_CHARS:,} characters. "
                "Split the document and upload the parts separately."
            )

        pieces = chunk_sections(sections)
        if not pieces:
            raise UnprocessableError("The document produced no usable text chunks.")

        document = KnowledgeDocument(
            organization_id=actor.organization_id,
            title=(title or Path(filename).stem)[:255],
            filename=filename[:255],
            doc_type=extension.lstrip("."),
            description=description[:2000],
            tags=tags or [],
            size_bytes=len(raw),
            checksum=checksum,
            status=DocumentStatus.PROCESSING,
            uploaded_by_id=actor.id,
        )
        self.documents.add(document)

        redaction_counts: dict[str, int] = {}
        chunks: list[KnowledgeChunk] = []
        for piece in pieces:
            cleaned = redact(piece.text)
            merge_counts(redaction_counts, cleaned.counts)
            if not cleaned.text.strip():
                continue
            chunks.append(
                KnowledgeChunk(
                    document_id=document.id,
                    chunk_index=len(chunks),
                    content=cleaned.text,
                    section_title=piece.section_title,
                    page_number=piece.page_number,
                    char_count=len(cleaned.text),
                    token_estimate=max(1, len(cleaned.text) // 4),
                    embedding=embed(cleaned.text),
                    embedding_model=EMBEDDING_MODEL,
                    quality_score=round(min(1.0, len(cleaned.text) / CHUNK_SIZE), 3),
                )
            )
        if not chunks:
            self.db.rollback()
            raise UnprocessableError("The document produced no usable text chunks.")
        self.db.add_all(chunks)
        document.chunk_count = len(chunks)
        document.status = DocumentStatus.READY
        self.db.flush()

        record_audit(
            self.db,
            action="knowledge.document.ingested",
            entity_type="knowledge_document",
            entity_id=document.id,
            description=f"Knowledge document '{document.title}' ingested ({len(chunks)} chunks)",
            actor=actor,
            request=request,
            data={
                "doc_type": document.doc_type,
                "chunks": len(chunks),
                "redactions": sum(redaction_counts.values()),
                "embedding_model": EMBEDDING_MODEL,
            },
        )
        return KnowledgeUploadSummary(
            document=KnowledgeDocumentResponse.of(document),
            chunks_created=len(chunks),
            redactions=sum(redaction_counts.values()),
        )

    def delete_document(
        self, actor: User, document_id: uuid.UUID, request: Request | None = None
    ) -> None:
        document = self._get_or_404(actor, document_id)
        title = document.title
        self.documents.delete(document)
        record_audit(
            self.db,
            action="knowledge.document.deleted",
            entity_type="knowledge_document",
            entity_id=document_id,
            description=f"Knowledge document '{title}' deleted",
            actor=actor,
            request=request,
        )

    # ---------------------------------------------------------------- helpers
    def _get_or_404(self, actor: User, document_id: uuid.UUID) -> KnowledgeDocument:
        document = self.documents.get_for_org(actor.organization_id, document_id)
        if document is None:
            raise NotFoundError("Knowledge document not found.")
        return document


__all__ = ["KnowledgeService", "chunk_sections", "extract_sections"]
