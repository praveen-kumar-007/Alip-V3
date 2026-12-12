# ALIP v3 — rules for every session

PROJECT
ALIP v3 breaks Indian charge sheets (many reports per case, in one or many PDFs) into segment code / span / status, extracts the 23 parts, reads the seizure list from the charge sheet, takes in later "supplementary documents", and tallies what the police wrote against what they supplied.
Stack: React front end, Python FastAPI back end, PostgreSQL 16 + pgvector, Docker, Hostinger KVM 4 (about 4 vCPU / 16 GB / no GPU, unverified), GitHub.

SOURCE OF TRUTH (read before building anything)
1. docs/spec/ALIP_v3_Architecture.pdf and backend/app/db/sql/0001_core.sql (the core of Appendix C). If code and spec disagree, STOP and ask; do not choose silently.
2. The ALIP v2 MCP server (tools alip_*). It holds real cases: Valsad (ALIP 1004), Navsari (ALIP 1005), Nagpur (ALIP 1001). It is READ-ONLY. Never try to change v2.

NO-HALLUCINATION RULES
- Never state a fact about a case, a page, a number, a section of law or a library API that you did not read in this session. Read it, or write "[not verified]".
- Every fact taken from a case carries its proof: (file name, p. N), using the names and page numbers the ALIP tools return. If a page number was not returned, write [page not recorded]. Never estimate a page number.
- Law sections (IPC/BNS, CrPC/BNSS, Evidence Act/BSA) must come from alip_lookup_law or the spec and are marked [verify] until a lawyer confirms. Never write a section number from memory. Never cite a judgment from memory.
- Rows that a machine filled in ALIP v2 are an index, not evidence. Read the page before relying on a row.
- If a search finds nothing, say what you searched. "Not found" is an answer. Do not fill the gap.
- Do not invent test data and present it as real. Synthetic fixtures must be named synthetic and kept apart from real cases.
- Do not claim a thing works unless you ran it and saw the output. Paste the command and the real output in your report.

DESIGN RULES (decided by the user; do not reopen without asking)
- Every page must be covered by at least one span. X99 (unclassified) must be empty before a book is finished.
- Required codes: M01–M32 with M29 replaced by M29A and M29B = 33 required codes. Status: one row per report per required code.
- Nine statuses: PRESENT, PARTIAL, ERROR, LATE, MISSING, NA, MISFILED, NOT_REPEATED, COPY_ONLY. PRESENT/PARTIAL/ERROR/LATE need a span. MISSING/NA must have none. MISFILED/NOT_REPEATED/COPY_ONLY must name the other charge sheet.
- M33A–M33M are the kinds of seized/supplied things (formerly H01–H13). They are NOT required codes.
- Seizure list is read from the charge sheet (M10, M23, M25). It is not uploaded separately.
- A CD, pen drive or floppy is a physical object. Its contents are NEVER opened. Match on label text, make, capacity, serial.
- Supplementary documents are a NEW book each time, with received_on and for_charge_sheet_id.
- The tally looks in two places: the charge sheet bundle first, then supplementary books. An item found in both is NOT an error: show both references, count once. Status DUPLICATE does not exist.
- Same identifier (cheque no. etc.) on two or more seized articles = conflict. Show it with memo, item, page and original/xerox. Never merge or delete automatically; a person decides.
- Duplicate pages are linked, never deleted. Digit disagreements between the two OCR engines always become issues.
- Order of power: exact rules decide; machine learning only suggests; a person confirms. Semantic matches are PROBABLE only, never MATCHED, and always show the score and the matching text.
- A stage may start only when the previous stage's checks are clean.
- Language: documents and code comments in English. Reports to the user in plain English.

WORKING RULES
- Work in small commits. One step = one branch = one pull request. Do not start the next step.
- Before coding: write a short plan and list the files you will touch. After coding: run the Gate for the step and paste real output.
- Tests first for anything with a rule (constraints, tally, normalisation).
- If something is ambiguous or the spec is silent: STOP and ask. List the options with your recommendation.
- Never delete data, drop tables, or run destructive commands without asking.
- Secrets never go into the repo. Use .env (git-ignored) and .env.example.
- Privileged legal text must not be sent to any external service. Models run locally unless the user says otherwise.

REPORT FORMAT (end of every step)
1. What was built (files).  2. Commands run and their real output.  3. Gate: pass or fail, each item.  4. What was NOT done or NOT verified.  5. Questions for the user.

---

# Notes for whoever works here next (added 30 November 2026)

The block above is the user's rules file, copied from docs/spec/ALIP_v3_Claude_Code_Prompts.md. The notes below describe the repository as it stands; they do not change any rule.

WHERE THINGS ARE
- docs/BUILD_STATUS.md  step by step (0 to 25): what is built, what was verified and how, what is NOT done. Read this first.
- docs/BUILD_LOG.md     what was done, by which process, with the commands and their real output (raw outputs in docs/evidence/).
- docs/VERIFICATION_GUIDE.md  how a reviewer re-checks every claim, with the exact commands.
- docs/DECISIONS.md     every choice made where the spec was silent or the user's instruction and a prompt differed; open decisions.
- docs/ARCHITECTURE.md  the code map. docs/SECURITY.md the threat model and controls. docs/RUNBOOK.md operations.

HOW TO RUN THE CHECKS (no Docker needed)
- cd backend ; .venv\Scripts\python.exe -m pytest          (real PostgreSQL 16 + pgvector, embedded; 137 tests)
- .venv\Scripts\python.exe -m ruff check app tests scripts ; .venv\Scripts\python.exe -m mypy app
- .venv\Scripts\python.exe scripts\devserver.py            (demo API with a SYNTHETIC case on :8000)
- cd frontend ; npm run lint ; npm run typecheck ; npm test ; npm run build

THINGS THAT ARE EASY TO GET WRONG HERE
- backend/app/db/sql/0001_core.sql is Appendix C verbatim. Do not edit it, do not name its constraints (the names in the Appendix D log depend on PostgreSQL's automatic naming). Change the schema only by a NEW migration file.
- tests/test_core_schema.py runs at revision 0002 on purpose: it proves the core exactly as specified. Later migrations add rules (for example a seized item must have a page) that the spec's own sample rows do not satisfy.
- The rule data (segment cues, boundary cues, item kinds) is in backend/app/rules/segment_cues.yaml. English cues are copied from chapter 11. The Hindi / Marathi / Gujarati lists are EMPTY on purpose: fill them only from real pages, with the page written beside the cue.
- All test and demo data is SYNTHETIC (backend/tests/synth.py) and says so. No real case paper is in this repository; data/, *.pdf and models/ are git-ignored.
- Nothing has been run on a real charge sheet yet. Do not write that it has.
- The user decided on 30 November 2026 to use the Claude API as ALIP v2 does (docs/DECISIONS.md, D-09). That is the "unless the user says otherwise" of the privilege rule above. It applies to the four model stages in backend/app/pipeline/s8b_llm.py and to nothing else; do not add another outside service without asking.
- v3 is deployed at /opt/alip-v3 on the VPS (docs/RUNBOOK.md). It must stay separate from v1 (/opt/alip) and v2 (/opt/alip-v2): never run a command in their folders or share a container, volume, network or database with them.
- On 2 December 2026 the user decided AUTOMATIC ACCEPTANCE (docs/DECISIONS.md, D-31): "no need to confirm everything by a person; only conflicts and mismatches". A label nothing speaks against is accepted automatically; only what a check found something against waits for a person, with its reason (views v_span_review, v_issue_needing_person; table issue_kind_policy; stage `doubts`). The finish gate no longer asks for a person's confirmation of every page and status. `confirmed_by` still means a PERSON: never write a machine's name there. The design rules above that say "a person confirms" and D-14 describe the earlier state. Also D-30: the tally matches an article only with the document itself.
- On 5 December 2026 (docs/DECISIONS.md D-35, D-36): names written short or spelt differently are grouped into one person by the stage `people` (rules only; uncertain pairs wait for a person on the People screen, decisions kept in `person_name_decision`); the seizure list keeps each article once (`seizure_tidy` after the model), arrest forms are not memos, and an article's fields are read from the paper's own words (amounts with crore/lakh, dates in words). `python -m app.cli retally <case>` applies both to an existing case without any model call.
- On 2 December 2026 the user had M33A-M33M REMOVED (docs/DECISIONS.md, D-29): the kind of a seized or supplied thing is a plain word of table `thing_kind`, M33 is one segment (the police handover of additional documents; 34 required codes), and each panchnama is ONE M23 span. The design rule above that names M33A-M33M describes the earlier state.
