from langchain_core.tools import tool

from ..inbox import open_document
from ..readers import read_file


@tool
def read_document(path: str) -> str:
    """Read inbox text, DOCX, PDF or image. Scans use local English OCR."""
    try:
        with open_document(path) as (stream, size):
            return read_file(path, stream, size)
    except (UnicodeError, OSError):
        return "Error: Cannot read file or unsupported encoding"
    except ValueError as exc:
        return f"Error: {exc}"
    except Exception as exc:
        return f"Error: Unable to parse document ({type(exc).__name__})"
