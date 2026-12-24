"""Rakesh's document boundary. Open each path component relative to a pinned directory."""
import os
import stat
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

INBOX = Path("doc_intel_inbox")
DIGEST = "_digest.md"
REPORTS = ".reports"
DOCUMENT_TYPES = {
    ".txt", ".md", ".log", ".csv", ".tsv", ".json", ".jsonl", ".pdf", ".docx",
    ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp",
}


def _visible(name: str) -> bool:
    return not name.startswith(".") and name.casefold() != DIGEST.casefold()


def _document(path: Path) -> bool:
    # The local demo inbox includes a copy of the shared application's architecture guide.
    return path.as_posix().casefold() != "architecture.md" and path.suffix.lower() in DOCUMENT_TYPES


@contextmanager
def _directory(name, parent=None):
    fd = os.open(name, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def _walk(folder, prefix=Path()):
    for name in sorted(os.listdir(folder)):
        if not _visible(name):
            continue
        path = prefix / name
        info = os.stat(name, dir_fd=folder, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            with _directory(name, folder) as child:
                yield from _walk(child, path)
        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and _document(path):
            yield path, info.st_size


def documents():
    with _directory(INBOX) as folder:
        yield from _walk(folder)


@contextmanager
def open_document(path: str):
    """Never follow links, including links swapped in between listing and reading."""
    relative = Path(path)
    if relative.is_absolute() or not relative.parts or not all(map(_visible, relative.parts)):
        raise ValueError("Path outside allowed inbox documents")

    if not _document(relative):
        raise ValueError("File type outside allowed inbox documents")

    def open_at(parent, parts):
        name, *rest = parts
        if rest:
            with _directory(name, parent) as child:
                return open_at(child, rest)
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("File outside allowed inbox documents")
        return os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)

    with _directory(INBOX) as folder:
        with os.fdopen(open_at(folder, relative.parts), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("Invalid inbox file")
            yield stream, info.st_size


def save_digest(content: str):
    """Replace a fixed filename atomically. Compose exposes only .reports for writing."""
    with _directory(INBOX) as root:
        if os.getenv("DOC_INTEL_REPORT_SUBDIR") == "true":
            with _directory(REPORTS, root) as reports:
                _replace(reports, content)
        else:
            _replace(root, content)


def _replace(folder, content):
    temporary = f".digest-{uuid4().hex}"
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
        os.replace(temporary, DIGEST, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        os.unlink(temporary, dir_fd=folder)
        raise
