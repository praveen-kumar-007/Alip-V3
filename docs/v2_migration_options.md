# ALIP v2 and v3: options (prompts Step 25)

Nothing has been migrated and v2 has not been changed. The decision is the user's (open decision 5).

## What is known

From the two recon calls (`docs/recon/v2_recon.md`): v2 holds 20 cases; Valsad (1004) has 28 files and 2,286
pages of which v2 reports 778 as read; Navsari (1005) 26 files / 1,938 pages; Nagpur (1001) 65 files / 3,456 pages.

From reading the v2 code (not its data): v2 keeps whole-page text with vectors (`lex.page`), a separate
three-layer chunk index (`rag.chunk`), machine-filled lists, and its own users and profiles.

**Not known** (the recon is partial): which v2 files are charge sheets, how v2's lists map onto v3's tables, how
many v2 rows a person has checked.

## The options

| | A. Keep both, link | B. Re-ingest the PDFs into v3 | C. Copy v2's rows into v3 |
|---|---|---|---|
| What happens | v3 gets the charge-sheet PDFs uploaded afresh; v2 stays the place for the whole record and legal analysis; the two are linked by case label and, later, by person | The charge sheet (and supplied) PDFs of each case are uploaded to v3 and go through v3's pipeline and review | v2's extracted rows are converted and inserted into v3's tables |
| v3's promises | hold | hold | **broken**: v2's rows are a machine index without v3's span + page + exact-words proof, and nobody confirmed them in v3. Most would be refused by v3's constraints, rightly |
| Cost | lowest | OCR time and a person's review for every book (Valsad alone: 6 books, 1,539 pages by the specification) | conversion code for many tables, then the same review anyway |
| Risk | two places to look; names of cases and people must be kept the same | the review work is real work; needs the OCR decision first | wrong facts enter v3 looking verified |
| Reversible | yes | yes (v3 is new) | hard |

A and B are the same first step: both need the PDFs uploaded to v3. They differ only in whether v2 keeps being used.

## Recommendation

**A now, B case by case, never C.** This is also the specification's recommendation ("link first, migrate later").
v2's rows can still help a reviewer in v3 as a *hint* shown beside the page, never as stored fact; that would be a
read-only call to v2 at review time and is not built.

## What the user needs to decide

1. Is v2 kept as the system for the whole record and the legal analysis? (The architecture says yes: v3 "sits in front".)
2. Which case goes into v3 first? The specification suggests Valsad, because its checklist is a human answer key.
3. Should v3 show v2's value as a hint during review? If yes, the privacy and login arrangements between the two need a decision.
