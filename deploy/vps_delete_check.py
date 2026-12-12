"""Check the delete functions on a DEPLOYED ALIP v3, using only the synthetic smoke-test cases.

    set ALIP_SMOKE_URL=...  set ALIP_SMOKE_USER=...  set ALIP_SMOKE_PASSWORD=...
    python deploy/vps_delete_check.py

For every case whose label starts with "SYNTHETIC SMOKE TEST": in the first one it deletes the supplementary
PDF, shows that the register falls back to the bundle, shows that the charge sheet cannot be deleted by a wrong
name; then it deletes each such case whole. It never touches a case with any other label.
"""

from __future__ import annotations

import os
import sys
import time

import httpx

URL = os.environ.get("ALIP_SMOKE_URL", "https://187.126.118.17:8300").rstrip("/") + "/api/v1"


def main() -> int:
    http = httpx.Client(verify=False, timeout=120)   # noqa: S501  self-signed certificate on the test address
    r = http.post(f"{URL}/auth/login", json={"username": os.environ["ALIP_SMOKE_USER"], "password": os.environ["ALIP_SMOKE_PASSWORD"]})
    r.raise_for_status()
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    cases = [c for c in http.get(f"{URL}/cases").json() if c["label"].startswith("SYNTHETIC SMOKE TEST")]
    print("synthetic cases found:", [(c["id"], c["label"], c["books"]) for c in cases])
    first = True
    for c in cases:
        detail = http.get(f"{URL}/cases/{c['id']}").json()
        supp = [b for b in detail["books"] if b["kind"] == "supplementary"]
        main_books = [b for b in detail["books"] if b["kind"] == "chargesheet"]
        if first and supp and main_books:
            first = False
            def reg() -> list:
                return [(x["item_no"], x["supply_position"], x["where_found"]) for x in http.get(f"{URL}/cases/{c['id']}/register").json()["items"]]
            print("register before:", reg())
            bad = http.post(f"{URL}/books/{main_books[0]['id']}/delete", headers=h, json={"confirm": "not the name"})
            print("delete with a wrong name:", bad.status_code, bad.json()["detail"])
            blocked = http.post(f"{URL}/books/{main_books[0]['id']}/delete", headers=h, json={"confirm": main_books[0]["file_name"]})
            print("delete the charge sheet while a supplementary upload is filed for it:", blocked.status_code, blocked.json()["detail"][:150])
            ok = http.post(f"{URL}/books/{supp[0]['id']}/delete", headers=h, json={"confirm": supp[0]["file_name"]})
            print("delete the supplementary PDF:", ok.status_code, ok.json())
            for _ in range(30):                                   # the tally of the case is queued again
                jobs = http.get(f"{URL}/cases/{c['id']}/jobs").json()
                if not any(j["status"] in ("queued", "running") for j in jobs):
                    break
                time.sleep(2)
            print("register after:", reg())
            print("files now:", [(b["kind"], b["file_name"]) for b in http.get(f"{URL}/cases/{c['id']}").json()["books"]])
        out = http.post(f"{URL}/cases/{c['id']}/delete", headers=h, json={"confirm": c["label"]})
        print(f"delete case {c['id']}:", out.status_code, {k: v for k, v in out.json().items() if k != "rows_removed"},
              "rows removed:", sum(out.json().get("rows_removed", {}).values()))
        print("  opening it now:", http.get(f"{URL}/cases/{c['id']}").status_code)
    print("cases left:", [(c["id"], c["label"]) for c in http.get(f"{URL}/cases").json()])
    print("audit chain:", http.get(f"{URL}/admin/audit/verify").json())
    return 0


if __name__ == "__main__":
    sys.exit(main())
