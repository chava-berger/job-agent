import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Document, LLMUsage
from app.routers.serializers import document_out
from app.schemas import DocumentOut, DocumentUpdate, ProfileData
from app.services import export
from app.services.cover_letter import CoverLetter

router = APIRouter(prefix="/api", tags=["documents"])

MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "html": "text/html; charset=utf-8",
}


def _get(db: Session, doc_id: int) -> Document:
    d = db.get(Document, doc_id)
    if d is None:
        raise HTTPException(404, "המסמך לא נמצא")
    return d


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db)):
    return [document_out(d) for d in db.scalars(select(Document).order_by(Document.id.desc())).all()]


@router.get("/documents/{doc_id}", response_model=DocumentOut)
def get_document(doc_id: int, db: Session = Depends(get_db)):
    return document_out(_get(db, doc_id))


@router.put("/documents/{doc_id}", response_model=DocumentOut)
def update_document(doc_id: int, body: DocumentUpdate, db: Session = Depends(get_db)):
    d = _get(db, doc_id)
    try:
        if d.kind == "resume":
            content = ProfileData.model_validate(body.content).model_dump()
        else:
            CoverLetter.model_validate(body.content)
            content = {**d.content, **body.content}
    except ValueError as e:
        raise HTTPException(422, "מבנה המסמך לא תקין") from e
    d.content = content
    d.method = "edited" if d.method != "edited" else d.method
    db.commit()
    return document_out(d)


@router.delete("/documents/{doc_id}", status_code=204)
def delete_document(doc_id: int, db: Session = Depends(get_db)):
    db.delete(_get(db, doc_id))
    db.commit()
    return Response(status_code=204)


@router.get("/documents/{doc_id}/export")
def export_document(doc_id: int, format: Literal["pdf", "docx", "html"] = "pdf", db: Session = Depends(get_db)):
    d = _get(db, doc_id)
    if d.kind == "resume":
        html = export.resume_html(d.content, d.language)
        docx = export.resume_docx
    else:
        html = export.cover_letter_html(d.content, d.language)
        docx = export.cover_letter_docx
    if format == "html":
        body = html.encode("utf-8")
    elif format == "pdf":
        body = export.html_to_pdf(html)
    else:
        body = docx(d.content, d.language)
    name = re.sub(r"[^\w\-]+", "_", f"{d.kind}_{d.id}").strip("_")
    disposition = "inline" if format == "html" else "attachment"
    return Response(body, media_type=MIME[format],
                    headers={"Content-Disposition": f'{disposition}; filename="{name}.{format}"'})


@router.get("/usage")
def usage(db: Session = Depends(get_db)):
    rows = db.execute(select(LLMUsage.purpose, func.count(), func.sum(LLMUsage.input_tokens),
                             func.sum(LLMUsage.output_tokens), func.sum(LLMUsage.cost_usd))
                      .group_by(LLMUsage.purpose)).all()
    by_purpose = [{"purpose": r[0], "calls": r[1], "input_tokens": r[2] or 0, "output_tokens": r[3] or 0,
                   "cost_usd": round(r[4] or 0, 4)} for r in rows]
    return {"total_cost_usd": round(sum(x["cost_usd"] for x in by_purpose), 4), "by_purpose": by_purpose}
