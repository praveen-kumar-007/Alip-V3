"""Links to pages of the record, so every citation an assistant writes can be opened on v3's own screens.

The public address of the server is set per request (from the Host header behind nginx) in `base_url`; a tool that
returns rows with a file and a page adds `link` = <base>/cases/<case>/books/<book>/pages/<page>, the page screen.
"""

from __future__ import annotations

import contextvars
from typing import Any

base_url: contextvars.ContextVar[str] = contextvars.ContextVar("alip_base_url", default="")

_PAGE_KEYS = ("page_ref", "file_page", "page_start", "start_page", "listed_page", "memo_page", "index_file_page", "found_file_page")
_BOOK_KEYS = ("book_id", "listed_book_id", "memo_book_id", "found_book_id")


def public_url(scheme: str | None, host: str | None) -> str:
    host = (host or "").split(",")[0].strip()
    if not host:
        return ""
    return f"{(scheme or 'https').split(',')[0].strip()}://{host}"


def page_link(case_id: int, book_id: int | None, page: int | None) -> str | None:
    if not book_id or not page:
        return None
    return f"{base_url.get()}/cases/{case_id}/books/{book_id}/pages/{page}"


def add_links(case_id: int, value: Any) -> Any:
    """Walks rows (dicts, lists) and adds `link` to every dict that names a file and a page. Pure apart from base_url."""
    if isinstance(value, list):
        return [add_links(case_id, v) for v in value]
    if not isinstance(value, dict):
        return value
    out = {k: add_links(case_id, v) for k, v in value.items()}
    if "link" not in out:
        book = next((out[k] for k in _BOOK_KEYS if isinstance(out.get(k), int)), None)
        page = next((out[k] for k in _PAGE_KEYS if isinstance(out.get(k), int)), None)
        link = page_link(case_id, book, page)
        if link:
            out["link"] = link
    return out
