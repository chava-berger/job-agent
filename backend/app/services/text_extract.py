"""Extract plain text from uploaded resume files (PDF / DOCX / TXT)."""

import io
import re

from docx import Document as DocxDocument
from pypdf import PdfReader


class UnsupportedFileError(ValueError):
    pass


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    try:
        if name.endswith(".pdf") or data[:5] == b"%PDF-":
            text = _pdf_text(data)
        elif name.endswith(".docx"):
            text = _docx_text(data)
        elif name.endswith(".txt"):
            text = data.decode("utf-8", errors="replace")
        else:
            raise UnsupportedFileError("סוג קובץ לא נתמך. אפשר להעלות PDF, DOCX או TXT.")
    except UnsupportedFileError:
        raise
    except Exception as e:  # noqa: BLE001 - corrupt, truncated or encrypted file from the user
        raise UnsupportedFileError("לא הצלחנו לקרוא את הקובץ. ייתכן שהוא פגום או מוגן בסיסמה. "
                                   "נסו לשמור אותו מחדש כ-PDF או DOCX.") from e
    text = _normalize(text)
    if len(text) < 30:
        raise UnsupportedFileError("לא הצלחנו לחלץ טקסט מהקובץ. אם זה PDF סרוק, נסו קובץ DOCX.")
    return text


def _pdf_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            reader.decrypt("")  # many "protected" PDFs only restrict editing and open with an empty password
        except Exception as e:  # noqa: BLE001
            raise UnsupportedFileError("קובץ ה-PDF מוגן בסיסמה. הסירו את הסיסמה או העלו DOCX.") from e
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _docx_text(data: bytes) -> str:
    doc = DocxDocument(io.BytesIO(data))
    lines = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            lines.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(lines)


def _normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
