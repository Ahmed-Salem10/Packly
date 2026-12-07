"""Upload validation: the name, then the bytes.

The stored type is decided by the content (magic bytes), never by the
client's Content-Type header, and the name's extension must agree with it.
Only a short list of document and image types is accepted. PDFs that declare
active content (JavaScript, launch actions, embedded files) are refused: a
conservative marker check, not a malware scanner (documented in
docs/operations/file-storage.md). Downloads are always attachments with
``nosniff`` and a sandboxing CSP, so no stored file renders in the app's
origin.
"""

import re
import unicodedata

from packly.core.errors import AppError

# content type -> (accepted extensions, magic prefixes)
TYPES: dict[str, tuple[frozenset[str], tuple[bytes, ...]]] = {
    "application/pdf": (frozenset({"pdf"}), (b"%PDF-",)),
    "image/png": (frozenset({"png"}), (b"\x89PNG\r\n\x1a\n",)),
    "image/jpeg": (frozenset({"jpg", "jpeg"}), (b"\xff\xd8\xff",)),
}
PDF_ACTIVE = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFile|RichMedia|XFA)\b")
MAX_NAME = 200


def invalid(code: str, message: str) -> AppError:
    return AppError(code, message, status=422)


def clean_filename(raw: str | None) -> str:
    """A safe display name: the last path segment, no control or bidi
    characters, bounded. Never used to build a storage path."""
    if not raw:
        raise invalid("file_name_invalid", "A file name is required.")
    name = unicodedata.normalize("NFC", raw).replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(
        ch
        for ch in name
        if unicodedata.category(ch)[0] != "C"  # controls, format (bidi), etc.
    ).strip(" .")
    if not name or len(name) > MAX_NAME or "." not in name:
        raise invalid("file_name_invalid", "The file name is not valid.")
    return name


def extension(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower()


def check_extension(name: str) -> None:
    if not any(extension(name) in exts for exts, _ in TYPES.values()):
        raise invalid("file_type_not_allowed", "This file type is not allowed.")


def detect(name: str, head: bytes) -> str:
    """The content type of an upload, or a 422. (PDF active content is
    checked over the whole stream by the upload route.)"""
    for content_type, (extensions, magics) in TYPES.items():
        if any(head.startswith(m) for m in magics):
            if extension(name) not in extensions:
                raise invalid(
                    "file_type_mismatch", "The file's content does not match its name."
                )
            return content_type
    raise invalid("file_type_not_allowed", "This file type is not allowed.")
