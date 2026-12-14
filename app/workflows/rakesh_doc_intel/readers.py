"""Local document readers. Never hand paths to OCR or send images to a service."""
import io
import os
from pathlib import Path
from threading import Lock
from typing import BinaryIO
from zipfile import ZipFile

MAX_BYTES = 25 * 1024 * 1024
MAX_PIXELS = 20_000_000


# LangGraph may dispatch several documents concurrently. PyMuPDF needs serial access.
_pdf_lock = Lock()


def tessdata_dir() -> Path | None:
    for folder in (
        os.environ.get("TESSDATA_PREFIX"), "/opt/homebrew/share/tessdata",
        "/usr/local/share/tessdata", "/usr/share/tesseract-ocr/5/tessdata",
        "/usr/share/tessdata",
    ):
        if folder and (Path(folder) / "eng.traineddata").is_file():
            return Path(folder)
    return None


def ocr(png: bytes) -> str:
    import pymupdf

    folder = tessdata_dir()
    if not folder:
        raise ValueError("Set TESSDATA_PREFIX to the folder containing eng.traineddata")
    data = pymupdf.Pixmap(png).pdfocr_tobytes(language="eng", tessdata=str(folder))
    with pymupdf.open("pdf", data) as result:
        return result[0].get_text().strip()


def read_pdf(data: bytes) -> str:
    import pymupdf

    pages = []
    with _pdf_lock, pymupdf.open("pdf", data) as pdf:
        if pdf.needs_pass or not 1 <= len(pdf) <= 100:
            raise ValueError("Expected an unlocked PDF with 1–100 pages")
        for page in pdf:
            text = page.get_text().strip()
            if not text and page.get_images():
                scale = min(3, 4000 / max(page.rect.width, page.rect.height))
                text = ocr(page.get_pixmap(matrix=pymupdf.Matrix(scale, scale)).tobytes("png"))
                if not text:
                    raise ValueError(f"No readable text on scanned page {page.number + 1}")
            pages.append(text)
    return "\n\n".join(pages)


def read_docx(data: bytes) -> str:
    from docx import Document
    from docx.text.paragraph import Paragraph

    with ZipFile(io.BytesIO(data)) as archive:
        if sum(item.file_size for item in archive.infolist()) > MAX_BYTES:
            raise ValueError("Expanded Word document exceeds 25 MiB")
    lines = []
    for block in Document(io.BytesIO(data)).iter_inner_content():
        if isinstance(block, Paragraph):
            lines.append(block.text)
        else:
            lines.extend("\t".join(cell.text for cell in row.cells) for row in block.rows)
    return "\n".join(lines)


def read_image(data: bytes) -> str:
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as image:
        if image.width * image.height > MAX_PIXELS or image.n_frames != 1:
            raise ValueError("Expected a single image up to 20 megapixels")
        buffer = io.BytesIO()
        ImageOps.exif_transpose(image).convert("RGB").save(buffer, format="PNG")
        with _pdf_lock:
            return ocr(buffer.getvalue())


def read_file(path: str, stream: BinaryIO, size: int) -> str:
    if size > MAX_BYTES:
        raise ValueError("Expected a file up to 25 MiB")
    data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("File exceeds 25 MiB")
    suffix = Path(path).suffix.lower()
    if suffix == ".pdf":
        text = read_pdf(data)
    elif suffix == ".docx":
        text = read_docx(data)
    elif suffix in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"}:
        text = read_image(data)
    else:
        text = data.decode("utf-8-sig")
    if not text.strip() or "\x00" in text:
        raise ValueError("No readable text")
    return text
