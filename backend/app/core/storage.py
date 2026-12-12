"""Evidence file storage (architecture 6.4): originals are written once and never edited.

* The upload is streamed to a temporary file with a hard size limit while its SHA-256 is computed.
* It must really be a PDF (magic bytes AND it must open), not encrypted, with 1..max pages.
* It is stored as data/originals/<case_id>/<sha256>.pdf. The path is built from the case id and the hash
  only: the name the user's browser sent is kept for display and is never used as a path.
* The stored file is made read-only. Its hash is in the database and can be re-checked at any time.
"""

from __future__ import annotations

import gc
import hashlib
import os
import re
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

import pymupdf

from app.config import get_settings


class UploadRefused(Exception):
    """The file was not accepted. The message is safe to show to the user."""


@dataclass(frozen=True)
class StoredFile:
    sha256: str
    size_bytes: int
    page_count: int
    temp_path: Path


def safe_display_name(name: str | None) -> str:
    """The upload's file name for display: no path, no control characters, bounded length."""
    base = re.split(r"[\\/]", name or "")[-1]
    base = "".join(ch for ch in base if ch.isprintable() and ch not in '<>:"|?*').strip(" .")
    return (base or "upload.pdf")[:200]


def receive_pdf(stream: BinaryIO) -> StoredFile:
    """Stream the upload to a temp file, enforcing the limits. Caller must commit() or discard() it."""
    s = get_settings()
    limit = s.max_upload_mb * 1024 * 1024
    s.originals_dir.mkdir(parents=True, exist_ok=True)
    digest, size = hashlib.sha256(), 0
    fd, tmp_name = tempfile.mkstemp(prefix="incoming-", suffix=".part", dir=s.originals_dir)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out:
            first = True
            while chunk := stream.read(1024 * 1024):
                if first:
                    if not chunk.lstrip(b"\xef\xbb\xbf\r\n\t ").startswith(b"%PDF-"):
                        raise UploadRefused("This is not a PDF file.")
                    first = False
                size += len(chunk)
                if size > limit:
                    raise UploadRefused(f"The file is larger than the limit of {s.max_upload_mb} MB.")
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise UploadRefused("The file is empty.")
        try:
            with pymupdf.open(tmp) as doc:
                if doc.needs_pass or doc.is_encrypted:
                    raise UploadRefused("The PDF is password-protected. Upload an unprotected copy.")
                pages = doc.page_count
                dpi = s.render_dpi
                for index in range(pages):
                    rect = doc[index].rect
                    megapixels = (rect.width / 72 * dpi) * (rect.height / 72 * dpi) / 1e6
                    if megapixels > s.max_page_megapixels:
                        raise UploadRefused(f"Page {index + 1} is {rect.width / 72:.0f} x {rect.height / 72:.0f} inches; rendered it "
                                            f"would be {megapixels:.0f} megapixels (limit {s.max_page_megapixels}). Re-scan or split it.")
        except UploadRefused:
            raise
        except Exception as exc:  # a damaged or fake PDF
            raise UploadRefused("The PDF could not be opened; it may be damaged.") from exc
        if pages < 1:
            raise UploadRefused("The PDF has no pages.")
        if pages > s.max_pages_per_book:
            raise UploadRefused(f"The PDF has {pages} pages; the limit is {s.max_pages_per_book}.")
        return StoredFile(digest.hexdigest(), size, pages, tmp)
    except BaseException:
        _remove(tmp)
        raise


def _remove(path: Path) -> None:
    """Delete a rejected temp file. On Windows a PDF library that failed to open a file can keep its handle
    until its objects are collected, so collect and retry; a file that still cannot be removed is left with
    the .part suffix, which nothing ever reads or serves, and is reported by the housekeeping check."""
    for attempt in range(4):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            gc.collect()
            time.sleep(0.05 * (attempt + 1))


def original_path(case_id: int, sha256: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise ValueError("not a sha256")
    return get_settings().originals_dir / str(int(case_id)) / f"{sha256}.pdf"


def commit_original(stored: StoredFile, case_id: int) -> Path:
    """Move the temp file to its permanent, read-only place. Never overwrites an existing original."""
    target = original_path(case_id, stored.sha256)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        stored.temp_path.unlink(missing_ok=True)       # identical bytes already stored (same hash)
        return target
    os.replace(stored.temp_path, target)
    os.chmod(target, stat.S_IREAD | stat.S_IRGRP)
    return target


def discard(stored: StoredFile) -> None:
    _remove(stored.temp_path)


def verify_original(path: Path, expected_sha256: str) -> bool:
    """Re-hash a stored original (the hash check of the hardening step)."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest() == expected_sha256


def resolve_under(base: Path, relative: str) -> Path:
    """A stored relative path resolved under `base`; refuses anything that escapes it."""
    full = (base / relative).resolve()
    if not full.is_relative_to(base.resolve()):
        raise ValueError("path escapes the data directory")
    return full
