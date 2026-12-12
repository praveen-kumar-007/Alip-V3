"""Operator commands:  python -m app.cli <command>

  migrate                 apply the database migrations (alembic upgrade head)
  create-admin            create the first administrator from ALIP_BOOTSTRAP_ADMIN_USERNAME / _PASSWORD
  run-jobs                run every queued job in this process, then exit (for small machines and tests)
  check <case label>      print the zero-row check summary of a case
  merge-reports <case> <keep> <ids>   make one report of pieces that were taken for several reports
  retally <case|all>      read again (from stored text; no model) the seizure list, the people, the places / banks / offices, what each supplied paper bears itself; tally afresh
  remove-pages <book> <pages> <reason> [--dry-run]   take stray pages out of an uploaded file for good (D-41):
                          new PDF, later pages move up, rule stages and search index redone; no model call
  verify-files            re-hash every stored original and compare with the SHA-256 in the database
  verify-audit            recompute the audit log's hash chain
  openapi <file>          write the OpenAPI description of the API
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from app.config import get_settings


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "migrate":
        from alembic.config import Config

        from alembic import command

        root = Path(__file__).resolve().parents[1]
        cfg = Config(str(root / "alembic.ini"))
        cfg.set_main_option("script_location", str(root / "alembic"))
        command.upgrade(cfg, "head")
        return 0
    if cmd == "openapi":
        from app.main import app

        Path(argv[2]).write_text(json.dumps(app.openapi(), indent=1), encoding="utf-8")
        return 0

    from app.core import security, storage
    from app.db.session import one, rows, scalar, unit_of_work

    if cmd == "create-admin":
        s = get_settings()
        if not s.bootstrap_admin_username or not s.bootstrap_admin_password:
            print("Set ALIP_BOOTSTRAP_ADMIN_USERNAME and ALIP_BOOTSTRAP_ADMIN_PASSWORD first.")
            return 2
        with unit_of_work("system:cli") as conn:
            if scalar(conn, "SELECT count(*) FROM app_user WHERE role = 'administrator'"):
                print("An administrator already exists; nothing was changed.")
                return 0
            security.create_user(conn, s.bootstrap_admin_username, "Administrator", "administrator", s.bootstrap_admin_password, "system:cli",
                                 must_change_password=s.bootstrap_admin_must_change)
        print(f"Administrator '{s.bootstrap_admin_username}' created. The password must be changed at first sign-in. "
              "Now remove ALIP_BOOTSTRAP_ADMIN_PASSWORD from the environment.")
        return 0
    if cmd == "setup-app-role":
        # The migrations run as the owner. The API and the worker connect as `alip_app`, which owns nothing: it cannot
        # ALTER a table or disable a trigger, and on audit_log it may only INSERT and SELECT (security review H2).
        import os
        import re

        password = os.environ.get("ALIP_APP_DB_PASSWORD", "")
        if not re.fullmatch(r"[A-Za-z0-9]{24,}", password):
            print("Set ALIP_APP_DB_PASSWORD to 24 or more letters and digits.")
            return 2
        with unit_of_work("system:cli") as conn:
            run = conn.exec_driver_sql
            if not scalar(conn, "SELECT 1 FROM pg_roles WHERE rolname = 'alip_app'"):
                run("CREATE ROLE alip_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE")
            run(f"ALTER ROLE alip_app PASSWORD '{password}'")       # checked above: letters and digits only
            run("GRANT USAGE ON SCHEMA alip, public TO alip_app")
            run("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA alip TO alip_app")
            run("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA alip TO alip_app")
            run("GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA alip TO alip_app")
            run("REVOKE UPDATE, DELETE, TRUNCATE ON alip.audit_log FROM alip_app")
            run("REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON alip.segment_code, alip.status_value FROM alip_app")
        print("role alip_app ready: no ownership; audit_log is INSERT and SELECT only")
        return 0
    if cmd == "run-jobs":
        from app.pipeline import runner

        for job_id, status in runner.run_pending():
            print(f"job {job_id}: {status}")
        return 0
    if cmd == "merge-reports":
        # python -m app.cli merge-reports <case id> <report id to keep> <report ids to merge, comma-separated>
        # Pieces of ONE report that were taken for several reports become one (services/review.merge_reports). The audit
        # log records it as done from the command line; the merged boundary is left for a person to confirm.
        from app.core.security import User
        from app.services import review
        from app.services.books import Refused

        try:
            case_id, keep = int(argv[2]), int(argv[3])
            others = [int(x) for x in argv[4].split(",") if x.strip()]
        except (IndexError, ValueError):
            print("Usage: python -m app.cli merge-reports <case id> <report id to keep> <report ids to merge, comma-separated>")
            return 2
        try:
            with unit_of_work("operator:cli") as conn:
                out = review.merge_reports(conn, User(0, "operator (command line)", "Operator", "administrator"), case_id, keep, others, confirm=False)
        except Refused as refused:
            print(f"Refused: {refused}")
            return 1
        print(json.dumps(out, default=str, indent=1))
        return 0
    if cmd == "retally":
        # After a change of the tally's rules (D-30): what each supplied paper bears ITSELF is read again from the page
        # texts already stored, the kinds of the seized articles are read again, and the tally is worked out afresh.
        # No page is read again by any engine and no model is called. A person's decisions are not touched.
        from app.pipeline import (
            s7b_heading_check,
            s9_seizure,
            s9c_people,
            s9d_entities,
            s10_handover,
            s10a_supplied_papers,
            s11_tally,
        )

        with unit_of_work("system:cli") as conn:
            wanted = argv[2] if len(argv) > 2 else ""
            cases = rows(conn, "SELECT id, label FROM court_case WHERE CAST(id AS text) = :w OR label = :w OR :w = 'all' ORDER BY id", {"w": wanted})
        if not cases:
            print("Usage: python -m app.cli retally <case number | case label | all>")
            return 2
        for found in cases:
            case_id = int(found["id"])
            with unit_of_work("system:cli") as conn:
                books = rows(conn, "SELECT id, file_name, kind FROM book WHERE case_id = :c ORDER BY id", {"c": case_id})
            # 5 December 2026: the seizure list read again from the stored pages (each article once, its fields read again,
            # arrest forms are no memo), then the people of the case grouped. Rules only.
            for b in books:
                if b["kind"] != "chargesheet":
                    continue
                try:
                    with unit_of_work("system:seizure") as conn:
                        stats = s9_seizure.run(conn, b["id"]).stats
                    print(f"case {case_id} book {b['id']} ({b['file_name']}): seizure list {json.dumps(stats, default=str)}")
                except Exception as exc:
                    print(f"case {case_id} book {b['id']} ({b['file_name']}): seizure list NOT read again: {type(exc).__name__}: {str(exc)[:300]}")
            for b in books:                                       # a page's own heading beats a machine's label (D-40)
                if b["kind"] != "chargesheet":
                    continue
                with unit_of_work("system:heading_check") as conn:
                    print(f"case {case_id} book {b['id']} ({b['file_name']}): headings {json.dumps(s7b_heading_check.run(conn, b['id']).stats, default=str)}")
            with unit_of_work("system:people") as conn:
                print(f"case {case_id}: people {json.dumps(s9c_people.run(conn, case_id).stats, default=str)}")
            # 6 December 2026 (D-37): the places, banks, police stations, courts, offices and companies of the case grouped,
            # each row linked to its corrected name; the words as written stay. Rules only.
            with unit_of_work("system:entities") as conn:
                print(f"case {case_id}: places, banks and organisations {json.dumps(s9d_entities.run(conn, case_id).stats, default=str)}")
            for b in books:                                       # an additional-documents file divided into whole papers (D-39)
                if b["kind"] != "supplementary":
                    continue
                try:
                    with unit_of_work("system:supplied_papers") as conn:
                        stats = s10a_supplied_papers.run(conn, b["id"]).stats
                    print(f"case {case_id} book {b['id']} ({b['file_name']}): papers {json.dumps(stats, default=str)}")
                except Exception as exc:
                    print(f"case {case_id} book {b['id']} ({b['file_name']}): NOT divided again: {type(exc).__name__}: {str(exc)[:300]}")
            for b in books:
                try:                                              # one file that cannot be changed (finished and frozen) does not stop the others
                    with unit_of_work("system:handover") as conn:
                        stats = s10_handover.run(conn, b["id"]).stats
                    print(f"case {case_id} book {b['id']} ({b['file_name']}): supplied papers {json.dumps(stats, default=str)}")
                except Exception as exc:
                    print(f"case {case_id} book {b['id']} ({b['file_name']}): NOT read again: {type(exc).__name__}: {str(exc)[:300]}")
            with unit_of_work("system:seizure") as conn:
                print(f"case {case_id}: kinds of seized articles changed: {s9_seizure.refresh_kinds(conn, case_id)}")
            with unit_of_work("system:tally") as conn:
                print(f"case {case_id}: tally {json.dumps(s11_tally.run(conn, case_id).stats, default=str)}")
            from app.pipeline import s4b_index_tally, s8b_llm, s12b_doubts

            with unit_of_work("system:index_tally") as conn:      # the police index against the pages, by rules only
                print(f"case {case_id}: index {json.dumps(s4b_index_tally.run(conn, case_id).stats, default=str)}")
            for b in books:                                       # where the machine is not sure about a label (D-31); rules only
                with unit_of_work("system:llm") as conn:          # no call is made: only a failure notice that is no longer true goes
                    s8b_llm.clear_settled_failures(conn, b["id"])
                with unit_of_work("system:doubts") as conn:
                    print(f"case {case_id} book {b['id']}: doubts {json.dumps(s12b_doubts.run(conn, b['id']).stats, default=str)}")
        return 0
    if cmd == "check":
        from app.pipeline import s12_checks

        with unit_of_work("system:cli") as conn:
            case = one(conn, "SELECT id FROM court_case WHERE label = :l", {"l": argv[2]})
            if case is None:
                print("No such case.")
                return 2
            summary = s12_checks.case_summary(conn, case["id"])
        for c in summary:
            print(f"{c['check']:38} {c['rows_found']:>6}")
        return 0 if all(c["rows_found"] == 0 for c in summary) else 1
    if cmd == "remove-pages":
        # 6 December 2026 (D-41): a page that does not belong in an uploaded file (a loose slip scanned into a register)
        # is taken out for good: the PDF without it, every later page one up, the rule stages and the search index redone.
        from app.core.security import User
        from app.rag import chunking
        from app.services import page_removal
        from app.services.books import Refused

        dry = "--dry-run" in argv
        args = [a for a in argv[2:] if a != "--dry-run"]
        try:
            book_id, pages, reason = int(args[0]), [int(x) for x in args[1].split(",") if x.strip()], " ".join(args[2:])
        except (IndexError, ValueError):
            print("Usage: python -m app.cli remove-pages <book id> <file pages, comma-separated> <reason> [--dry-run]")
            return 2
        operator = User(0, "operator (command line)", "Operator", "administrator")

        class _DryRun(Exception):
            pass

        plan = None
        try:
            with unit_of_work("operator:remove-pages") as conn:
                book = one(conn, "SELECT * FROM book WHERE id = :b", {"b": book_id})
                if book is None:
                    print(f"No file {book_id}.")
                    return 1
                plan = page_removal.remove_pages(conn, operator, book, pages, reason)
                print(json.dumps(plan.result, default=str, indent=1, ensure_ascii=False))
                if dry:
                    raise _DryRun
        except _DryRun:
            if plan is not None:
                page_removal.abandon(plan)
            print("DRY RUN: rolled back, no file touched.")
            return 0
        except Refused as refused:
            print(f"Refused: {refused}")
            return 1
        assert plan is not None
        page_removal.finish(plan)
        print(f"file {book_id}: new PDF {plan.new_pdf.name} in place, page images renumbered")
        rc = main([argv[0], "retally", str(plan.case_id)])
        with unit_of_work("system:chunks") as conn:
            print(f"file {book_id}: search index {json.dumps(chunking.build_book(conn, book_id).stats, default=str)}")
        return rc
    if cmd == "verify-files":
        bad = 0
        with unit_of_work("system:cli") as conn:
            books = rows(conn, "SELECT id, case_id, sha256, file_name FROM book ORDER BY id")
        for b in books:
            path = storage.original_path(b["case_id"], b["sha256"])
            ok = path.exists() and storage.verify_original(path, b["sha256"])
            bad += not ok
            print(f"book {b['id']:>5}  {'unchanged' if ok else 'MISSING OR CHANGED'}  {b['sha256'][:16]}…")
        print(f"{len(books)} books checked, {bad} problem(s).")
        return 1 if bad else 0
    if cmd == "mcp-token":
        # A token for the /mcp connector (D-38), for a tool that cannot run the sign-in flow (Claude Code with --header,
        # a script). Shown once; only its hash is kept. It reads as that user, from that user's cases only.
        from app.connector import oauth

        if len(argv) < 3:
            print("Usage: python -m app.cli mcp-token <user name> [days, default 90]")
            return 2
        days = int(argv[3]) if len(argv) > 3 and argv[3].isdigit() else 90
        print(oauth.make_token(argv[2], days))
        return 0
    if cmd == "verify-audit":
        with unit_of_work("system:cli") as conn:
            broken = rows(conn, "SELECT id FROM check_audit_chain_broken ORDER BY id LIMIT 50")
            total = scalar(conn, "SELECT count(*) FROM audit_log")
        print(f"{total} audit rows; chain {'intact' if not broken else 'BROKEN at ids ' + str([b['id'] for b in broken])}")
        return 1 if broken else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
