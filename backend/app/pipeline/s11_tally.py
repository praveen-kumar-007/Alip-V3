"""Stage 11: the tally (architecture chapter 17; prompts Step 17).

One tally line per seized item says whether it was supplied; tally_reference says WHERE (there can be two
places). The order of power is fixed: exact rules decide, similarity only proposes, a person confirms.

THE DOCUMENT ITSELF (decision D-30, 2 December 2026). An article is tallied only against the paper that IS that
article. A place where its number is merely written (a bank's letter that quotes the cheque, a statement or a
fund-flow chart that lists it) is not the cheque: such a place is neither counted nor shown. A supplied paper
therefore carries only the numbers it bears as its OWN (app.domain.own, stored by stage 10), and every match says
field by field what agreed: the number, the date, the amount, and for a contract note the values written on it
(face value, principal amount, accrued interest, settlement amount).

Four passes, tried in order for every seized item that is open:
  1  its own number     the paper is of the article's kind and bears the article's number as its own       MATCHED
                        ... but the date, the amount, the security or the period written on the two differ   PROBABLE
  2  same kind, same date AND same amount (all three written on both sides; the kind is named)             MATCHED
     proposals:         same bank and same period (D-27); same date and the same name on both               PROBABLE
  3  physical objects   same serial, or the same label text                                                MATCHED
                        a label that is nearly the same                                                     PROBABLE
                        make or capacity alone NEVER match two objects (section 16.7)
  4  semantic similarity of the two descriptions, only with a model that understands meaning, only         PROBABLE only
     between papers of one kind, and never against a number or a date the article states

A paper that bears ANOTHER number of the article's sort is another paper, whatever else agrees: it is proposed by
no pass.

Where the tally looks: the charge sheet bundle first, then every supplementary book, oldest first. Every
hit is a row of tally_reference. An item found in both places is NOT an error and is counted ONCE: the
database allows one tally line per seized item, and there is no DUPLICATE status.

What is decided again on every run: everything the MACHINE concluded and no person confirmed. Its matches and
proposals are worked out afresh from the papers as they are now read, so a match made under an earlier rule does
not outlive the rule. What is never touched: a line a person confirmed (it only GAINS a reference if new papers
hold the article again, exact passes only) and a pair a person rejected (never proposed again). A semantic hit can
become MATCHED only through a person (the database refuses it otherwise).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from rapidfuzz import fuzz
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from app.config import get_settings
from app.db.session import execute, one, rows, vector_literal
from app.domain.details import same_paper_reasons
from app.domain.identifiers import normalise_identifier
from app.domain.own import compatible, own_id_kinds, percents_in, proper_names_in
from app.domain.text import norm_for_compare, paper_text
from app.domain.values import find_dates, find_money
from app.pipeline.common import StageResult
from app.rag.embeddings import cosine, get_embedder

PHYSICAL = ("object", "vehicle")
RANK = {"MATCHED": 3, "PARTIAL": 2, "PROBABLE": 1}
MAX_PROPOSALS = 3
CHECK_PASS = 5               # the seizure item check by rules R1-R9 (app/pipeline/s13_seizure_check.py, D-44)
RARE_NAME_SHARE = 0.03       # a name in the head of more than 3 % of the papers does not tell one paper from another
HUB_ARTICLES = 3             # a paper the likeness pass proposes for more articles than this reads like everything: dropped
NUMBER_WORDS = {"cheque": "cheque no.", "contract_note": "contract no.", "account": "account / book no.", "resolution": "resolution no.",
                "serial": "serial no.", "other": "reference no."}
# the values of a contract note or deal confirmation shown beside a match, in the order a person reads them
FIELDS_SHOWN = ("scrip name", "face value", "rate", "principal amount", "accrued interest", "interest", "interest days", "settlement amount",
                "total consideration", "net amount", "brokerage", "contract date", "trade date", "value date", "settlement date")


def _load_supplied(conn: Connection, case_id: int) -> list[dict[str, Any]]:
    """The supplied papers of the case. Each carries ONLY the numbers it bears as its own (extra_fields.own, written by
    stage 10) and any number a person entered for it. A paper stage 10 has not read again since D-30 has no `own`: what
    a rule stored for it earlier was every number written anywhere in it, so those numbers are not used."""
    items = rows(conn, """
        SELECT hi.id, hi.item_kind, hi.copy_kind, hi.description, hi.pages, hi.item_date, hi.amount, hi.book_id, hi.page_start,
               coalesce(hi.extra_fields -> 'details', '{}'::jsonb) AS details, hi.extra_fields -> 'own' AS own,
               hi.page_end - hi.page_start + 1 AS page_count,
               hi.embedding::text AS embedding, e.mode, b.received_on,
               ph.label_text, ph.serial_no
        FROM handover_item hi JOIN handover_event e ON e.id = hi.event_id
        LEFT JOIN book b ON b.id = e.book_id
        LEFT JOIN item_physical ph ON ph.handover_item_id = hi.id
        WHERE e.case_id = :c
        ORDER BY (e.mode <> 'in_chargesheet_bundle'), b.received_on NULLS FIRST, hi.book_id, hi.page_start, hi.id""", {"c": case_id})
    ids = rows(conn, """SELECT d.handover_item_id, d.id_kind, d.value_norm, d.value_as_written FROM doc_identifier d
                        JOIN handover_item hi ON hi.id = d.handover_item_id JOIN handover_event e ON e.id = hi.event_id
                        WHERE e.case_id = :c AND d.created_by NOT LIKE 'rule:%'""", {"c": case_id})
    by_person: dict[int, set[tuple[str, str]]] = {}
    for r in ids:
        by_person.setdefault(r["handover_item_id"], set()).add((r["id_kind"], r["value_norm"]))
    for it in items:
        own = it.get("own") or None
        it["own"] = own
        it["ids"] = by_person.get(it["id"], set()) | {(n["kind"], n["norm"]) for n in (own or {}).get("numbers", [])}
        it["vec"] = _parse_vec(it.pop("embedding"))
    # A name tells one paper from another only if few papers carry it. The firm at the centre of a case stands in the
    # head of most of its papers ("Home Trade" on the first real file): sharing it says nothing. A name is kept as
    # telling when it stands in the head of at most RARE_NAME_SHARE of the papers (and never fewer than 3 allowed).
    heads = {it["id"]: set((_page_facts(it).get("head")) or []) for it in items}
    seen_in: dict[str, int] = {}
    for names in heads.values():
        for n in names:
            seen_in[n] = seen_in.get(n, 0) + 1
    limit = max(3, int(len(items) * RARE_NAME_SHARE))
    for it in items:
        it["rare_names"] = {n for n in heads[it["id"]] if seen_in[n] <= limit}
    return items


def _parse_vec(text: str | None) -> list[float] | None:
    return [float(x) for x in text.strip("[]").split(",")] if text else None


# --------------------------------------------------------------------------- what each side states (pure)
def _day(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{d}.{m}.{y}"


def _rupees(value: Decimal) -> str:
    """15148000000 paise-free -> '15,14,80,000' (Indian grouping); paise are shown only when there are any."""
    whole, _, paise = f"{value:.2f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "Rs. " + ",".join([*groups, tail]) + ("" if paise == "00" else f".{paise}")


def _wanted(seized: dict[str, Any]) -> dict[str, Any]:
    """What a line of a seizure memo states about its article: its own numbers (those of its kind), its date, its
    amount, the security it names, the names in it. The two dates of a period ("from ... to ...") are the period a
    statement covers, not the date of a paper, so they are compared as a period and not as dates."""
    kind = seized["item_kind"]
    sorts = own_id_kinds(kind)
    if kind == "other":                                           # a line in words the keyword list does not know still names its number
        sorts = frozenset({"other", "cheque", "contract_note", "resolution"})
    words = paper_text(seized.get("description") or "")
    details = seized.get("details") or {}
    period = {details.get("period_from"), details.get("period_to")} - {None}
    dates = {d.value.isoformat() for d in find_dates(words)} - period
    if not dates and isinstance(seized.get("item_date"), date) and seized["item_date"].isoformat() not in period:
        dates = {seized["item_date"].isoformat()}
    amounts = set(find_money(words))
    if seized.get("amount") is not None:
        amounts.add(Decimal(seized["amount"]).quantize(Decimal("0.01")))
    return {"kind": kind, "own_ids": {(k, v) for k, v in seized["ids"] if k in sorts}, "dates": dates, "amounts": amounts,
            "percents": percents_in(words), "names": proper_names_in(words), "details": details}


def _page_facts(h: dict[str, Any], number: tuple[str, str] | None = None) -> dict[str, Any]:
    """What is written on the page of a supplied paper that bears `number` (or on its first page). For a paper without
    stored page facts (a person's entry, a test) the date and amount of the item stand for its one page."""
    own = h.get("own") or {}
    pages = own.get("pages") or {}
    page = own.get("first")
    if number is not None:
        page = next((n["page"] for n in own.get("numbers", []) if (n["kind"], n["norm"]) == number), page)
    facts = pages.get(str(page))
    if facts is None:
        facts = {"dates": [h["item_date"].isoformat()] if isinstance(h.get("item_date"), date) else [], "few_dates": True,
                 "amounts": [str(Decimal(h["amount"]).quantize(Decimal("0.01")))] if h.get("amount") is not None else [], "few_amounts": True,
                 "fields": {}, "percents": [], "head": sorted(proper_names_in(h.get("description") or ""))}
    return {**facts, "page": page}


def _bears(h: dict[str, Any], number: tuple[str, str]) -> bool:
    """Is `number` the paper's OWN? Yes when stage 10 read it as such; for a number a person entered, when the paper is
    of the kind that the number names (a cheque number entered for a letter is still only quoted by the letter)."""
    own = h.get("own") or {}
    return any((n["kind"], n["norm"]) == number for n in own.get("numbers", [])) or number[0] in own_id_kinds(h["item_kind"])


def _written(h: dict[str, Any], number: tuple[str, str]) -> str:
    own = h.get("own") or {}
    as_written = next((n["written"] for n in own.get("numbers", []) if (n["kind"], n["norm"]) == number), None)
    return f"{NUMBER_WORDS.get(number[0], number[0])} {as_written or number[1].split(':', 1)[-1]}"


def _compare(want: dict[str, Any], facts: dict[str, Any], h: dict[str, Any]) -> tuple[list[str], list[str]]:
    """(what agrees, what differs) between a memo's line and one page of a paper, for the things BOTH state. A page
    that carries a whole table of dates or amounts bears none of them as its own, so nothing is said to differ on it."""
    agree: list[str] = []
    differ: list[str] = []
    have_dates = set(facts.get("dates") or [])
    if want["dates"] and have_dates:
        both = sorted(want["dates"] & have_dates)
        if both:
            agree.append(f"date {_day(both[0])} agrees")
        elif facts.get("few_dates", True):
            differ.append(f"the date differs (memo: {', '.join(_day(d) for d in sorted(want['dates'])[:2])}; "
                          f"paper: {', '.join(_day(d) for d in sorted(have_dates)[:3])})")
    have_amounts = {Decimal(a) for a in facts.get("amounts") or []}
    if want["amounts"] and have_amounts:
        both_a = sorted(want["amounts"] & have_amounts)
        if both_a:
            agree.append(f"amount {_rupees(both_a[-1])} agrees")
        elif facts.get("few_amounts", True):
            differ.append(f"the amount differs (memo: {', '.join(_rupees(a) for a in sorted(want['amounts'])[-2:])}; "
                          f"paper: {', '.join(_rupees(a) for a in sorted(have_amounts)[-3:])})")
    have_pc = set(facts.get("percents") or [])
    if want["percents"] and have_pc:
        both_p = sorted(want["percents"] & have_pc)
        if both_p:
            agree.append(f"security {both_p[0]}% agrees")
        else:
            differ.append(f"the security differs (memo: {', '.join(sorted(want['percents']))}%; paper: {', '.join(sorted(have_pc)[:3])}%)")
    mine, theirs = want["details"], h.get("details") or {}
    if mine.get("period_from") and theirs.get("period_from"):
        if (mine["period_from"], mine.get("period_to")) == (theirs["period_from"], theirs.get("period_to")):
            agree.append(f"period agrees ({mine.get('period_as_written')})")
        else:
            differ.append(f"the period differs (memo: {mine.get('period_as_written')}; paper: {theirs.get('period_as_written')})")
    return agree, differ


def _one_figure_apart(want: dict[str, Any], h: dict[str, Any]) -> dict[str, Any] | None:
    """A paper of the article's kind whose own number differs from the article's in ONE figure, while the date and the
    amount written on the two agree: most likely one of the two numbers was misread or mistyped. It is put to a person
    with both numbers; it is never counted by the machine."""
    for k, v in sorted(want["own_ids"]):
        for hk, hv in sorted(h["ids"]):
            if hk != k or len(hv) != len(v) or len(v) < 4 or sum(a != b for a, b in zip(v, hv, strict=True)) != 1 or not _bears(h, (hk, hv)):
                continue
            facts = _page_facts(h, (hk, hv))
            agree, differ = _compare(want, facts, h)
            if len(agree) >= 2 and not differ:
                return _hit(h, 1, "PROBABLE", f"the paper bears {_written(h, (hk, hv))}; the memo writes {NUMBER_WORDS.get(k, k)} {v}: ONE figure differs, "
                                              f"and {'; '.join(agree)}. One of the two numbers may be misread. Open both pages")
    return None


def _on_the_paper(facts: dict[str, Any]) -> str:
    fields = facts.get("fields") or {}
    shown = [f"{label} {fields[label]}" for label in FIELDS_SHOWN if label in fields][:7]
    return ("on the paper: " + "; ".join(shown)) if shown else ""


def _hit(h: dict[str, Any], pass_no: int, result: str, why: str, ids: set[tuple[str, str]] | None = None, similarity: float | None = None) -> dict[str, Any]:
    return {"item": h, "pass_no": pass_no, "result": result, "similarity": similarity, "matched_on": why, "ids": ids or set()}


def match_item(seized: dict[str, Any], supplied: list[dict[str, Any]], excluded: set[int], threshold: float | None) -> list[dict[str, Any]]:
    """The hits for one seized item, in the order the supplied items were given (bundle first). Pure.
    `threshold` None switches the likeness pass off (no model that understands meaning is in use)."""
    want = _wanted(seized)
    kind = want["kind"]
    candidates = []
    misread: list[dict[str, Any]] = []
    for h in supplied:
        if h["id"] in excluded:
            continue
        # A paper that bears, as its own, ANOTHER number of the sort the article is named by is another paper, whatever
        # else agrees (two cheques of one day for one amount). It takes no part in any pass.
        sorts_both = {k for k, _ in want["own_ids"]} & {k for k, _ in h["ids"]}
        if sorts_both and not (want["own_ids"] & h["ids"]):
            near = _one_figure_apart(want, h)
            if near:
                misread.append(near)
            continue
        candidates.append(h)
    hits: list[dict[str, Any]] = []
    # pass 1: the paper itself, by its own number
    for h in candidates:
        if not compatible(kind, h["item_kind"]) and not any(_page_facts(h, n).get("kind") == kind for n in want["own_ids"] & h["ids"]):
            continue                                              # a thing of another kind is not the article, whatever it carries
        mine = sorted(n for n in want["own_ids"] & h["ids"] if _bears(h, n))
        if not mine:
            continue
        if all(k == "serial" for k, _ in mine) and not (h["item_kind"] in PHYSICAL and kind in PHYSICAL):
            continue                                              # a serial number names an OBJECT; a paper is never that object
        facts = _page_facts(h, mine[0])
        agree, differ = _compare(want, facts, h)
        number = ", ".join(_written(h, n) for n in mine)
        where = f" (file p. {facts['page']})" if facts.get("page") and facts["page"] != h.get("page_start") else ""
        if differ:
            hits.append(_hit(h, 1, "PROBABLE", f"the paper{where} bears {number} as its own number, BUT " + "; ".join(differ) + ". Open both pages"))
        else:
            parts = [f"the paper itself{where}: it bears {number} as its own number", *agree, _on_the_paper(facts)]
            hits.append(_hit(h, 1, "MATCHED", "; ".join(p for p in parts if p), set(mine)))
    if hits:
        return hits
    if misread:
        return misread[:MAX_PROPOSALS]
    # pass 2: same kind, date and amount (all three written on both sides). A PROPOSAL, not a match (D-30): on the first
    # real file a note-sheet "purchase from Syndicate ... 9.39% (2011) of Rs. 15 crore, dt. 25.1.02" met another firm's
    # confirmation of the same day for Rs. 15 crore of another security. Round amounts on one day are common, so a
    # person decides; and where both name a security and the two differ, it is not proposed at all.
    if want["dates"] and want["amounts"]:
        for h in candidates:
            facts = _page_facts(h)
            if not (facts.get("few_dates", True) and facts.get("few_amounts", True)):
                continue                                          # a table of dates and amounts holds every date and many amounts
            same_d = sorted(want["dates"] & set(facts.get("dates") or []))
            same_a = sorted(want["amounts"] & {Decimal(a) for a in facts.get("amounts") or []})
            if h["item_kind"] == kind and same_d and same_a and not _compare(want, facts, h)[1]:
                why = f"same kind ({kind.replace('_', ' ')}), date {_day(same_d[0])} and amount {_rupees(same_a[-1])} on both"
                extra = _on_the_paper(facts)
                hits.append(_hit(h, 2, "PROBABLE", why + (f"; {extra}" if extra else "")))
    if hits:
        return hits[:MAX_PROPOSALS]
    # pass 2 (proposals only). A line without any number can still state its bank and the period it covers: a paper of
    # a kind it can be, that states the same bank AND the same period, is PROPOSED with the reasons (D-27). And a line
    # that gives a date and a name ("Contract letter entered into with Indramani, 25.01.2002"): a paper that bears that
    # date and that name in its head is proposed. Never a match by itself; a person opens both pages.
    proposals: list[tuple[int, dict[str, Any]]] = []
    for h in candidates:
        if not compatible(kind, h["item_kind"]):
            continue
        reasons = same_paper_reasons(want["details"], h.get("details") or {}, h.get("page_count"))
        if reasons:
            proposals.append((len(reasons) + 1, _hit(h, 2, "PROBABLE", "stated on both: " + ", ".join(reasons))))
            continue
        if want["own_ids"]:
            continue                                              # an article named by a number is looked for by that number only
        facts = _page_facts(h)
        same_d = sorted(want["dates"] & set(facts.get("dates") or [])) if facts.get("few_dates", True) else []
        names = sorted(want["names"] & set(h["rare_names"] if "rare_names" in h else facts.get("head") or []))
        if same_d and names and not _compare(want, facts, h)[1]:
            proposals.append((len(names), _hit(h, 2, "PROBABLE", f"same date ({_day(same_d[0])}) and the same name on both: {', '.join(names[:4])}")))
    if proposals:
        proposals.sort(key=lambda p: -p[0])                       # stable: among equals the first place looked in
        return [hit for _, hit in proposals[:MAX_PROPOSALS]]
    # pass 3: physical objects, on serial and label text only
    if seized["item_kind"] in PHYSICAL:
        for h in candidates:
            if h["item_kind"] not in PHYSICAL:
                continue
            s_serial, h_serial = normalise_identifier(seized.get("serial_no") or ""), normalise_identifier(h.get("serial_no") or "")
            s_label, h_label = norm_for_compare(seized.get("label_text") or ""), norm_for_compare(h.get("label_text") or "")
            if s_serial and h_serial and s_serial != h_serial:
                continue                                          # two different serials are two different objects
            if s_serial and s_serial == h_serial:
                hits.append({"item": h, "pass_no": 3, "result": "MATCHED", "similarity": None, "matched_on": f"same serial number {seized['serial_no']}", "ids": set()})
            elif s_label and s_label == h_label:
                hits.append({"item": h, "pass_no": 3, "result": "MATCHED", "similarity": None, "matched_on": f"same label text “{seized['label_text']}”", "ids": set()})
            elif s_label and h_label and fuzz.ratio(s_label, h_label) >= 85:
                hits.append({"item": h, "pass_no": 3, "result": "PROBABLE", "similarity": round(fuzz.ratio(s_label, h_label) / 100, 2),
                             "matched_on": f"label text nearly the same: “{seized['label_text']}” / “{h['label_text']}”", "ids": set()})
    if hits:
        return hits
    # pass 4: semantic similarity; may only PROPOSE, and only where nothing written speaks against it: a paper of a kind
    # the article can be, and, when the article gives a date, a paper that bears that date. An article that is named by
    # a number is looked for by that number only: a paper that merely reads like it is not proposed.
    if seized.get("vec") and threshold is not None and not want["own_ids"]:
        scored = []
        for h in candidates:
            if not h["vec"] or not compatible(kind, h["item_kind"]):
                continue
            facts = _page_facts(h)
            if want["dates"] and facts.get("dates") and facts.get("few_dates", True) and not (want["dates"] & set(facts["dates"])):
                continue
            scored.append((cosine(seized["vec"], h["vec"]), h))
        for score, h in sorted(scored, key=lambda x: -x[0])[:1]:  # the one paper that reads most like it, never a list of look-alikes
            if score >= threshold:
                hits.append(_hit(h, 4, "PROBABLE", "the two descriptions read alike (a machine's likeness, not a rule)", similarity=round(score, 2)))
    return hits


def run(conn: Connection, case_id: int) -> StageResult:
    s = get_settings()
    embedder = get_embedder()
    supplied = _load_supplied(conn, case_id)
    by_id = {h["id"]: h for h in supplied}
    seized_all = rows(conn, """
        SELECT si.id, si.item_kind, si.description, si.item_date, si.amount, si.embedding::text AS embedding, si.details,
               ph.label_text, ph.serial_no, t.id AS tally_id, t.status, t.confirmed_by, t.handover_item_id, t.missing_pages
        FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id
        LEFT JOIN item_physical ph ON ph.seized_item_id = si.id
        LEFT JOIN tally t ON t.seized_item_id = si.id
        WHERE sz.case_id = :c AND si.is_not_specified = false ORDER BY si.id""", {"c": case_id})
    ids = rows(conn, """SELECT d.seized_item_id, d.id_kind, d.value_norm, d.value_as_written FROM doc_identifier d
                        JOIN seized_item si ON si.id = d.seized_item_id JOIN seizure sz ON sz.id = si.seizure_id
                        WHERE sz.case_id = :c""", {"c": case_id})
    seized_ids: dict[int, set[tuple[str, str]]] = {}
    written: dict[tuple[int, str, str], str] = {}
    for r in ids:
        seized_ids.setdefault(r["seized_item_id"], set()).add((r["id_kind"], r["value_norm"]))
        written[(r["seized_item_id"], r["id_kind"], r["value_norm"])] = r["value_as_written"]
    # Everything the MACHINE concluded and no person confirmed is worked out afresh on every run (D-30): its matches as
    # well as its proposals. A match rests on how the papers were read when it was made; when a paper is read again (a
    # letter that quotes a cheque is no longer taken for the cheque) the match must not outlive the reading. So the
    # machine's references of every unconfirmed line go here and are found again below, or not. A line a person
    # confirmed keeps its references, and a pair a person rejected stays rejected.
    # A finding of the document check by rules R1-R9 (pass 5, D-44) rests on a model's reading verified by exact rules, not
    # on the passes below: it is kept like a person's decision, and only the check itself works it out again.
    refs = rows(conn, """SELECT tr.tally_id, tr.handover_item_id, tr.result, tr.matched_on, tr.pass_no, t.confirmed_by FROM tally_reference tr
                         JOIN tally t ON t.id = tr.tally_id
                         JOIN seized_item si ON si.id = t.seized_item_id JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c""", {"c": case_id})
    refs_before: dict[int, set[tuple[int, str | None, str | None]]] = {}
    refs_by_tally: dict[int, list[dict[str, Any]]] = {}
    for r in refs:
        refs_before.setdefault(r["tally_id"], set()).add((r["handover_item_id"], r["result"], r["matched_on"]))
        if r["confirmed_by"] is not None or r["result"] == "REJECTED" or r["pass_no"] == CHECK_PASS:
            refs_by_tally.setdefault(r["tally_id"], []).append(r)
    execute(conn, """DELETE FROM tally_reference tr USING tally t, seized_item si, seizure sz
                     WHERE tr.tally_id = t.id AND t.seized_item_id = si.id AND si.seizure_id = sz.id AND sz.case_id = :c
                       AND t.confirmed_by IS NULL AND tr.result IS DISTINCT FROM 'REJECTED' AND tr.pass_no IS DISTINCT FROM 5""", {"c": case_id})

    open_status = ("NOT_SUPPLIED", "PARTIAL", "PROBABLE", "REJECTED")
    queue_before = [it["id"] for it in seized_all if it["tally_id"] is None or it["status"] in open_status]
    checked_again = len([it for it in seized_all if it["tally_id"] is not None and it["confirmed_by"] is None and it["status"] not in open_status])
    # The likeness pass needs a model that understands meaning. The development stand-in only counts shared letters:
    # what it calls alike is not, so with it the pass is off and the stage says so.
    threshold = s.probable_threshold if embedder.semantic else None
    touched, gained = [], 0
    for it in seized_all:
        it["ids"] = seized_ids.get(it["id"], set())
        vec = _parse_vec(it.pop("embedding"))
        # The likeness is measured on the PAPER's words: a typist's bracketed note inside an item line ("[the number 26 is
        # struck out]") is not part of the article (D-23). The stored description itself is never changed.
        words = paper_text(it["description"])
        if vec is None or words != it["description"]:
            vec = embedder.embed(words or it["description"])
            execute(conn, "UPDATE seized_item SET embedding = CAST(:v AS vector) WHERE id = :id", {"v": vector_literal(vec), "id": it["id"]})
        it["vec"] = vec
        existing = refs_by_tally.get(it["tally_id"] or -1, [])
        rejected = {r["handover_item_id"] for r in existing if r["result"] == "REJECTED"}
        kept = [r for r in existing if r["result"] != "REJECTED"]
        it["hits"] = match_item(it, supplied, rejected | {r["handover_item_id"] for r in kept}, threshold)
    # A paper that the likeness pass proposes for many different articles reads like everything (a page of letterhead and
    # typist's notes): it is the paper of none of them on that showing, and those proposals are dropped.
    proposed_for: dict[int, int] = {}
    for it in seized_all:
        for h in it["hits"]:
            if h["pass_no"] == 4:
                proposed_for[h["item"]["id"]] = proposed_for.get(h["item"]["id"], 0) + 1
    hubs = {hid for hid, n in proposed_for.items() if n > HUB_ARTICLES}
    for it in seized_all:
        existing = refs_by_tally.get(it["tally_id"] or -1, [])
        kept = [r for r in existing if r["result"] != "REJECTED"]
        is_open = it["confirmed_by"] is None or it["id"] in queue_before
        own_ids = _wanted(it)["own_ids"]                          # the numbers the article is NAMED by (a cheque's cheque number)

        hits = [h for h in it["hits"] if not (h["pass_no"] == 4 and h["item"]["id"] in hubs)]
        if not is_open:
            # already supplied: never re-decided; it may only GAIN an exact reference (found again)
            for h in [h for h in hits if h["result"] == "MATCHED" and h["pass_no"] <= 3]:
                _add_reference(conn, it["tally_id"], h)
                gained += 1
            continue
        if kept and all(r["result"] in ("MATCHED", "PARTIAL") for r in kept):
            hits = [h for h in hits if h["pass_no"] <= 3]        # exact evidence exists: similarity adds nothing
        # --- decide the line from everything known: references kept from before + the new hits
        results = [r["result"] or "MATCHED" for r in kept] + [h["result"] for h in hits]
        best = max(results, key=lambda r: RANK.get(r, 0)) if results else None
        status, missing = "NOT_SUPPLIED", None
        if best in ("MATCHED", "PARTIAL"):
            found = set().union(*(by_id[r["handover_item_id"]]["ids"] for r in kept if r["handover_item_id"] in by_id),
                                *(h["item"]["ids"] for h in hits if h["result"] == "MATCHED"))
            lacking = sorted(own_ids - found)
            prior_missing = it["missing_pages"] or ""
            if own_ids & found and lacking:
                # some of the item's numbers were found and some were not: partly supplied, and we say which
                status = "PARTIAL"
                missing = "not found: " + ", ".join(f"{k} {written.get((it['id'], k, v), v)}" for k, v in lacking)
            elif it["status"] == "PARTIAL" and not prior_missing.startswith("not found:"):
                # a person recorded what is missing (e.g. "5 of 9 contract notes"). More papers may have arrived,
                # but only a person can say the set is now complete: the line stays PARTIAL and gains references.
                status, missing = "PARTIAL", prior_missing
            else:
                status = "MATCHED"
        elif best == "PROBABLE":
            status = "PROBABLE"
        if status == "NOT_SUPPLIED" and it["status"] == "REJECTED":
            continue                                             # a person rejected the only proposal; nothing new was found
        lead = _lead(hits, kept, by_id, status)
        params = {"si": it["id"], "hi": lead["item_id"] if status != "NOT_SUPPLIED" else None, "st": status,
                  "pass_no": lead["pass_no"] if status != "NOT_SUPPLIED" else None, "sim": lead["similarity"] if status != "NOT_SUPPLIED" else None,
                  "missing": missing, "on": lead["matched_on"] if status != "NOT_SUPPLIED" else None,
                  "stext": it["description"], "htext": lead["text"] if status != "NOT_SUPPLIED" else None}
        if it["tally_id"] is None:
            row = one(conn, """INSERT INTO tally (seized_item_id, handover_item_id, status, pass_no, similarity, missing_pages,
                                                  matched_on, seized_text, supplied_text)
                               VALUES (:si, :hi, :st, :pass_no, :sim, :missing, :on, :stext, :htext) RETURNING id""", params)
            assert row is not None
            tally_id = row["id"]
            touched.append(it["id"])
        else:
            tally_id = it["tally_id"]
            changed = execute(conn, """
                UPDATE tally SET handover_item_id = :hi, status = :st, pass_no = :pass_no, similarity = :sim, missing_pages = :missing,
                                 matched_on = :on, seized_text = :stext, supplied_text = :htext,
                                 confirmed_by = CASE WHEN CAST(:st AS text) = status THEN confirmed_by ELSE NULL END
                WHERE id = :t AND (status IS DISTINCT FROM :st OR handover_item_id IS DISTINCT FROM :hi
                                   OR missing_pages IS DISTINCT FROM :missing OR matched_on IS DISTINCT FROM :on)""", {**params, "t": tally_id})
            now = {(r["handover_item_id"], r["result"], r["matched_on"]) for r in existing} \
                | {(h["item"]["id"], h["result"], h["matched_on"]) for h in hits}
            if changed or now != refs_before.get(tally_id, set()):
                touched.append(it["id"])
        for h in hits:
            _add_reference(conn, tally_id, h)
    unlisted = _refresh_unlisted(conn, case_id)
    m33 = suggest_m33_status(conn, case_id)
    queue_after = [r["seized_item_id"] for r in rows(conn, """
        SELECT q.seized_item_id FROM v_retally_queue q JOIN seized_item si ON si.id = q.seized_item_id
        JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c AND si.is_not_specified = false""", {"c": case_id})]
    return StageResult("tally", {"seized_items": len(seized_all), "supplied_items": len(supplied), "queue_before": len(queue_before),
                                 "queue_after": len(queue_after), "items_touched": len(touched),
                                 "closed_items_not_redecided": len([it for it in seized_all if it["confirmed_by"] is not None and it["id"] not in queue_before]),
                                 "machine_matches_checked_again": checked_again,
                                 "references_gained_by_closed_items": gained, "unlisted": unlisted, "m33_status_suggested": m33,
                                 "supplied_papers_not_read_again_since_D30": len([h for h in supplied if h["own"] is None]),
                                 "papers_dropped_as_read_alike_for_many_articles": len(hubs),
                                 "embedder": embedder.name, "likeness_pass": "on" if threshold is not None else "off: no model that understands meaning is in use",
                                 "probable_threshold": s.probable_threshold})


def suggest_m33_status(conn: Connection, case_id: int) -> list[dict[str, Any]]:
    """M33, the police handover of additional documents (D-26): its status for each report is worked out from the tally.

      PRESENT   every article of the report's seizure memos is found supplied (in the charge sheet or handed over later);
      PARTIAL   additional documents were handed over, and some articles are still not found;
      (nothing) articles are open and no additional documents have been uploaded: the cell is LEFT for a person, because
                the system never suggests MISSING by itself; the reconciliation screen states what is open.

    "Found supplied" counts exact matches and matches a person confirmed; a likeness nobody has confirmed is counted as
    still open and said so in the remark. A SUGGESTION: a status a person set or confirmed is never changed here."""
    later = one(conn, "SELECT count(*) AS n FROM handover_event WHERE case_id = :c AND mode <> 'in_chargesheet_bundle'", {"c": case_id})
    handovers = int(later["n"]) if later else 0
    out = []
    for cs in rows(conn, """SELECT cs.id, cs.label FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id
                            WHERE f.case_id = :c AND NOT cs.known_from_summary_only
                              AND EXISTS (SELECT 1 FROM charge_sheet_seizure x WHERE x.charge_sheet_id = cs.id) ORDER BY cs.id""", {"c": case_id}):
        n = one(conn, """SELECT count(*) AS listed, count(*) FILTER (WHERE t.status IN ('MATCHED', 'PARTIAL')) AS supplied,
                                count(*) FILTER (WHERE t.status = 'PROBABLE') AS probable
                         FROM seized_item si JOIN charge_sheet_seizure x ON x.seizure_id = si.seizure_id LEFT JOIN tally t ON t.seized_item_id = si.id
                         WHERE x.charge_sheet_id = :cs AND si.parent_item_id IS NULL AND NOT si.is_not_specified""", {"cs": cs["id"]})
        if not n or not n["listed"]:
            continue
        listed, supplied, probable = int(n["listed"]), int(n["supplied"]), int(n["probable"])
        open_ = listed - supplied
        likeness = f" ({probable} of them have a likely match waiting for a person to confirm)" if probable else ""
        if open_ == 0:
            status, note = "PRESENT", f"all {listed} seized articles are found supplied; {handovers} later handover(s)"
        elif handovers:
            status, note = "PARTIAL", f"{handovers} later handover(s); {supplied} of {listed} seized articles found supplied; {open_} not supplied{likeness}"
        else:
            # Nothing handed over yet and articles open. The system never suggests MISSING by itself (a standing rule: an
            # undecided cell is left for a person). The cell stays "to decide"; the reconciliation screen states the count.
            execute(conn, "DELETE FROM segment_status WHERE charge_sheet_id = :cs AND code = 'M33' AND confirmed_by IS NULL AND suggested_by = 'rule:m33_from_tally'",
                    {"cs": cs["id"]})
            out.append({"report": cs["label"], "status": None, "listed": listed, "supplied": supplied, "not_supplied": open_,
                        "note": "left for a person: no additional documents have been uploaded"})
            continue
        try:
            with conn.begin_nested():
                execute(conn, """INSERT INTO segment_status (charge_sheet_id, code, status, note, suggested_by) VALUES (:cs, 'M33', :st, :n, 'rule:m33_from_tally')
                                 ON CONFLICT (charge_sheet_id, code) DO UPDATE SET status = :st, note = :n, suggested_by = 'rule:m33_from_tally', updated_at = now()
                                 WHERE segment_status.confirmed_by IS NULL""", {"cs": cs["id"], "st": status, "n": note})
            out.append({"report": cs["label"], "status": status, "listed": listed, "supplied": supplied, "not_supplied": open_})
        except DBAPIError:
            continue                                               # the report's file is finished and frozen: a person reopens it first
    return out


def _lead(hits: list[dict[str, Any]], kept: list[dict[str, Any]], by_id: dict[int, dict[str, Any]], status: str) -> dict[str, Any]:
    """The reference shown on the tally line: the strongest, and among equals the first place looked in."""
    if hits:
        h = max(hits, key=lambda x: (RANK.get(x["result"], 0), -x["pass_no"]))
        if not kept or RANK.get(h["result"], 0) >= max(RANK.get(r["result"] or "MATCHED", 0) for r in kept):
            return {"item_id": h["item"]["id"], "pass_no": h["pass_no"], "similarity": h["similarity"],
                    "matched_on": h["matched_on"], "text": h["item"]["description"]}
    if kept:
        r = kept[0]
        item = by_id.get(r["handover_item_id"], {})
        if r.get("pass_no") == CHECK_PASS:                     # the document check's own finding keeps its pass and its proof
            return {"item_id": r["handover_item_id"], "pass_no": CHECK_PASS, "similarity": None, "matched_on": r["matched_on"], "text": item.get("description")}
        return {"item_id": r["handover_item_id"], "pass_no": None, "similarity": None, "matched_on": None, "text": item.get("description")}
    return {"item_id": None, "pass_no": None, "similarity": None, "matched_on": None, "text": None}


def _add_reference(conn: Connection, tally_id: int, hit: dict[str, Any]) -> None:
    execute(conn, """INSERT INTO tally_reference (tally_id, handover_item_id, pass_no, similarity, matched_on, result)
                     VALUES (:t, :h, :p, :s, :on, :r) ON CONFLICT (tally_id, handover_item_id) DO NOTHING""",
            {"t": tally_id, "h": hit["item"]["id"], "p": hit["pass_no"], "s": hit["similarity"], "on": hit["matched_on"], "r": hit["result"]})


def _refresh_unlisted(conn: Connection, case_id: int) -> int:
    """A supplied item that no seized item refers to is UNLISTED; it stops being so once something refers to it."""
    execute(conn, """
        DELETE FROM tally t USING handover_item hi, handover_event e
        WHERE t.status = 'UNLISTED' AND t.handover_item_id = hi.id AND hi.event_id = e.id AND e.case_id = :c
          AND EXISTS (SELECT 1 FROM tally_reference tr WHERE tr.handover_item_id = hi.id AND tr.result IS DISTINCT FROM 'REJECTED')""", {"c": case_id})
    execute(conn, """
        INSERT INTO tally (handover_item_id, status, supplied_text)
        SELECT hi.id, 'UNLISTED', hi.description FROM handover_item hi JOIN handover_event e ON e.id = hi.event_id
        WHERE e.case_id = :c AND hi.parent_item_id IS NULL
          AND NOT EXISTS (SELECT 1 FROM tally_reference tr WHERE tr.handover_item_id = hi.id AND tr.result IS DISTINCT FROM 'REJECTED')
          AND NOT EXISTS (SELECT 1 FROM tally t WHERE t.handover_item_id = hi.id AND t.status = 'UNLISTED')""", {"c": case_id})
    return int(one(conn, """SELECT count(*) AS n FROM tally t JOIN handover_item hi ON hi.id = t.handover_item_id
                            JOIN handover_event e ON e.id = hi.event_id WHERE e.case_id = :c AND t.status = 'UNLISTED'""", {"c": case_id})["n"])  # type: ignore[index]
