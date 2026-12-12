"""End-to-end check of a DEPLOYED ALIP v3 through its public address, as a signed-in user would use it.

    set ALIP_SMOKE_URL=https://187.126.118.17:8300   set ALIP_SMOKE_USER=...   set ALIP_SMOKE_PASSWORD=...
    python deploy/vps_smoke.py

It uploads a SYNTHETIC bundle made of page IMAGES (no text layer), so the server's real OCR engines must read
it, waits for the automatic stages, confirms the suggestions as a person would, runs the second phase (rules
and, when switched on, the Claude-assisted stages), uploads a synthetic supplementary book, and prints what the
server produced. Everything it creates is in a case labelled SYNTHETIC SMOKE TEST. No real paper is used.
The certificate is not verified (self-signed until v3 has a host name).
"""

from __future__ import annotations

import io
import json
import os
import sys
import time
from pathlib import Path

import httpx
import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from tests import synth  # noqa: E402

URL = os.environ.get("ALIP_SMOKE_URL", "https://187.126.118.17:8300").rstrip("/") + "/api/v1"


def scanned_pdf(pages: list[str]) -> bytes:
    """The synthetic pages as greyscale JPEG IMAGES at 150 dpi: a PDF with no text layer, like a scan."""
    src = pymupdf.open(stream=synth.make_pdf(pages), filetype="pdf")
    out = pymupdf.open()
    for page in src:
        pix = page.get_pixmap(dpi=150, colorspace=pymupdf.csGRAY)
        new = out.new_page(width=page.rect.width, height=page.rect.height)
        new.insert_image(new.rect, stream=pix.tobytes("jpg", jpg_quality=70))     # JPEG, as a scanner saves it
    return out.tobytes()


class Api:
    def __init__(self) -> None:
        self.http = httpx.Client(verify=False, timeout=180)   # noqa: S501  self-signed certificate on the test address
        self.csrf = ""

    def login(self, user: str, password: str) -> dict:
        r = self.http.post(f"{URL}/auth/login", json={"username": user, "password": password})
        r.raise_for_status()
        self.csrf = r.json()["csrf_token"]
        return r.json()["user"]

    def get(self, path: str, **kw):  # type: ignore[no-untyped-def]
        r = self.http.get(URL + path, **kw)
        r.raise_for_status()
        return r.json() if r.headers.get("content-type", "").startswith("application/json") else r

    def send(self, method: str, path: str, expect: int | None = None, **kw):  # type: ignore[no-untyped-def]
        r = self.http.request(method, URL + path, headers={"X-CSRF-Token": self.csrf}, **kw)
        if expect is not None:
            assert r.status_code == expect, (r.status_code, r.text[:300])
            return r.json()
        r.raise_for_status()
        return r.json()

    def wait(self, job_id: int, label: str) -> dict:
        started = time.time()
        while True:
            job = self.get(f"/jobs/{job_id}")
            if job["status"] in ("done", "waiting_review", "failed", "cancelled"):
                print(f"\n-- {label}: job {job_id} {job['status']} after {time.time() - started:.0f}s")
                for e in job["events"]:
                    if e["level"] != "started":
                        stats = {k: v for k, v in e["stats"].items() if k not in ("reports", "rows_by_table", "traceback", "reasons")}
                        print(f"   {e['stage']:13} {e['level']:12} {json.dumps(stats, ensure_ascii=False)[:230]}")
                        if e["level"] in ("failed", "warn", "gate_blocked"):
                            print(f"      {e['message'][:300]}")
                return job
            time.sleep(4)


def main() -> int:
    api = Api()
    print("health:", api.http.get(f"{URL}/health").json())
    user = api.login(os.environ["ALIP_SMOKE_USER"], os.environ["ALIP_SMOKE_PASSWORD"])
    print("signed in:", user)
    label = f"SYNTHETIC SMOKE TEST {time.strftime('%Y-%m-%d %H:%M:%S')}"
    case = api.send("POST", "/cases", json={"label": label, "court": "Synthetic Court", "notes": "made by deploy/vps_smoke.py; not a real case"})
    cid = case["id"]
    book = api.send("POST", f"/cases/{cid}/books", files={"file": ("synthetic-scan.pdf", io.BytesIO(scanned_pdf(synth.BUNDLE_PAGES)), "application/pdf")})
    print(f"case {cid}; book {book['id']} uploaded: {book['page_count']} pages, sha256 {book['sha256'][:16]}…")
    job = api.wait(book["job_id"], "phase 1 (scanned bundle)")
    if job["status"] == "failed":
        return 1
    pages = api.get(f"/books/{book['id']}/pages")
    print("\nprinted page read per file page:", [(p["file_page"], p["printed_page"]) for p in pages])
    ocr = api.get(f"/pages/{pages[6]['id']}/ocr")
    print("readings of file page 7:", [(r["engine"], r["word_count"], r["avg_confidence"], r["engine_version"]) for r in ocr["readings"]])
    print("disagreements on file page 7:", [(d["reading_1"], d["reading_2"], d["is_digit"]) for d in ocr["disagreements"]][:8])
    spans = api.get(f"/books/{book['id']}/spans")
    print("spans suggested:", [(s["code"], s["start_page"], s["end_page"], s["suggested_by"][:22]) for s in spans])
    reports = api.get(f"/cases/{cid}/reports")
    print("reports suggested:", [(r["label"], r["report_type"], [(e["start_page"], e["end_page"]) for e in r["extents"]]) for r in reports])
    issues = api.get(f"/cases/{cid}/issues")
    print("open issues by kind:", issues["open_by_kind"])
    refused = api.http.post(f"{URL}/books/{book['id']}/finish", headers={"X-CSRF-Token": api.csrf})
    print("finish now:", refused.status_code, refused.json().get("rule"), "|", refused.json().get("detail", "")[:160])

    # ---- the person's review
    for r in reports:
        for e in r["extents"]:
            api.send("POST", f"/extents/{e['id']}/confirm", json={})
    for s in spans:
        if s["code"] == "X99":
            api.send("POST", f"/spans/{s['id']}/reject", json={"reason": "smoke test: coded by hand"})
            api.send("POST", f"/books/{book['id']}/spans", json={"code": "M33C" if s["start_page"] == 9 else "X01", "start_page": s["start_page"], "end_page": s["end_page"]})
        elif s["confirmed_by"] is None:
            api.send("POST", f"/spans/{s['id']}/confirm")
    if reports and not any(s["start_page"] <= 9 <= s["end_page"] and s["code"] == "M33C" for s in api.get(f"/books/{book['id']}/spans")):
        api.send("POST", f"/books/{book['id']}/spans", json={"code": "M33C", "start_page": 9, "end_page": 9})   # the xerox of the cheque
    job = api.wait(api.send("POST", f"/books/{book['id']}/continue")["job_id"], "phase 2 (extraction, seizure list, tally)")
    if job["status"] == "failed":
        return 1
    print("\nextracted rows per part:", [(f["table"], f["rows_total"]) for f in api.get(f"/cases/{cid}/facts") if f["rows_total"]])
    for table in ("charge_sheet_accused", "charge_sheet_offence", "charge_sheet_witness"):
        for row in api.get(f"/cases/{cid}/facts/{table}")[:6]:
            shown = {k: row[k] for k in ("name", "list", "act", "section", "lw_no") if k in row and row[k]}
            print(f"   {table}: {shown} | p.{row['page_ref']} | by {row['created_by']} | “{row['value_as_written'][:70]}”")
    for memo in api.get(f"/cases/{cid}/seizures"):
        print(f"memo {memo['memo_no']} ({memo['memo_date']}):")
        for it in memo["items"]:
            print(f"   {it['item_no_as_written']:>3} {it['item_kind']} [{it['copy_kind']}] p.{it['page_ref']} by {it['created_by'][:18]}: {it['description'][:70]} | ids {it['identifiers']}")
    reg = api.get(f"/cases/{cid}/register")
    print("register after the bundle:")
    for r in reg["items"]:
        print(f"   item {r['item_no']}: {r['supply_position']} / {r['where_found']} (pass {r['pass_no']}) {r['matched_on'] or ''}")

    # ---- supplementary upload
    rid = reports[0]["id"] if reports else None
    if rid:
        supp = api.send("POST", f"/cases/{cid}/books/supplementary", files={"file": ("synthetic-supp-scan.pdf", io.BytesIO(scanned_pdf(synth.SUPPLEMENTARY_PAGES)), "application/pdf")},
                        data={"for_charge_sheet_id": str(rid), "received_on": "2003-05-02"})
        api.wait(supp["job_id"], "supplementary phase 1")
        sspans = api.get(f"/books/{supp['id']}/spans")
        print("supplementary spans:", [(s["code"], s["start_page"], s["suggested_by"][:22]) for s in sspans])
        for s in sspans:
            if s["code"] != "X99" and s["confirmed_by"] is None:
                api.send("POST", f"/spans/{s['id']}/confirm")
        api.wait(api.send("POST", f"/books/{supp['id']}/continue")["job_id"], "supplementary phase 2 (tally again)")
        reg = api.get(f"/cases/{cid}/register")
        print("register after the supplementary book:")
        for r in reg["items"]:
            refs = "; ".join(f"{x['place']} {x['pages']} [{x['copy_kind']}]" for x in r["refs"])
            print(f"   item {r['item_no']}: {r['supply_position']} / {r['where_found']} | {refs}")
        print("supplied but not listed:", [(x["item_kind"], x["description"][:50]) for x in reg["supplied_not_listed"]])
    hits = api.get(f"/cases/{cid}/search", params={"q": "cheque 984100", "mode": "hybrid"})
    print(f"search (embedder {hits['embedder']}, semantic {hits['semantic']}):", [(h["citation"], list(h["score_parts"])) for h in hits["hits"][:4]])
    for fmt, magic in (("docx", b"PK"), ("pdf", b"%PDF-")):
        r = api.http.get(f"{URL}/cases/{cid}/export/not-supplied.{fmt}")
        print(f"export {fmt}: HTTP {r.status_code}, {len(r.content)} bytes, starts correctly: {r.content.startswith(magic)}")
    checks = api.get(f"/cases/{cid}/check-summary")
    print("check summary:", {c["check"]: c["rows_found"] for c in checks["checks"] if c["rows_found"]})
    print("audit chain:", api.get("/admin/audit/verify") if user["role"] == "administrator" else "(not an administrator)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
