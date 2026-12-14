from langchain_core.tools import tool

from ..inbox import inbox_file
from ..readers import read_file


@tool
def read_document(path: str) -> str:
    """Read inbox text, DOCX, PDF or image. Scans use local English OCR."""
    try:
        return read_file(inbox_file(path))
    except (UnicodeError, OSError):
        return "Error: Cannot read file or unsupported encoding"
    except ValueError as exc:
        return f"Error: {exc}"
    except Exception as exc:
        return f"Error: Unable to parse document ({type(exc).__name__})"
