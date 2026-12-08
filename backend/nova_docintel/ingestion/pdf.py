import unicodedata
from dataclasses import dataclass
from io import BytesIO

from pypdf import PdfReader


@dataclass(frozen=True)
class Page:
    number: int
    text: str


def normalize(text: str) -> str:
    """Standardize line endings and canonically equivalent Unicode."""
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))


def extract_pages(payload: bytes) -> list[Page]:
    reader = PdfReader(BytesIO(payload), strict=True)
    if reader.is_encrypted:
        raise ValueError("encrypted PDFs are unsupported")
    pages = [Page(number, normalize(page.extract_text())) for number, page in enumerate(reader.pages, 1)]
    if not any(page.text.strip() for page in pages):
        raise ValueError("PDF has no extractable text; OCR is outside this pipeline")
    return pages
