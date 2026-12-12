"""Local demo server for a machine WITHOUT Docker:  python scripts/devserver.py [--port 8000] [--fresh]

Starts an embedded PostgreSQL 16 + pgvector (dev dependency pixeltable-pgserver) under backend/.pgdev,
applies the migrations, creates demo users, loads the SYNTHETIC sample bundle (tests/synth.py) through the
real pipeline, and serves the API on http://127.0.0.1:<port>/api/v1.

DEVELOPMENT ONLY. The demo passwords below are public; the data is synthetic and says so. Production runs
through docker compose (see docs/RUNBOOK.md) and never uses this script.

Demo sign-ins:   admin / Alpha-demo-passphrase-1     reviewer / Bravo-demo-passphrase-2     reader / Charlie-demo-passphrase-3
The OCR stand-in: the text layer is reading 1; reading 2 is the same words with the cheque number 984100
changed to 984106, so the Issues screen has a real digit disagreement to show. No OCR engine runs here.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


def main() -> None:
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8000
    import pixeltable_pgserver as pgserver
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    server = pgserver.get_server(BACKEND / ".pgdev", cleanup_mode="stop")
    admin_url = make_url(server.get_uri()).set(drivername="postgresql+psycopg")
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        if "--fresh" in sys.argv:
            c.execute(text("DROP DATABASE IF EXISTS alip3_dev WITH (FORCE)"))
        if not c.execute(text("SELECT 1 FROM pg_database WHERE datname = 'alip3_dev'")).scalar():
            c.execute(text("CREATE DATABASE alip3_dev"))
    admin.dispose()
    os.environ.update({
        "ALIP_ENV": "dev", "ALIP_DATABASE_URL": admin_url.set(database="alip3_dev").render_as_string(hide_password=False),
        "ALIP_DATA_DIR": str(BACKEND / ".devdata"), "ALIP_RENDER_DPI": "110", "ALIP_OCR_ENGINES": '["pdftext","paddle"]',
        "ALIP_ALLOWED_ORIGINS": '["http://localhost:5173","http://127.0.0.1:5173"]', "ALIP_EMBEDDER": "hashing",
    })
    from app import cli
    from app.core.security import User, create_user
    from app.db.session import one, rows, scalar, unit_of_work
    from app.pipeline import runner
    from app.pipeline.ocr import engines
    from app.services import books, review
    from tests import synth

    cli.main(["cli", "migrate"])

    def stand_in(pdf_page, image_path, lang):  # type: ignore[no-untyped-def]
        base = engines.read_pdftext(pdf_page, image_path, lang)
        if base is None:
            return engines.Reading("paddle", "", [], "dev stand-in", "none")
        words = [engines.Word("984106" if w.t == "984100" else w.t, 91.0, w.x, w.y, w.w, w.h, w.line, w.block) for w in base.words]
        return engines.Reading("paddle", engines.words_to_text(words), words, "dev stand-in (NOT an OCR engine)", "none")

    engines.ENGINES["paddle"] = stand_in

    with unit_of_work("system:devserver") as conn:
        if not scalar(conn, "SELECT count(*) FROM app_user"):
            for name, full, role, pw in (("admin", "Demo Administrator", "administrator", "Alpha-demo-passphrase-1"),
                                         ("reviewer", "Demo Reviewer", "reviewer", "Bravo-demo-passphrase-2"),
                                         ("reader", "Demo Reader", "reader", "Charlie-demo-passphrase-3")):
                create_user(conn, name, full, role, pw, "system:devserver", must_change_password=False)
        seeded = scalar(conn, "SELECT count(*) FROM court_case")
    if not seeded:
        from app.core import storage

        with unit_of_work("reviewer") as conn:
            u = one(conn, "SELECT id FROM app_user WHERE username = 'reviewer'")
            reviewer = User(u["id"], "reviewer", "Demo Reviewer", "reviewer")
            case = books.create_case(conn, reviewer, "SYNTHETIC DEMO CASE (not a real case)", "Synthetic Court", "Made by scripts/devserver.py from tests/synth.py")
            for r in rows(conn, "SELECT id FROM app_user WHERE username IN ('admin','reader')"):
                conn.exec_driver_sql("INSERT INTO alip.case_member (case_id, user_id, added_by) VALUES (%s, %s, 'system:devserver')", (case["id"], r["id"]))
            book = books.create_book(conn, reviewer, case_id=case["id"], kind="chargesheet", stored=storage.receive_pdf(synth.pdf_stream(synth.BUNDLE_PAGES)),
                                     file_name="synthetic-bundle.pdf")
        print("pipeline phase 1:", runner.run_pending())
        # A second, untouched case stays in 'review' so the review screens have suggestions to confirm.
        with unit_of_work("reviewer") as conn:
            for e in rows(conn, "SELECT id FROM charge_sheet_extent WHERE book_id = :b", {"b": book["id"]}):
                review.confirm_boundary(conn, reviewer, case["id"], e["id"])
            for s in rows(conn, "SELECT id, code FROM segment_span WHERE book_id = :b AND code IN ('M01','M02','M23','M14')", {"b": book["id"]}):
                review.confirm_span(conn, reviewer, case["id"], s["id"])
            x99 = one(conn, "SELECT id FROM segment_span WHERE book_id = :b AND code = 'X99'", {"b": book["id"]})
            if x99:
                review.reject_span(conn, reviewer, case["id"], x99["id"], "demo: it is a xerox of the cheque")
                review.create_span(conn, reviewer, case["id"], book_id=book["id"], code="M33", start_page=9, end_page=9)
            books.continue_book(conn, reviewer, one(conn, "SELECT * FROM book WHERE id = :b", {"b": book["id"]}))
        print("pipeline phase 2:", runner.run_pending())
        with unit_of_work("reviewer") as conn:
            cs = one(conn, "SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b", {"b": book["id"]})
            import datetime

            books.create_book(conn, reviewer, case_id=case["id"], kind="supplementary", stored=storage.receive_pdf(synth.pdf_stream(synth.SUPPLEMENTARY_PAGES)),
                              file_name="synthetic-supplementary.pdf", received_on=datetime.date(2003, 5, 2), for_charge_sheet_id=cs["charge_sheet_id"])
        print("supplementary phase 1:", runner.run_pending(), "(left in review: confirm its spans on the Spans screen, then press Continue)")
    import threading
    import time

    def work() -> None:                                         # a worker thread, so uploads made in the browser get processed
        while True:
            try:
                if not runner.run_pending(limit=5):
                    time.sleep(2)
            except Exception as exc:
                print("worker error:", exc)
                time.sleep(5)

    threading.Thread(target=work, daemon=True).start()
    import uvicorn

    print(f"\nALIP v3 demo API on http://127.0.0.1:{port}/api/v1  (docs: /api/v1/docs)\n")
    uvicorn.run("app.main:app", host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
