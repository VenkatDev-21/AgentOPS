"""Knowledge document and chunk queries."""

from __future__ import annotations

import uuid

from sqlalchemy import Text, func, select

from app.db.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.repositories.base import BaseRepository


class KnowledgeRepository(BaseRepository[KnowledgeDocument]):
    model = KnowledgeDocument

    def get_for_org(
        self, organization_id: uuid.UUID, document_id: uuid.UUID
    ) -> KnowledgeDocument | None:
        stmt = select(KnowledgeDocument).where(
            KnowledgeDocument.organization_id == organization_id,
            KnowledgeDocument.id == document_id,
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def find_by_checksum(
        self, organization_id: uuid.UUID, checksum: str
    ) -> KnowledgeDocument | None:
        stmt = select(KnowledgeDocument).where(
            KnowledgeDocument.organization_id == organization_id,
            KnowledgeDocument.checksum == checksum,
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def search(
        self,
        *,
        organization_id: uuid.UUID,
        query: str | None = None,
        status: str | None = None,
        tag: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ):
        stmt = select(KnowledgeDocument).where(
            KnowledgeDocument.organization_id == organization_id
        )
        if query:
            like = f"%{query.strip().lower()}%"
            stmt = stmt.where(
                func.lower(KnowledgeDocument.title).like(like)
                | func.lower(KnowledgeDocument.description).like(like)
            )
        if status:
            stmt = stmt.where(KnowledgeDocument.status == status)
        if tag:
            # JSON containment is not portable; a LIKE on the serialised list is
            # exact enough for tag filters and safe against injection.
            stmt = stmt.where(
                KnowledgeDocument.tags.cast(Text).like(f'%"{tag}"%')
            )
        stmt = stmt.order_by(KnowledgeDocument.created_at.desc())
        return self.paginate(stmt, page, page_size)

    def chunks_for_document(
        self, document_id: uuid.UUID, *, page: int = 1, page_size: int = 50
    ):
        stmt = (
            select(KnowledgeChunk)
            .where(KnowledgeChunk.document_id == document_id)
            .order_by(KnowledgeChunk.chunk_index)
        )
        return self.paginate(stmt, page, page_size)

    def retrieval_pool(
        self,
        organization_id: uuid.UUID,
        *,
        document_ids: list[uuid.UUID] | None = None,
        limit: int = 5000,
    ) -> list[tuple[KnowledgeChunk, KnowledgeDocument]]:
        """Load candidate chunks for in-process similarity scoring."""
        stmt = (
            select(KnowledgeChunk, KnowledgeDocument)
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .where(
                KnowledgeDocument.organization_id == organization_id,
                KnowledgeDocument.status == "ready",
            )
            .order_by(KnowledgeChunk.document_id, KnowledgeChunk.chunk_index)
            .limit(limit)
        )
        if document_ids:
            stmt = stmt.where(KnowledgeChunk.document_id.in_(document_ids))
        return list(self.db.execute(stmt).all())

    def delete_chunks(self, document: KnowledgeDocument) -> None:
        for chunk in list(document.chunks):
            self.db.delete(chunk)
        self.db.flush()

    def stats(self, organization_id: uuid.UUID) -> dict:
        document_rows = self.db.execute(
            select(KnowledgeDocument.status, KnowledgeDocument.doc_type, func.count())
            .where(KnowledgeDocument.organization_id == organization_id)
            .group_by(KnowledgeDocument.status, KnowledgeDocument.doc_type)
        ).all()
        by_status: dict[str, int] = {}
        by_type: dict[str, int] = {}
        for status, doc_type, count in document_rows:
            by_status[str(status)] = by_status.get(str(status), 0) + int(count)
            by_type[str(doc_type)] = by_type.get(str(doc_type), 0) + int(count)

        documents = sum(by_status.values())
        chunk_count, total_chars = self.db.execute(
            select(
                func.count(KnowledgeChunk.id),
                func.coalesce(func.sum(KnowledgeChunk.char_count), 0),
            )
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .where(KnowledgeDocument.organization_id == organization_id)
        ).one()

        tag_rows = self.db.execute(
            select(KnowledgeDocument.tags).where(
                KnowledgeDocument.organization_id == organization_id
            )
        ).scalars()
        tag_counts: dict[str, int] = {}
        for tags in tag_rows:
            for tag in tags or []:
                tag_counts[str(tag)] = tag_counts.get(str(tag), 0) + 1
        top_tags = [
            {"tag": tag, "count": count}
            for tag, count in sorted(tag_counts.items(), key=lambda item: item[1], reverse=True)[:10]
        ]

        return {
            "documents": documents,
            "chunks": int(chunk_count or 0),
            "total_chars": int(total_chars or 0),
            "by_status": by_status,
            "by_type": by_type,
            "top_tags": top_tags,
        }


__all__ = ["KnowledgeRepository"]
