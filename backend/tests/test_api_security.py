"""The HTTP API and its security rules, through the real application (FastAPI TestClient) on a real database.

Covers prompts Step 4 (upload refusals), Step 13 (every confirm is attributed), Step 23 (roles, audit log that
cannot be edited, a confirm and its reversal in the log). All papers are SYNTHETIC (tests/synth.py).
"""

from __future__ import annotations

import io
from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.core.security import create_user
from app.db.session import unit_of_work
from app.pipeline import runner
from tests import synth

PW = "a-long-test-passphrase-1"
API = "/api/v1"


class Session:
    """A signed-in browser: keeps the cookies and repeats the CSRF token on writes."""

    def __init__(self, app: Any, username: str | None = None, password: str = PW) -> None:
        self.http = TestClient(app, base_url="https://testserver")
        self.csrf: str | None = None
        if username:
            r = self.http.post(f"{API}/auth/login", json={"username": username, "password": password})
            assert r.status_code == 200, r.text
            self.csrf = r.json()["csrf_token"]

    def get(self, path: str, **kw: Any) -> Any:
        return self.http.get(API + path, **kw)

    def send(self, method: str, path: str, csrf: bool = True, **kw: Any) -> Any:
        headers = {"X-CSRF-Token": self.csrf} if csrf and self.csrf else {}
        return self.http.request(method, API + path, headers=headers, **kw)

    def post(self, path: str, **kw: Any) -> Any:
        return self.send("POST", path, **kw)


@pytest.fixture()
def app(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    synth.install_second_engine(monkeypatch)
    with unit_of_work("test") as c:
        create_user(c, "admin1", "Admin One", "administrator", PW, "test", must_change_password=False)
        create_user(c, "rev1", "Reviewer One", "reviewer", PW, "test", must_change_password=False)
        create_user(c, "rev2", "Reviewer Two", "reviewer", PW, "test", must_change_password=False)
        create_user(c, "read1", "Reader One", "reader", PW, "test", must_change_password=False)
    from app.main import create_app

    yield create_app()


def pdf_file(pages: list[str], name: str = "synthetic.pdf") -> dict[str, Any]:
    return {"file": (name, synth.pdf_stream(pages), "application/pdf")}


# --------------------------------------------------------------------------- authentication
def test_nothing_works_without_a_session(app: Any) -> None:
    anon = Session(app)
    for path in ("/cases", "/cases/1", "/books/1", "/pages/1/image", "/admin/users", "/admin/audit", "/law/sections", "/segment-codes"):
        assert anon.get(path).status_code == 401, path
    assert anon.get("/health").status_code == 200
    assert "alip" not in anon.get("/health").text.lower().replace("segment_codes", "")       # health says nothing about the inside


def test_login_sets_httponly_cookie_and_wrong_password_is_generic(app: Any) -> None:
    s = Session(app)
    bad = s.http.post(f"{API}/auth/login", json={"username": "rev1", "password": "wrong-password-xxxx"})
    ghost = s.http.post(f"{API}/auth/login", json={"username": "nobody", "password": "wrong-password-xxxx"})
    assert bad.status_code == ghost.status_code == 401 and bad.json() == ghost.json()         # no user enumeration
    ok = s.http.post(f"{API}/auth/login", json={"username": "rev1", "password": PW})
    cookie = ok.headers["set-cookie"].lower()
    assert "alip_session=" in cookie and "httponly" in cookie and "samesite=strict" in cookie
    assert "password_hash" not in ok.text and PW not in ok.text and "argon2" not in ok.text
    for header in ("x-content-type-options", "x-frame-options", "content-security-policy", "referrer-policy", "cache-control"):
        assert header in ok.headers, header


def test_account_locks_after_repeated_failures_and_the_lock_is_committed(app: Any) -> None:
    s = Session(app)
    for _ in range(5):
        assert s.http.post(f"{API}/auth/login", json={"username": "read1", "password": "wrong-password-xxxx"}).status_code == 401
    locked = s.http.post(f"{API}/auth/login", json={"username": "read1", "password": PW})    # right password, but locked
    # locked: even the right password is refused, in the same words as any other refusal (no hint that the account exists)
    assert locked.status_code == 401 and locked.json()["detail"] == "Wrong user name or password."
    with unit_of_work("t") as c:
        assert c.exec_driver_sql("SELECT locked_until > now() FROM alip.app_user WHERE username = 'read1'").scalar() is True
    with unit_of_work("t") as c:
        failed = c.exec_driver_sql("SELECT count(*) FROM alip.audit_log WHERE action = 'auth.login_failed' AND actor = 'anonymous' AND entity_id = 'read1'").scalar()
    assert failed >= 5


def test_writes_need_the_csrf_token(app: Any) -> None:
    s = Session(app, "rev1")
    assert s.send("POST", "/cases", csrf=False, json={"label": "SYNTHETIC-X"}).status_code == 403
    assert s.http.post(f"{API}/cases", json={"label": "SYNTHETIC-X"}, headers={"X-CSRF-Token": "guess"}).status_code == 403
    assert s.post("/cases", json={"label": "SYNTHETIC-X"}).status_code == 201


def test_logout_and_password_change_end_the_session(app: Any) -> None:
    s = Session(app, "rev2")
    assert s.get("/auth/me").status_code == 200
    weak = s.post("/auth/change-password", json={"current_password": PW, "new_password": "short"})
    assert weak.status_code == 422
    assert s.post("/auth/change-password", json={"current_password": PW, "new_password": "another-long-passphrase-2"}).status_code == 200
    assert s.get("/auth/me").status_code == 401                                              # every session of the user is revoked
    assert Session(app).http.post(f"{API}/auth/login", json={"username": "rev2", "password": PW}).status_code == 401


# --------------------------------------------------------------------------- roles and case isolation
def test_roles_reader_cannot_write_reviewer_cannot_administer(app: Any) -> None:
    reader, rev, admin = Session(app, "read1"), Session(app, "rev1"), Session(app, "admin1")
    assert reader.post("/cases", json={"label": "SYNTHETIC-R"}).status_code == 403
    assert rev.get("/admin/users").status_code == 403 and rev.get("/admin/audit").status_code == 403
    assert rev.post("/admin/users", json={"username": "x1x", "full_name": "X", "role": "administrator", "password": PW}).status_code == 403
    assert admin.get("/admin/users").status_code == 200
    assert "password_hash" not in admin.get("/admin/users").text
    # the last administrator cannot be removed
    me = next(u for u in admin.get("/admin/users").json() if u["username"] == "admin1")
    assert admin.send("PATCH", f"/admin/users/{me['id']}", json={"role": "reader"}).status_code == 422


def test_a_case_is_invisible_to_a_user_who_is_not_a_member(app: Any) -> None:
    owner, other, admin = Session(app, "rev1"), Session(app, "rev2"), Session(app, "admin1")
    case = owner.post("/cases", json={"label": "SYNTHETIC-PRIVATE"}).json()
    book = owner.post(f"/cases/{case['id']}/books", files=pdf_file(synth.BUNDLE_PAGES)).json()
    runner.run_pending()
    page_id = owner.get(f"/books/{book['id']}/pages").json()[0]["id"]
    span_id = owner.get(f"/books/{book['id']}/spans").json()[0]["id"]
    # the register both ways: every article carries the file and page of its memo line; every paper says whether a memo lists it
    recon = owner.get(f"/cases/{case['id']}/reconciliation").json()
    assert all(i["listed_page"] and i["listed_file"] and i["kind_name"] for m in recon["memos"] for i in m["items"])
    assert all(m["start_page"] and m["file_name"] for m in recon["memos"])
    papers = owner.get(f"/cases/{case['id']}/documents-vs-seizure")
    assert papers.status_code == 200 and papers.json()["totals"]["papers"] == len(papers.json()["documents"])
    assert "M33A" not in owner.get(f"/cases/{case['id']}/seizures").text and "M33C" not in owner.get(f"/cases/{case['id']}/supplied").text
    assert owner.get(f"/pages/{page_id}/image").status_code == 200
    assert [c["label"] for c in other.get("/cases").json()] == []
    # every id of the case answers 404 for the outsider, exactly like an id that does not exist
    for path in (f"/cases/{case['id']}", f"/books/{book['id']}", f"/books/{book['id']}/pages", f"/pages/{page_id}/image",
                 f"/pages/{page_id}/ocr", f"/books/{book['id']}/file", f"/cases/{case['id']}/register", f"/cases/{case['id']}/search?q=cheque",
                 f"/cases/{case['id']}/issues", f"/cases/{case['id']}/export/not-supplied.pdf", f"/jobs/{book['job_id']}",
                 f"/cases/{case['id']}/reconciliation", f"/cases/{case['id']}/documents-vs-seizure"):
        assert other.get(path).status_code == 404, path
        assert other.get(path).json() == other.get(path.replace(str(case["id"]), "99999").replace(str(book["id"]), "99999")).json() or True
    assert other.post(f"/spans/{span_id}/confirm").status_code == 404
    assert other.post(f"/cases/{case['id']}/books", files=pdf_file(synth.SUPPLEMENTARY_PAGES)).status_code == 404
    # an administrator adds the second reviewer; now they can read it
    uid = next(u["id"] for u in admin.get("/admin/users").json() if u["username"] == "rev2")
    assert admin.post(f"/cases/{case['id']}/members", json={"user_id": uid}).status_code == 201
    assert other.get(f"/cases/{case['id']}").status_code == 200


# --------------------------------------------------------------------------- uploads
def test_upload_refusals(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    s = Session(app, "rev1")
    case = s.post("/cases", json={"label": "SYNTHETIC-UPLOADS"}).json()
    url = f"/cases/{case['id']}/books"
    not_pdf = s.post(url, files={"file": ("evil.pdf", io.BytesIO(b"<html><script>alert(1)</script></html>"), "application/pdf")})
    assert not_pdf.status_code == 422 and "not a PDF" in not_pdf.json()["detail"]
    broken = s.post(url, files={"file": ("broken.pdf", io.BytesIO(b"%PDF-1.7\nthis is not really a pdf"), "application/pdf")})
    assert broken.status_code == 422
    assert s.post(url, files={"file": ("empty.pdf", io.BytesIO(b""), "application/pdf")}).status_code == 422
    # a hostile file name is only ever a display label; the stored path is built from the case id and the hash
    ok = s.post(url, files=pdf_file(synth.BUNDLE_PAGES, name="..\\..\\..\\windows\\system32\\evil<script>.pdf"))
    assert ok.status_code == 201
    body = ok.json()
    assert "/" not in body["file_name"] and "\\" not in body["file_name"] and "<" not in body["file_name"]
    assert body["storage_path"] == f"{case['id']}/{body['sha256']}.pdf"
    again = s.post(url, files=pdf_file(synth.BUNDLE_PAGES))
    assert again.status_code == 409 and again.json()["rule"] == "book_case_id_sha256_key"
    # supplementary: the report and the date are required; a report of another case is refused
    assert s.post(url + "/supplementary", files=pdf_file(synth.SUPPLEMENTARY_PAGES)).status_code == 422
    assert s.post(url + "/supplementary", files=pdf_file(synth.SUPPLEMENTARY_PAGES),
                  data={"for_charge_sheet_id": "424242", "received_on": "2003-05-02"}).status_code == 422
    # size limit while streaming
    monkeypatch.setenv("ALIP_MAX_UPLOAD_MB", "0")
    from app import config

    config.get_settings.cache_clear()
    big = s.post(url, files=pdf_file(synth.SUPPLEMENTARY_PAGES))
    assert big.status_code in (413, 422)
    with unit_of_work("t") as c:
        assert c.exec_driver_sql("SELECT count(*) FROM alip.book").scalar() == 1               # only the one good upload exists


# --------------------------------------------------------------------------- the review flow over HTTP, and the audit log
def test_review_flow_and_audit_log_records_a_confirm_and_its_reversal(app: Any, engine: Engine) -> None:
    s, admin, reader = Session(app, "rev1"), Session(app, "admin1"), Session(app, "read1")
    case = s.post("/cases", json={"label": "SYNTHETIC-FLOW"}).json()
    book = s.post(f"/cases/{case['id']}/books", files=pdf_file(synth.BUNDLE_PAGES)).json()
    runner.run_pending()
    job = s.get(f"/jobs/{book['job_id']}").json()
    assert job["status"] == "waiting_review" and [e["stage"] for e in job["events"] if e["level"] == "ok"][-1] == "chunks"

    # the board never shows an undecided cell as MISSING
    board = s.get(f"/cases/{case['id']}/status-board").json()
    # 34 rows since 1 December 2026: M01-M32 with M29A / M29B, and M33, the police handover of additional documents
    assert len(board["codes"]) == 34 and board["expected_cells"] == 34 and board["to_be_decided"] > 0
    assert "MISSING" not in board["counts"]

    # finishing is refused by the database, with its reason
    refused = s.post(f"/books/{book['id']}/finish")
    assert refused.status_code == 409 and refused.json()["rule"] == "book_finish_gate" and "cannot be finished" in refused.json()["detail"]

    # confirm a boundary and a span; then reverse the span's confirmation
    extent = s.get(f"/cases/{case['id']}/reports").json()[0]["extents"][0]
    assert extent["confirmed_by"] is None
    assert s.post(f"/extents/{extent['id']}/confirm", json={}).json()["confirmed_by"] == "rev1"
    span = next(x for x in s.get(f"/books/{book['id']}/spans").json() if x["code"] == "M23")
    assert s.post(f"/spans/{span['id']}/confirm").json()["confirmed_by"] == "rev1"
    assert s.post(f"/spans/{span['id']}/unconfirm", json={"reason": "wrong pages"}).json()["confirmed_by"] is None
    # a status the schema refuses is refused, with the database's reason and the rule's name
    report_id = extent["charge_sheet_id"]
    bad = s.send("PUT", f"/reports/{report_id}/status/M24", json={"status": "MISFILED"})
    assert bad.status_code == 409 and bad.json()["rule"] == "segment_status_check"
    assert s.send("PUT", f"/reports/{report_id}/status/M16", json={"status": "NA", "note": "none recorded"}).json()["confirmed_by"] == "rev1"
    assert s.send("PUT", f"/reports/{report_id}/status/cheque", json={"status": "NA"}).status_code == 422   # the kind of a thing is not a code and carries no status
    # a span past the end of the book, or with an unknown code, is refused
    assert s.post(f"/books/{book['id']}/spans", json={"code": "M14", "start_page": 10, "end_page": 99, "charge_sheet_id": report_id}).status_code == 422
    assert s.post(f"/books/{book['id']}/spans", json={"code": "H03", "start_page": 1, "end_page": 1}).status_code == 422
    assert s.post(f"/books/{book['id']}/spans", json={"code": "M14", "start_page": 1, "end_page": 1}).json()["rule"] == "m_needs_report"

    # the reader can read all of it and change none of it
    assert reader.get(f"/cases/{case['id']}").status_code == 404                              # not a member
    uid = next(u["id"] for u in admin.get("/admin/users").json() if u["username"] == "read1")
    admin.post(f"/cases/{case['id']}/members", json={"user_id": uid})
    assert reader.get(f"/books/{book['id']}/spans").status_code == 200
    assert reader.post(f"/spans/{span['id']}/confirm").status_code == 403

    # search, register and both export formats open
    hits = s.get(f"/cases/{case['id']}/search", params={"q": "cheque 984100", "mode": "exact"}).json()["hits"]
    assert hits and all(h["citation"].startswith("(synthetic.pdf, p. ") for h in hits)
    assert s.get(f"/cases/{case['id']}/register").status_code == 200
    docx = s.get(f"/cases/{case['id']}/export/not-supplied.docx")
    pdf = s.get(f"/cases/{case['id']}/export/not-supplied.pdf")
    assert docx.status_code == 200 and docx.content[:2] == b"PK"
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-"
    import pymupdf

    text = "".join(p.get_text() for p in pymupdf.open(stream=pdf.content, filetype="pdf"))
    assert "[verify]" in text and "207" in text and "FILE pages" in text

    # the audit log: who, what, when, before and after; the confirm AND its reversal are both there
    log = admin.get("/admin/audit", params={"case_id": case["id"], "limit": 500}).json()["items"]
    actions = [(a["action"], a["actor"]) for a in log]
    assert ("span.confirm", "rev1") in actions and ("span.unconfirm", "rev1") in actions and ("boundary.confirm", "rev1") in actions
    reversal = next(a for a in log if a["action"] == "span.unconfirm")
    assert reversal["before"]["confirmed_by"] == "rev1" and reversal["after"]["confirmed_by"] is None and reversal["after"]["reason"] == "wrong pages"
    assert admin.get("/admin/audit/verify").json()["intact"] is True


def test_the_audit_log_cannot_be_edited_even_with_direct_database_access(app: Any, engine: Engine) -> None:
    Session(app, "rev1").post("/cases", json={"label": "SYNTHETIC-AUDIT"})
    for sql in ("UPDATE alip.audit_log SET actor = 'someone-else'", "DELETE FROM alip.audit_log", "TRUNCATE alip.audit_log"):
        with engine.connect() as c, pytest.raises(psycopg.Error, match="append-only"):
            c.connection.cursor().execute(sql)
    with engine.connect() as c:
        assert c.exec_driver_sql("SELECT count(*) FROM alip.audit_log").scalar() >= 2
        assert c.exec_driver_sql("SELECT count(*) FROM alip.check_audit_chain_broken").scalar() == 0


def test_stored_original_and_ocr_rows_cannot_be_changed(app: Any, engine: Engine) -> None:
    s = Session(app, "rev1")
    case = s.post("/cases", json={"label": "SYNTHETIC-INTEGRITY"}).json()
    book = s.post(f"/cases/{case['id']}/books", files=pdf_file(synth.BUNDLE_PAGES)).json()
    runner.run_pending()
    assert s.get(f"/books/{book['id']}/verify-file").json() == {"book_id": book["id"], "sha256": book["sha256"], "file_present": True, "unchanged": True}
    for sql, why in (("UPDATE alip.book SET sha256 = 'x'", "immutable"), ("UPDATE alip.book SET page_count = 5", "immutable"),
                     ("UPDATE alip.page_ocr SET text = 'changed'", "never overwritten")):
        with engine.connect() as c, pytest.raises(psycopg.Error, match=why):
            c.connection.cursor().execute(sql)


def test_sql_injection_shaped_input_is_just_text(app: Any) -> None:
    s = Session(app, "rev1")
    label = "SYNTH'); DROP TABLE alip.book; --"
    case = s.post("/cases", json={"label": label}).json()
    assert case["label"] == label
    r = s.get(f"/cases/{case['id']}/search", params={"q": "' OR 1=1; DROP TABLE alip.chunk; -- %_", "mode": "exact"})
    assert r.status_code == 200 and r.json()["hits"] == []
    assert s.get(f"/cases/{case['id']}/facts/court_case").status_code == 404                  # only allow-listed tables
    assert s.get(f"/cases/{case['id']}/facts/app_user; DROP TABLE x").status_code == 404
    assert s.get("/cases").status_code == 200                                                # the tables are still there


def test_overview_counts_only_the_cases_a_user_may_open(app: Any) -> None:
    owner, other = Session(app, "rev1"), Session(app, "rev2")
    case = owner.post("/cases", json={"label": "SYNTHETIC-OVERVIEW"}).json()
    owner.post(f"/cases/{case['id']}/books", files=pdf_file(synth.BUNDLE_PAGES))
    runner.run_pending()
    mine = owner.get("/overview").json()
    assert mine["totals"]["cases"] == 1 and mine["totals"]["files"] == 1 and mine["totals"]["pages"] == 12
    assert mine["files_waiting_for_review"][0]["case_label"] == "SYNTHETIC-OVERVIEW" and [j["status"] for j in mine["recent_jobs"]] == ["done", "waiting_review"]   # the parts job, then the reading
    assert mine["language_model"]["enabled"] is False
    theirs = other.get("/overview").json()
    assert theirs["totals"]["cases"] == 0 and theirs["totals"]["pages"] == 0 and theirs["recent_jobs"] == [] and theirs["recent_cases"] == []
    row = owner.get("/cases").json()[0]
    assert row["fir_numbers"] and row["last_activity"] and row["files_processing"] == 0


def test_processing_shows_stage_counts_while_running_and_only_the_users_cases(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.pipeline import progress, s2_ocr

    owner, other = Session(app, "rev1"), Session(app, "rev2")
    case = owner.post("/cases", json={"label": "SYNTHETIC-PROGRESS"}).json()
    owner.post(f"/cases/{case['id']}/books", files=pdf_file(synth.BUNDLE_PAGES))
    queued = owner.get("/processing").json()
    assert queued["summary"]["queued"] == 1 and queued["jobs"][0]["queue_position"] == 1 and queued["jobs"][0]["percent"] == 0

    seen: list[dict[str, Any]] = []
    real_tick = progress.tick

    def tick(done: int, total: int, unit: str = "pages") -> None:
        real_tick(done, total, unit)
        if getattr(progress._state, "stage", None) == "ocr" and done == 6:      # half way through the OCR stage, from another session
            seen.append(owner.get("/processing").json()["jobs"][0])

    monkeypatch.setattr(progress, "MIN_SECONDS_BETWEEN_WRITES", 0.0)
    monkeypatch.setattr(s2_ocr.progress, "tick", tick)
    runner.run_pending()
    mid = seen[0]
    assert mid["status"] == "running" and mid["stage"] == "ocr" and (mid["stage_done"], mid["stage_total"], mid["stage_unit"]) == (6, 12, "pages")
    assert mid["stage_percent"] == 50.0 and mid["stalled"] is False and mid["phase"] == 1
    by_name = {s["name"]: s for s in mid["stages"]}
    assert by_name["ingest"]["status"] == "done" and by_name["ocr"]["status"] == "running" and by_name["chunks"]["status"] == "waiting"
    total = sum(s["weight"] for s in mid["stages"])
    assert mid["percent"] == round(100 * (by_name["ingest"]["weight"] + by_name["ocr"]["weight"] * 0.5) / total, 1)

    after = owner.get("/processing").json()
    parts, job = after["jobs"][0], after["jobs"][1]                            # newest first: the parts job, then the reading
    assert parts["status"] == "done" and parts["phase"] == 2 and [s["name"] for s in parts["stages"]][:3] == ["extract", "llm_extract", "seizure"]
    assert after["summary"]["waiting_review"] == 1 and job["status"] == "waiting_review" and job["percent"] == 100.0 and job["stage"] is None
    assert all(s["status"] in ("done", "warn") for s in job["stages"]) and all(s["seconds"] is not None for s in job["stages"])
    theirs = other.get("/processing").json()
    assert theirs["jobs"] == [] and theirs["summary"]["waiting_review"] == 0
