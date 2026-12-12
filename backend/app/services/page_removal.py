"""Removing a page that does not belong in an uploaded file (user's request of 6 December 2026, D-41).

"This page disturbs the register; it should not be part of the evidence. Remove it permanently and keep the server
as if this page was never uploaded."

What happens, in ONE transaction (all or nothing):
  * the stored PDF is replaced by the same PDF without the page(s); the book's hash, size and page count follow;
  * the page row, its readings, OCR disagreements, duplicate links and the issues raised on it go;
  * every page after a removed one moves up (file page 260 becomes 259 ...), in EVERY table that holds a file page
    of this book (found from the database's own list of columns, so a table added later is not forgotten);
  * a span or supplied paper that consisted only of removed pages goes; one that ran across them is shortened;
  * the issues whose text names page numbers are raised again by the rule stages (page numbers, near duplicates);
  * the search index of the book is dropped here and rebuilt by the caller after the commit;
  * the page images are renamed to their new numbers (staged as hard links, swapped in only after the commit).
Afterwards the caller re-runs the rule stages of the case (`retally`, no model call) and rebuilds the search index.

What is never removed: the audit log. The act is written there: old and new hash, the pages removed, the reason.

Refused (nothing changes) when:
  * a job of the case is queued or running, or the book is finished (reopen it first);
  * the page is cited by a value the rules cannot read again without a model (an extracted statement, a seized
    article, an index line found there ...): those rows are listed so a person decides first.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pymupdf
from sqlalchemy import Connection, text

from app.config import get_settings
from app.core import storage
from app.core.audit import audit
from app.core.security import User
from app.db.session import execute, one, rows, scalar
from app.pipeline import s1_ingest, s6_duplicates
from app.services.books import Refused

# integer columns that hold a FILE page of the row's own book_id
PAGE_COLUMNS = ("page_ref", "start_page", "end_page", "evidence_page", "file_page", "index_file_page",
                "page_start", "page_end", "start_evidence_page", "end_evidence_page")
# tables this service takes care of itself (rows on a removed page are removed or rebuilt by the rule stages)
HANDLED = {"page", "segment_span", "handover_item", "doc_identifier", "chunk"}
# issues the rule stages raise again with the new page numbers
REGENERATED_ISSUES = ("offset_change", "printed_page_not_found", "near_duplicate")
_PAGE_WORDS = re.compile(r"(?i)\b(file pages?\s+|pp?\.\s*)(\d+)(\s*(?:-|–|to)\s*)?(\d+)?")


@dataclass
class Plan:
    """Files prepared by remove_pages, put in place by finish() after the commit or thrown away by abandon()."""
    book_id: int
    case_id: int
    old_pdf: Path
    new_pdf_temp: Path
    new_pdf: Path
    images_dir: Path
    images_staged: Path
    result: dict[str, Any] = field(default_factory=dict)


# the last page of a range: a range that ENDED on a removed page now ends on the page before it
END_COLUMNS = {"end_page", "page_end", "end_evidence_page", "found_page_end"}


def _shift(col: str, end: bool = False) -> str:
    op = "<=" if end else "<"
    return f'"{col}" - (SELECT count(*) FROM unnest(CAST(:gone AS int[])) AS g(x) WHERE g.x {op} "{col}")'


def _new_number(fp: int, gone: list[int], end: bool = False) -> int:
    return fp - sum(1 for g in gone if (g <= fp if end else g < fp))


def _page_columns(conn: Connection) -> list[tuple[str, str]]:
    return [(r["t"], r["c"]) for r in rows(conn, """
        SELECT c.table_name AS t, c.column_name AS c FROM information_schema.columns c
        JOIN information_schema.tables t ON t.table_schema = c.table_schema AND t.table_name = c.table_name AND t.table_type = 'BASE TABLE'
        WHERE c.table_schema = 'alip' AND c.data_type = 'integer' AND c.column_name = ANY(:cols)
          AND EXISTS (SELECT 1 FROM information_schema.columns b
                      WHERE b.table_schema = 'alip' AND b.table_name = c.table_name AND b.column_name = 'book_id')
        ORDER BY 1, 2""", {"cols": list(PAGE_COLUMNS)})]


def _renumber_text(s: str | None, gone: list[int]) -> str | None:
    """Page numbers written in a sentence ("file page 642", "pp. 259-408") moved to their new numbers."""
    if not s:
        return s

    def sub(m: re.Match[str]) -> str:
        a = _new_number(int(m.group(2)), gone)
        out = f"{m.group(1)}{a}"
        if m.group(3) and m.group(4):
            out += f"{m.group(3)}{_new_number(int(m.group(4)), gone, end=True)}"
        elif m.group(3):
            out += m.group(3)
        return out

    return _PAGE_WORDS.sub(sub, s)


def _renumber_details(d: Any, gone: list[int], book_id: int) -> Any:
    if not isinstance(d, dict):
        return d
    out = dict(d)
    for k in ("file_page", "from_file_page", "to_file_page", "page"):
        if isinstance(out.get(k), int):
            out[k] = _new_number(out[k], gone)
    if isinstance(out.get("original_page"), int) and out.get("original_book") in (None, book_id):
        out["original_page"] = _new_number(out["original_page"], gone)
    return out


def remove_pages(conn: Connection, user: User, book: dict[str, Any], pages: list[int], reason: str) -> Plan:
    """Do the database part of the removal and prepare the files. The caller commits, then calls finish(plan)."""
    b = int(book["id"])
    gone = sorted({int(p) for p in pages})
    if not gone or gone[0] < 1 or gone[-1] > book["page_count"]:
        raise Refused(f"Pages must be between 1 and {book['page_count']}.", status=422)
    if len(gone) >= book["page_count"]:
        raise Refused("That would remove every page: delete the file instead.", status=422)
    if not reason.strip():
        raise Refused("Give the reason the page is removed; it is kept in the audit log.", status=422)
    if book["state"] == "finished":
        raise Refused("This file is finished. Reopen it before removing a page.")
    if one(conn, "SELECT 1 AS x FROM job WHERE case_id = :c AND status IN ('queued','running')", {"c": book["case_id"]}):
        raise Refused("A file of this case is being processed. Wait for the job to end, then remove the page.")
    p = {"b": b, "gone": gone}
    columns = _page_columns(conn)

    # ---- refuse when a removed page carries a value the rules cannot read again
    cited: list[str] = []
    for t, c in columns:
        if t in HANDLED:
            continue
        if c in END_COLUMNS:
            continue
        start = {"start_page": "end_page", "page_start": "page_end", "start_evidence_page": "end_evidence_page"}.get(c)
        if start and (t, start) in columns:                       # a range is shortened; only a range of removed pages alone refuses
            n = scalar(conn, f"""SELECT count(*) FROM {t} WHERE book_id = :b AND "{c}" IS NOT NULL AND NOT EXISTS
                                 (SELECT 1 FROM generate_series("{c}", COALESCE("{start}", "{c}")) AS q(fp) WHERE q.fp <> ALL(:gone))""", p)
        else:
            n = scalar(conn, f'SELECT count(*) FROM {t} WHERE book_id = :b AND "{c}" = ANY(:gone)', p)
        if n:
            cited.append(f"{t}.{c}: {n} row(s)")
    n = scalar(conn, "SELECT count(*) FROM document_index_item WHERE found_book_id = :b AND (found_page = ANY(:gone) OR found_page_end = ANY(:gone))", p)
    if n:
        cited.append(f"document_index_item.found_page: {n} row(s)")
    if cited:
        raise Refused("The page is cited by values that cannot be read again without the model: " + "; ".join(cited)
                      + ". Correct or remove those first.")

    # ---- the new PDF (verified against the stored hash first)
    s = get_settings()
    old_pdf = storage.original_path(book["case_id"], book["sha256"])
    if not old_pdf.exists() or not storage.verify_original(old_pdf, book["sha256"]):
        raise Refused("The stored PDF does not match its recorded hash; nothing was changed.")
    with pymupdf.open(old_pdf) as doc:
        if doc.page_count != book["page_count"]:
            raise Refused(f"The stored PDF has {doc.page_count} pages, the record says {book['page_count']}; nothing was changed.")
        doc.delete_pages([g - 1 for g in gone])
        data = doc.tobytes(garbage=3, deflate=True)
        new_count = doc.page_count
    sha = hashlib.sha256(data).hexdigest()
    fd, tmp = tempfile.mkstemp(prefix="removal-", suffix=".part", dir=old_pdf.parent)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    new_pdf = storage.original_path(book["case_id"], sha)

    # ---- the page images, staged under their new numbers (hard links; nothing is moved before the commit)
    images_dir = s.page_images_dir / str(b)
    staged = s.page_images_dir / f"{b}.renumbered"
    shutil.rmtree(staged, ignore_errors=True)
    staged.mkdir(parents=True)
    plan = Plan(b, int(book["case_id"]), old_pdf, Path(tmp), new_pdf, images_dir, staged)
    try:
        conn.execute(text("SELECT set_config('alip.purge', 'on', true)"))
        removed_text = {r["file_page"]: (r["text"] or "")[:300] for r in rows(conn, """
            SELECT p.file_page, (SELECT o.text FROM page_ocr o WHERE o.page_id = p.id ORDER BY o.id LIMIT 1) AS text
            FROM page p WHERE p.book_id = :b AND p.file_page = ANY(:gone)""", p)}
        gone_ids = "(SELECT id FROM page WHERE book_id = :b AND file_page = ANY(:gone))"
        out: dict[str, Any] = {}

        # pages and what hangs on them
        execute(conn, f"DELETE FROM review WHERE issue_id IN (SELECT id FROM issue WHERE page_id IN {gone_ids})", p)
        out["issues on the page"] = execute(conn, f"DELETE FROM issue WHERE page_id IN {gone_ids}", p)
        execute(conn, f"DELETE FROM ocr_disagreement WHERE page_id IN {gone_ids}", p)
        execute(conn, f"DELETE FROM page_duplicate WHERE page_id IN {gone_ids} OR original_page_id IN {gone_ids}", p)
        execute(conn, f"DELETE FROM charge_sheet_number_variant WHERE page_id IN {gone_ids}", p)
        out["readings"] = execute(conn, f"DELETE FROM page_ocr WHERE page_id IN {gone_ids}", p)

        # issues whose words name page numbers: raised again by the rules below
        execute(conn, """DELETE FROM review WHERE issue_id IN (SELECT id FROM issue WHERE book_id = :b AND status = 'open' AND kind = ANY(:k))""",
                {**p, "k": list(REGENERATED_ISSUES)})
        out["page-number issues raised again"] = execute(conn, "DELETE FROM issue WHERE book_id = :b AND status = 'open' AND kind = ANY(:k)",
                                                          {**p, "k": list(REGENERATED_ISSUES)})

        # supplied papers and spans that were only the removed pages
        dead_spans = "(SELECT id FROM segment_span WHERE book_id = :b AND start_page >= :lo AND end_page <= :hi AND NOT EXISTS (SELECT 1 FROM generate_series(start_page, end_page) AS q(fp) WHERE q.fp <> ALL(:gone)))"
        pp = {**p, "lo": gone[0], "hi": gone[-1]}
        dead_items = f"(SELECT id FROM handover_item WHERE book_id = :b AND (span_id IN {dead_spans} OR (page_start IS NOT NULL AND NOT EXISTS (SELECT 1 FROM generate_series(page_start, COALESCE(page_end, page_start)) AS q(fp) WHERE q.fp <> ALL(:gone)))))"
        execute(conn, f"DELETE FROM tally_reference WHERE handover_item_id IN {dead_items}", pp)
        execute(conn, f"DELETE FROM tally WHERE status = 'UNLISTED' AND handover_item_id IN {dead_items}", pp)
        execute(conn, f"""UPDATE tally SET status = 'NOT_SUPPLIED', handover_item_id = NULL, pass_no = NULL, similarity = NULL, missing_pages = NULL,
                                           matched_on = NULL, supplied_text = NULL, confirmed_by = NULL WHERE handover_item_id IN {dead_items}""", pp)
        execute(conn, f"DELETE FROM doc_identifier WHERE handover_item_id IN {dead_items}", pp)
        for t in ("item_physical", "item_cheque", "item_contract_note", "item_register", "item_minute_book", "item_document"):
            execute(conn, f"DELETE FROM {t} WHERE handover_item_id IN {dead_items}", pp)
        execute(conn, f"UPDATE handover_item SET parent_item_id = NULL WHERE parent_item_id IN {dead_items}", pp)
        out["supplied papers removed"] = execute(conn, f"DELETE FROM handover_item WHERE id IN {dead_items}", pp)
        execute(conn, f"DELETE FROM review WHERE span_id IN {dead_spans}", pp)
        execute(conn, f"UPDATE issue SET span_id = NULL WHERE span_id IN {dead_spans}", pp)
        execute(conn, f"UPDATE segment_span SET parent_span_id = NULL WHERE parent_span_id IN {dead_spans}", pp)
        out["spans removed"] = execute(conn, f"DELETE FROM segment_span WHERE id IN {dead_spans}", pp)
        out["identifiers read on the page"] = execute(conn, "DELETE FROM doc_identifier WHERE book_id = :b AND page_ref = ANY(:gone)", p)
        execute(conn, "UPDATE segment_span SET evidence_page = start_page WHERE book_id = :b AND evidence_page = ANY(:gone)", p)

        # search index: dropped here, rebuilt by the caller once the new numbering is committed
        out["search leaves dropped"] = execute(conn, "DELETE FROM chunk WHERE book_id = :b", p)
        execute(conn, "DELETE FROM chunk_version WHERE book_id = :b", p)

        # the page row goes, then every later page moves up (via a high band so (book_id, file_page) never collides)
        before = {r["id"]: (r["file_page"], r["image_path"]) for r in rows(conn, "SELECT id, file_page, image_path FROM page WHERE book_id = :b", p)}
        out["pages removed"] = execute(conn, "DELETE FROM page WHERE book_id = :b AND file_page = ANY(:gone)", p)
        execute(conn, "UPDATE page SET file_page = file_page + 1000000 WHERE book_id = :b AND file_page > :lo", pp)
        execute(conn, "UPDATE page SET file_page = file_page - 1000000 - (SELECT count(*) FROM unnest(CAST(:gone AS int[])) AS g(x) WHERE g.x < file_page - 1000000) WHERE book_id = :b AND file_page > 1000000", p)
        moved = 0
        by_table: dict[str, list[str]] = {}
        for t, c in columns:
            if t != "page":
                by_table.setdefault(t, []).append(c)
        for t, cols in by_table.items():                          # one statement per table: a range's start and end move together
            sets = ", ".join(f'"{c}" = CASE WHEN "{c}" >= :lo THEN {_shift(c, c in END_COLUMNS)} ELSE "{c}" END' for c in cols)
            where = " OR ".join(f'"{c}" >= :lo' for c in cols)
            moved += execute(conn, f"UPDATE {t} SET {sets} WHERE book_id = :b AND ({where})", pp)
        execute(conn, f"""UPDATE document_index_item SET found_page = CASE WHEN found_page >= :lo THEN {_shift('found_page')} ELSE found_page END,
                                 found_page_end = CASE WHEN found_page_end >= :lo THEN {_shift('found_page_end', True)} ELSE found_page_end END
                          WHERE found_book_id = :b AND (found_page >= :lo OR found_page_end >= :lo)""", pp)
        out["page references moved up"] = moved
        for r in rows(conn, "SELECT id, pages FROM handover_item WHERE book_id = :b AND pages IS NOT NULL", p):
            new = _renumber_text(r["pages"], gone)
            if new != r["pages"]:
                execute(conn, "UPDATE handover_item SET pages = :t WHERE id = :i", {"t": new, "i": r["id"]})
        for r in rows(conn, "SELECT id, description, details FROM issue WHERE book_id = :b", p):
            if isinstance(r["details"], dict) and r["details"].get("original_book") not in (None, b):
                continue                                          # it names a page of another file as well: left as it is
            d, det = _renumber_text(r["description"], gone), _renumber_details(r["details"], gone, b)
            if d != r["description"] or det != r["details"]:
                execute(conn, "UPDATE issue SET description = :d, details = CAST(:j AS jsonb) WHERE id = :i",
                        {"d": d, "j": json.dumps(det, ensure_ascii=False, default=str), "i": r["id"]})

        # page images under their new numbers
        for pid, (old_fp, old_path) in before.items():
            if old_fp in gone or not old_path:
                continue
            src = s.page_images_dir / old_path
            new_fp = _new_number(old_fp, gone)
            name = f"{new_fp:05d}{Path(old_path).suffix}" if Path(old_path).stem == f"{old_fp:05d}" else Path(old_path).name
            if src.exists():
                try:
                    os.link(src, staged / name)
                except OSError:
                    shutil.copy2(src, staged / name)
            new_path = f"{b}/{name}"
            if new_path != old_path:
                execute(conn, "UPDATE page SET image_path = :n WHERE id = :i", {"n": new_path, "i": pid})

        # the book's identity follows the new PDF
        note = (f"{datetime.now(UTC):%Y-%m-%d}: file page(s) {', '.join(map(str, gone))} removed by {user.username} ({reason.strip()}); "
                f"old SHA-256 {book['sha256']}, {book['page_count']} pages.")
        execute(conn, """UPDATE book SET sha256 = :sha, page_count = :n, size_bytes = :size, storage_path = :path,
                                         notes = concat_ws(E'\n', NULLIF(notes, ''), CAST(:note AS text)) WHERE id = :b""",
                {"sha": sha, "n": new_count, "size": len(data), "path": f"{book['case_id']}/{sha}.pdf", "note": note, "b": b})
        if scalar(conn, "SELECT count(*) FROM page WHERE book_id = :b", p) != new_count:
            raise RuntimeError("page rows and the new PDF disagree; nothing was changed")
        conn.execute(text("SELECT set_config('alip.purge', 'off', true)"))

        # the rules that write page numbers into their findings, run again on the new numbering (no model call)
        out["page numbers read again"] = s1_ingest.detect_page_layer(conn, b).stats
        out["duplicates found again"] = s6_duplicates.run(conn, b).stats

        audit(conn, actor=user.username, actor_role=user.role, action="book.pages_removed", entity="book", entity_id=b, case_id=book["case_id"],
              before={"file_name": book["file_name"], "sha256": book["sha256"], "page_count": book["page_count"], "pages_removed": gone,
                      "reason": reason.strip()},
              after={"sha256": sha, "page_count": new_count, "rows": out})
        plan.result = {"file": book["file_name"], "pages_removed": gone, "removed_page_began": removed_text,
                       "old_sha256": book["sha256"], "new_sha256": sha, "page_count": [book["page_count"], new_count], **out}
        return plan
    except BaseException:
        abandon(plan)
        raise


def finish(plan: Plan) -> None:
    """After the commit: the new PDF and the renumbered images take the place of the old ones."""
    if not plan.new_pdf.exists():
        os.replace(plan.new_pdf_temp, plan.new_pdf)
    else:
        plan.new_pdf_temp.unlink(missing_ok=True)
    os.chmod(plan.new_pdf, stat.S_IREAD | stat.S_IRGRP)
    if plan.old_pdf != plan.new_pdf and plan.old_pdf.exists():
        os.chmod(plan.old_pdf, stat.S_IWRITE | stat.S_IREAD)
        plan.old_pdf.unlink()
    old = plan.images_dir.with_name(f"{plan.book_id}.before-removal")
    shutil.rmtree(old, ignore_errors=True)
    if plan.images_dir.exists():
        os.replace(plan.images_dir, old)
    os.replace(plan.images_staged, plan.images_dir)
    shutil.rmtree(old, ignore_errors=True)


def abandon(plan: Plan) -> None:
    """The transaction did not commit: the prepared files go, the old ones were never touched."""
    plan.new_pdf_temp.unlink(missing_ok=True)
    shutil.rmtree(plan.images_staged, ignore_errors=True)
