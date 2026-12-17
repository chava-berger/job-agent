from app.models import Document
from app.schemas import DocumentOut


def document_out(d: Document) -> DocumentOut:
    return DocumentOut(id=d.id, job_id=d.job_id, kind=d.kind, language=d.language, tone=d.tone, title=d.title,
                       content=d.content, warnings=d.warnings or [], method=d.method, created_at=d.created_at)
