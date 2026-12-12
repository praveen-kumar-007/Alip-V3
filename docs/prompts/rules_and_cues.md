# The rules the non-model stages use

Most of ALIP v3 runs on fixed rules: word lists and patterns in our own code and data files. Nothing in this page is sent outside the server. This page sets out those rules in plain English, each with its source file. Read in the code on 6 December 2026. Where something could not be confirmed it says **[not verified]**.

The order of power, from `CLAUDE.md`: exact rules decide; machine learning only suggests; a person confirms. Since decision D-31 (2 December 2026) a label nothing speaks against is accepted automatically and only a conflict or a mismatch waits for a person.

---

## 1. The segment codes

Source: `backend/app/db/sql/0002_seed_segment_codes.sql` (the seed), `0020_m33_and_index_tally.sql` (adds M33), `0021_thing_kinds.sql` (removes M33A-M33M).

Each span of pages gets one code. "Required" means every report must have one status row for the code. "Form column" means the code is a column inside the charge-sheet form M02: it has a status but no pages of its own. The section numbers inside the names were written by the builder from `docs/spec/ALIP_v3_Architecture.pdf` chapter 11; under `CLAUDE.md` every section number stays [verify] until a lawyer confirms it.

| code | name (as seeded) | parts fed | required | form column |
|---|---|---|---|---|
| M01 | Forwarding report to APP / Magistrate | 1 | yes | |
| M02 | Charge-sheet form (number, date, type, dispatch) | 3, 4, 5, 23 | yes | |
| M03 | FIR / station-diary extract | 6 | yes | |
| M04 | Accused sent up, with arrest and custody status | 8 | yes | yes |
| M05 | Accused NOT sent up, with reasons | 9 | yes | yes |
| M06 | Sections of law charged | 7 | yes | yes |
| M07 | Brief facts / role of each accused | 12 | yes | yes |
| M08 | List of witnesses | 11 | yes | yes |
| M09 | List of documents (index) | 1 | yes | |
| M10 | Property seized / muddamal entry in form | 10 | yes | yes |
| M11 | Written complaint | 21 | yes | |
| M12 | Complaint schedules | 21 | yes | |
| M13 | Complainant's documents | 21 | yes | |
| M14 | Witness statements (S.161 CrPC / S.180 BNSS) | 13 | yes | |
| M15 | Statements of listed institutional witnesses | 13 | yes | |
| M16 | Statements before a Magistrate (S.164 CrPC / S.183 BNSS) | 13 | yes | |
| M17 | Statements of the accused | 13 | yes | |
| M18 | Arrest record | 17 | yes | |
| M19 | Remand applications, orders, warrants | 17 | yes | |
| M20 | Medical examination of accused in custody | 19 | yes | |
| M21 | Spot panchnama | 16 | yes | |
| M22 | Search panchnama | 16 | yes | |
| M23 | Seizure panchnama | 16 | yes | |
| M24 | Specimen-signature panchnama | 16 | yes | |
| M25 | Seizure receipts / malkhana / chain of custody | 16 | yes | |
| M26 | Request to handwriting expert | 14 | yes | |
| M27 | Handwriting expert's opinion | 14 | yes | |
| M28 | Bank / RBI / SEBI documentary evidence | 21 | yes | |
| M29 | S.65B certificate / prosecution sanction (group; split into M29A and M29B) | 15, 22 | **no** (replaced by M29A and M29B) | |
| M29A | Section 65B certificate (S.63 BSA) for electronic records | 15 | yes | |
| M29B | Prosecution sanction | 22 | yes | |
| M30 | Bail papers in the bundle | 17 | yes | |
| M31 | Identification parade (TIP) | 18 | yes | |
| M32 | Case diary (S.172 CrPC / S.192 BNSS) | 20 | yes | |
| M33 | Police handover of additional documents | 1, 21 | yes (added by 0020) | |
| X01 | Other papers | | no | |
| X02 | Blank pages | | no | |
| X03 | Duplicate pages | | no | |
| X04 | Police letters about reports | | no | |
| X05 | Another agency's papers | | no | |
| X06 | Court papers | | no | |
| X99 | Unclassified (work queue; must be empty before a book is finished) | | no | |

So there are 34 required codes: M01-M32 without M29, plus M29A, M29B and M33.

**M33.** Since migration 0020, M33 is one segment: "the police handover of additional documents" (D-26). Its papers are in files of their own (the supplementary uploads), so for M33 a status of PRESENT / PARTIAL rests on a supplementary upload made for that report instead of on a span (`check_status_without_span` in 0020).

**M33A-M33M are gone.** Until 2 December 2026, thirteen codes M33A-M33M said what KIND of thing an article or a supplied paper is. Migration 0021 (D-29) removed them; the kind is now a plain word of the table `thing_kind`:

| old code | kind (`thing_kind.kind`) | name | physical object |
|---|---|---|---|
| M33A | `object` | Physical object (CD, pen drive, floppy, hard disk, mobile, computer) | yes |
| M33B | `vehicle` | Vehicle or other physical object | yes |
| M33C | `cheque` | Cheque | |
| M33D | `contract_note` | Contract note | |
| M33E | `register` | Register | |
| M33F | `minute_book` | Minute book | |
| M33G | `resolution` | Resolution | |
| M33H | `bank_statement` | Bank account statement | |
| M33I | `letter` | Letter or email | |
| M33J | `photograph` | Photograph | |
| M33K | `certificate_65b` | Certificate for electronic record | |
| M33L | `other` | Other document | |
| M33M | `covering_letter` | Covering letter or receipt | |

A physical object is matched on its label, make, capacity and serial; its contents are never opened (`thing_kind.is_physical`, `CLAUDE.md`).

### The nine statuses

Source: `backend/app/db/sql/0001_core.sql` (table `status_value`).

| status | needs a span | must name another report |
|---|---|---|
| PRESENT | yes | no |
| PARTIAL | yes | no |
| ERROR | yes | no |
| LATE | yes | no |
| MISSING | no (must have none) | no |
| NA | no (must have none) | no |
| MISFILED | either | yes |
| NOT_REPEATED | either | yes |
| COPY_ONLY | either | yes |

The machine suggests only PRESENT and MISFILED (stage `segments`, `s7_segments.suggest_statuses`) and the M33 status from the tally (section 6 below). It never suggests MISSING: "do not default to MISSING" is a rule; a code with no span is left without a status row for a person.

---

## 2. `segment_cues.yaml`: the word lists

Source: `backend/app/rules/segment_cues.yaml`. Read by `pipeline/common.load_rules`. The file's own header says it is "DATA, written to be read and changed by a lawyer".

**Where the words come from** (the file's header): most English phrases are copied from the "Textual cues" row of each code in chapter 11 of `docs/spec/ALIP_v3_Architecture.pdf` (pages 19-24). About 16 were added by the builder as spelling variants or plain vocabulary and are "NOT yet backed by a page": "charge-sheet no", "statement under section 161", "under section 164", "statement of the accused", "seizure memo", "identification parade", "medical officer", "section 65b", the boundary titles and header-field words, and several item-kind words (pendrive, laptop, chq, passbook, pass book, e-mail, photo ...). The file says each must be checked on a real page or deleted. **There are no Hindi, Marathi or Gujarati cues in the file**: they are to be added only from real pages, with the page written beside the cue.

The file has six parts.

### 2.1 `settings`

```yaml
settings:
  heading_lines: 12
  heading_max_chars: 90
  continuation: "off"
```

- A page is given a code when one of the code's cues appears in its first `heading_lines` (12) lines.
- A cue of `kind: phrase` may appear anywhere in those lines. A cue of `kind: heading` must START a line and the line must be short (a heading, not a sentence that happens to contain the word); `heading_max_chars` is 90.
- If two codes match, the cue on the earlier line wins; then the longer cue.
- `continuation: off`: a page with no cue of its own is not covered by the span before it; it shows in the coverage check. (`suggest` would extend spans over following pages, marked "continuation" with a lower score.)
- A span made by a cue is a suggestion, with the cue and the page as evidence.

### 2.2 `codes`: the cues of each code (stage `segments`)

| code | cues (phrase unless marked heading) |
|---|---|
| M01 | "forwarding report", "assistant public prosecutor", heading "to the hon'ble" |
| M02 | "final report under section 173", heading "final report", "charge sheet no", "charge-sheet no" |
| M03 | "first information report", "station diary entry" |
| M09 | "list of documents", heading "index" |
| M11 | "to, the police inspector", heading "complaint" |
| M12 | heading "schedule a", heading "schedule" |
| M14 | "recorded under section 161", "statement under section 161" |
| M16 | "statement recorded under section 164", "under section 164" |
| M17 | "statement of accused", "statement of the accused" |
| M18 | "arrest memo", "arrest panchnama", "intimation of arrest" |
| M19 | "remand application", "remand order", "transfer warrant", "production warrant" |
| M20 | "medical examination", "medical officer" |
| M21 | "spot panchnama", "scene of offence" |
| M22 | "search panchnama", "house search" |
| M23 | "seizure panchnama", "seizure memo" |
| M24 | "specimen signature panchnama", "specimen signature", "specimen handwriting" |
| M25 | "muddamal receipt", "malkhana", "s.100 receipt" |
| M26 | "forwarding letter to the handwriting expert", "checklist of documents sent", "handwriting expert" |
| M27 | heading "opinion" |
| M29A | "certificate under section 65b", "section 65b" |
| M29B | "sanction for prosecution" |
| M30 | "bail application", "bail order", heading "surety" |
| M31 | "test identification parade", "identification parade" |
| M32 | "case diary", "under section 172" |

Codes with no cue, and why (comment in the file): M04-M08 and M10 are columns inside the form M02; M13 and M28 are "defined by a document series (A1-A157; I, J, K series), not by a heading: a person tags them"; M15 is "defined by absence" (listed institutional witnesses with no statement).

### 2.3 `form_columns`: is a column of the M02 form present?

Used only to SUGGEST a status for a form column, when the words are on the pages of the report's M02 span.

| code | words |
|---|---|
| M04 | "accused sent for trial", "column 4(a)" |
| M05 | "not sent for judicial proceedings", "column 4(b)" |
| M06 | "sections", "u/s" |
| M07 | "brief facts" |
| M08 | "witnesses" |
| M10 | "property seized", "muddamal" |

### 2.4 `boundaries`: where a report starts (stage `boundaries`)

```yaml
boundaries:
  title_lines: 15
  min_header_fields: 2
  same_report_gap_pages: 10
```

- A report STARTS on a page that has a title in its first 15 lines AND at least 2 of the header fields on the same page. It ENDS on the page before the next start, or at the last page of the book.
- A second start with the SAME report number within 10 pages is front matter of the same report.
- Titles and the report type each gives: "supplementary charge sheet" → supplementary; "further report", "further charge sheet" → further; "final report", "charge sheet", "charge-sheet" → original.
- Header fields: police station ("police station", "p.s."); district ("district", "dist."); FIR ("fir no", "f.i.r. no", "c.r. no", "cr no", "crime no", "i-cr no"); number ("charge sheet no", "charge-sheet no", "final report no"); date ("date", "dated").
- End signals (evidence for the end of a report): "investigating officer", "police sub inspector", "police inspector", "sd/-".

### 2.5 `sanity_words`: a check on a label (stage `doubts`, D-31)

A span labelled with one of these codes whose text holds NONE of the words, on any of its pages, gets the issue `label_words_missing` and waits for a person. English only: a span whose text is mostly in another script is not checked. A code not listed is not checked. The check "proves nothing about a label that passes".

| code | words |
|---|---|
| M02 | "final report", "charge sheet", "charge-sheet", "section 173", "u/s 173", "173" |
| M03 | "first information", "f.i.r", "fir" |
| M08 | "witness" |
| M09 | "index", "list of documents", "particulars", "sr. no", "sr.no", "s. no", "serial" |
| M14, M15 | "statement", "state that", "i state", "stated", "states that", "on being asked", "asked" |
| M16 | "statement", "confess", "stated", "i state" |
| M23 | "panch", "seiz", "memo" |
| M24 | "panch", "specimen", "signature", "handwriting" |
| M25 | "receipt", "received", "muddemal", "muddamal", "deposit" |
| M26, M27 | "expert", "opinion", "examin", "handwriting", "laborator", "specimen", "questioned" |

### 2.6 `item_kinds`: the kind of a seized or supplied thing

Used by `s7_segments.classify_item_kind` for seized articles (stage `seizure`) and supplied papers (stage `handover`). **The keyword written FIRST in the description decides** (D-30: "Letter stating that Contract Note No. 6753 ..." is a letter). Of two keywords that begin at the same place the longer wins ("cheque book" before "cheque"). No keyword → `other`, with its full description.

| kind | keywords |
|---|---|
| object | cd, c.d., compact disc, pen drive, pendrive, floppy, hard disk, mobile, computer, laptop, lap-top, lap top, palmtop, palm top, palm v, thinkpad, think pad, handset, hand set, desk-top, desktop, monitor, printer, scanner, video cassette, cassette, dvd |
| vehicle | car, vehicle, machine |
| cheque | cheque book, cheque, chq |
| contract_note | contract note, contract no |
| register | cash book, share register, register |
| minute_book | minute book, minutes book |
| resolution | resolution |
| bank_statement | bank statement, account statement, statement of account, statements of account, passbook, pass book |
| letter | letter, email, e-mail, notice, fax, statement letter |
| photograph | photograph, photo, scanned image |
| certificate_65b | 65b certificate, certificate under section 65b |
| covering_letter | covering letter, receipt, fax acknowledgement, acknowledgement receipt |
| other | computer print-out, computer print out, computer printout, print-out, printout, print out, statement, papers, bill, application, file, booklet, brochure, diary, visiting card, work-sheet, worksheet, affidavit, passport, list of, memorandum and articles, memorandum of association, transfer form, certificate |

The words under `other` were added on 5 December 2026 so that "a paper ABOUT a thing" is not taken for the thing ("Copy of the computer print-out ..." is a paper, not an object; the file lists the examples from the Nagpur seizure memos).

---

## 3. Names: when two written names are one person

Source: `backend/app/domain/names.py` (pure functions), used by stage `people` (`pipeline/s9c_people.py`, decision D-35).

**Cleaning a written name** (`clean`): honorifics are removed (Shri, Shree, Sri, Sh, Smt, Shrimati, Sau, Sou, Ku, Kum, Kumari, Mr, Mrs, Ms, Miss, Dr, Prof, Late, Adv, Advocate, Capt, Col, Major, Mohd, Md); brackets; a leading "1)" or "(2)"; everything after a comma, semicolon, bracket, dash, or the words aged / r/o / resident / residing / occupation / age; the relation words s/o, d/o, w/o, son of, daughter of, wife of. Words of respect "bhai", "ji", "tai", "bai", "saheb", "sahab", "ben" standing alone are dropped. "A.N." is split into "A." "N.". An alias gives two names: "Manoj alias Mike Shah" → "Manoj Shah" and "Mike Shah" (alias words: alias, @, urf, a/k/a).

**Is it a name at all** (`looks_like_name`): one to five words of letters only, no digit or "/", at most 60 characters, at least one word of 3 letters or more, and none of the words that show a paper, company, office or post (letter, bill, cheque, document, copy, xerox, company, ltd, pvt, bank, branch, manager, office, officer, president, director, secretary, chairman, department, police, station, court, government, state, district, page, item, articles, seized, panchnama, memo, statement, transaction, trust, society, association, india, nagpur, mumbai, bombay, pune, delhi, accused, witness, complainant, investigating, inspector, constable, head, and the small words the/and/of/for/with/from/to/in/on/at/by ... — the full list is the pattern `_NOT_A_NAME`).

**The sound of a word** (`key`), used to compare spellings: lower case, letters only; ph→f, z→j, w→v, q→k, ck→k; an "h" after b, c, d, g, j, k, p, s, t is dropped (sh, th, dh, bh, ch, kh, gh, jh); ee→i, oo→u, ou→o, au→o, aa→a; a final y→i; "eo" before "rao" or at the end → "ev" (Namdeo / Namdev); doubled letters made single. Examples in the code: Sheth/Seth, Mevawala/Mewawala, Chaudhari/Choudhari, Adharkar/Adarkar, Vanjara/Vanzara, Natthu/Nathu. For a given name, a word of respect written onto it is also removed (tai, bai, ji, bhai, ben, bhau, rao at the end: "Ashatai" = "Asha").

**Two names compared** (`compare`), both of two or more words (the last word is the surname):

- **different**: a single word; the surnames do not sound alike; or the first given names do not match.
- **maybe** (a person decides): both write a middle name and the middle names differ; or the surname is spelt differently and one of the two has only an initial.
- **same**: surnames alike, first given names match (in full, or one is the initial of the other), and the middle names agree where both write one.

Two surnames "sound alike" when their keys are equal, or both are 5 letters or more, begin with the same letter and are at least 85 % similar. Two given names match when one is the initial of the other, when they sound alike, or when the longer adds only a common name ending to the shorter (kumar, chandra, chand, lal, prasad, rao, nath, singh, das, bhai, ji, bhau, kant: "Pradip" / "Pradipkumar", but not "Subba" / "Subhash").

**Grouping the names of a case** (`group`):

1. Names whose first given name is written in full are taken fullest first. A name joins a group only if it is "same" with EVERY full name of that group (no chaining: "Jay Mehta" does not join "Jaykumar Mehta" and "Jayesh Mehta" into one).
2. Pairs of groups that are "maybe" are proposed to a person.
3. A name with only an initial, or a single word (a bare surname or first name), joins a group only when exactly ONE group fits it. When two or three fit, it stands alone and each fit is proposed to a person.
4. A person's decisions ("same person" / "different people", kept in `person_name_decision` by the two names) override the rules on every run.

The group's shown name is the fullest written form, preferring the form used in the lists of accused and witnesses.

The stage reads the names from the rows already stored (accused, witnesses, statement makers, names in statements, panch witnesses, persons a seizure was made from, complainants, custody and medical papers, identification parades). No page is read again and no model is called (module docstring of `s9c_people.py`).

Note: the index tally (`s4b_index_tally.py`) has its own, separate name comparison (`person_key`, `same_person`: the family name must agree closely and the whole names must read alike).

---

## 4. Normalising what is written

All of these are pure functions. They always keep the words as written beside the normalised form; the normalised form is used only to compare.

### 4.1 Text and digits

Source: `backend/app/domain/text.py`.

- `ascii_digits`: Devanagari (Hindi, Marathi) and Gujarati digits become 0-9. Nothing else changes.
- `norm_for_compare`: Unicode NFKC form, ASCII digits, single spaces, lower case. Used by the OCR comparison and by the model's quote check.
- `paper_text`: the page as the PAPER reads, for finding what kind of paper a page is and its heading: the typed-copy banner ("ENGLISH TRANSLATION — TYPED COPY", "TYPED COPY") and the typist's bracketed notes are taken out. A bracket is a note only when it speaks like one (words such as handwritten, as read, logo, emblem, stamp, seal, signature, signed, illegible, printed, typed, sheet no, blank, scan, translat..., letterhead, initial, torn, faint ...) or ends with a colon; "[Bank]", "[7]" are the paper's own words and stay. The stored page text is never changed.
- `field_text`: as `paper_text`, and also without the reader's notes about what could not be read or stands in a margin ("[not legible]", "[Endorsement in the left margin ...]", "[item 5 continued]"). Used for reading the fields of one line, so that such a note cannot decide original/xerox, a date or an amount.
- `text_hash`: the SHA-256 of a page's text after `norm_for_compare`; the basis of exact-duplicate detection.

### 4.2 Original or xerox

Source: `backend/app/domain/values.py`, `read_copy_kind`. **Only the wording decides** (section 16.8 of the specification, per the docstring).

- xerox words: xerox, zerox, photo copy / photocopy / photo-copies, photostat, attested copy, certified copy, true copy, "copy of", and in Indian scripts झेरॉक्स, छायाप्रत, छायांकित, नक्कल, ઝેરોક્ષ, નકલ;
- original words: original(s), "in original", मूळ, मूल, अस्सल, અસલ, મૂળ.

Only xerox words → `xerox`; only original words → `original`; both or neither → `unknown` (shown for review). The function "never guesses 'original'". The words that decided are stored (`copy_kind_evidence`).

### 4.3 Identifiers (cheque, contract note, account, serial, resolution)

Source: `backend/app/domain/identifiers.py`.

**Normalised form** (`normalise_identifier`): ASCII digits; a leading "No", "Nos", "Number", "Num", "Sr", "#", "क्रमांक", "क्र", "नं", "નં" removed; spaces, digit-grouping commas, dots, apostrophes and underscores removed; outer dashes, slashes, colons and brackets removed; upper case; leading zeros removed from every run of digits. So "016105" = "16105", "No. 984100" = "984100", "G.P. 068/03" → "GP68/3", "AB/095/2004" → "AB/95/2004". The written form is always kept and shown.

**Finding identifiers in a line** (`find_identifiers`):

- cheque: after cheque(s) / chq / धनादेश / चेक / ચેક;
- contract note: after "contract note(s)" (also in Hindi/Marathi and Gujarati script), or "contract no." (the word "No" is required: "contract 2001" is a year);
- account: after a/c, acct, account, खाते, खाता, ખાતા; after "book" / "as per book" (a bank's ledger for one account); or a grouped account number like "0006-550703-060";
- serial: after serial (no / number), sr. no, s/n, imei; the value must contain a digit;
- resolution: after resolution / ठराव / ઠરાવ;
- "other", each kept with its sort in front so that two sorts never compare equal: BILL (bill no.), FAX, DD (D.D. no.), PAN, REF (No. / Ref. followed by a reference with slashes).

A number is one unbroken run of digits (3 or more), or digits grouped with commas and no space ("9,84,100"). A space ends a number: "Cheque No. 984100 12/03/2002" is cheque 984100 followed by a date. "Cheques no. 550703, 550704 and 550705" gives three cheques.

The file's docstring says: the formats recognised are those of the specification's own examples; the formats of the real Valsad books are open work.

### 4.4 Dates, amounts, report numbers, sections

Source: `backend/app/domain/values.py`. Every function returns the written form with the normalised form, or nothing ("the paper does not say"; callers never guess).

- **Dates** (`find_dates`): day first, as Indian police papers write them: dd/mm/yyyy, dd.mm.yy, dd-mm-yyyy, and month in words ("29 March 2001", "14th September 2000", "15 Sept. 2000"). A two-digit year is 19yy when yy ≥ 50, else 20yy, and is flagged. An impossible date (31/02/2002) is not a date.
- **Amounts stored** (`find_amounts`): a number after Rs / Rs. / rupees / INR / ₹ / रु / रुपये / રૂ; Indian (24,76,52,925) or western grouping; a unit after the number counts ("Rs. 25 crore" = 25,00,00,000; lakh / lac = 1,00,000).
- **Amounts compared** (`find_money`, wider, used only for comparing two papers): also a grouped number ("16,19,70,000.00"), a number followed by "/-", or a number with crore / lakh.
- **The amount of one article** (`item_amount`): the value written in front of the article in a memo's value column ("1,00,000 = 00 Rs. One lap-top"), else the first amount in its words; not the price of the stamp paper it is written on; a nil value (00.00) is no amount.
- **Report numbers** (`normalise_report_no`): "116/02", "116/2002", "I-116/02" → "116/2002". Different numbers are never merged; every written form is kept.
- **Sections of law** (`tokenise_sections`): numbers on a sections line attached to the Act named on the line (IPC, CrPC, Evidence Act, BNSS, BNS, BSA, or "Other" for any other "... Act"), whether the Act is written before ("IPC 406, 420") or after ("406, 420 IPC") its numbers. A date on the line is ignored. A bare "120" is flagged ("the paper does not say 120B") and never turned into 120B.
- **"Not stated"** (`is_not_stated`): a property cell holding a dash, "Nil", "None", "N.A.", "not specified / stated / applicable", निरंक, नाही, નથી is stored AS A VALUE ("not stated"), not as an empty field.

### 4.5 What a line says about itself: bank, period, pages

Source: `backend/app/domain/details.py` (D-27). For seized lines and supplied papers that carry no cheque or contract-note number.

- **Bank** (`bank_key`): the first bank named, with a key to compare by. Short and special forms share one key (for example IndusInd, ICICI, HDFC, ABN Amro, Citibank, HSBC / Hong Kong Bank, Standard Chartered, Bank of India, UTI Bank, IDBI, NDCCB / Nagpur District Central Co-op, "Maharashtra State Co-op. Bank" / "Maha. State Co-op. Bank" / "M.S. Co-op. Bank" / "MSC Bank", Janata Sahakari, NABARD, RBI). Otherwise a capitalised name ending in "Bank" (not "Reconciliation Bank (Statement)" and the like).
- **Period**: "from <date> to <date>" (also "for the period", "upto", "till").
- **Pages**: "pages 1 to 7" (a count of 7), "page nos. 3, 5 and 8", "in all 12 pages", "pages: 4".
- **Same paper?** (`same_paper_reasons`): a seized line and a supplied paper may be the same paper only if BOTH write a bank and a period, and the bank and the period are the same; the same number of pages is added as a further reason. Never a certainty: it is only proposed.

### 4.6 What a supplied paper IS and what it bears ITSELF

Source: `backend/app/domain/own.py` (D-30, "the document itself"), used by stage `handover` (`s10_handover.own_facts`) and the tally.

- **What a paper is** comes from its title (its first lines), not from words deeper in it. A sheet ruled as an account (at least four of debit, credit, balance, particulars, brought forward, carried forward, ledger) is a bank statement whatever its form's labels say. Otherwise the first of the first four lines that names a kind, where the kind's word comes within the first 40 characters of the line with no digit before it (a table row begins with a date or serial and names a cheque further along); then "a letter" if the page has a salutation, subject line or "Yours faithfully"; then the same title test on lines 5-10; otherwise `other`. A subject line ("Sub: Cheque No. ...") and a table's heading row ("Date / Cheque No. / Amount") are not titles. A title in a language the keyword list does not cover is still taken by a cheque, contract-note or resolution number written in its first 30 characters.
- **A number is the paper's OWN** only when the paper is the thing the number names: a cheque number on a cheque; a contract-note number on a contract note; an account / book number on a statement, pass book or register; a resolution number on a resolution or minute book; a serial number on a physical object; a reference / bill / D.D. number in the head of a letter or an unnamed paper. The number must stand in the paper's HEAD (its lines down to "Dear Sir" / "Sub:", at most 15 lines); only a serial number written on an object may stand anywhere.
- **A list bears none of its numbers.** A page with more than 3 numbers of its sort lists them (a statement of cheques, a chart, a ledger) and bears none of them itself. Likewise more than 6 dates or 8 amounts on a page are a table, not the paper's own date or amount.
- For each page that bears an own number, the dates, amounts, coupon rates ("10.47% G.O.I. 2015") and labelled values (settlement amount, principal amount, accrued interest, total consideration, interest days, settlement date, contract date, trade date, value date, face value, net amount, scrip name, brokerage, interest, rate) are recorded.
- Two kinds are **compatible** when they are the same, when one is `other`, or when they are letter and covering letter.

---

## 5. The tally: was each seized article supplied?

Source: `backend/app/pipeline/s11_tally.py` (module docstring and `match_item`, `run`, `suggest_m33_status`, `_refresh_unlisted`); `backend/app/db/sql/0001_core.sql` and `0006_evidence.sql` (tables `tally`, `tally_reference`).

**One tally line per seized article.** `tally_reference` lists every place it was found (there can be more than one). An article found in the charge sheet bundle AND in a supplementary book is NOT an error: both places are shown, it is counted once. There is no DUPLICATE status.

**Where it looks.** The charge sheet bundle first (the papers filed with the report: M12, M13, M28, and any M33 page), then every supplementary book, oldest `received_on` first.

**THE DOCUMENT ITSELF (D-30).** An article is tallied only against the paper that IS that article. A place where its number is merely written (a bank's letter quoting the cheque, a statement or a fund-flow chart listing it) is neither counted nor shown. A paper that bears, as its own, ANOTHER number of the sort the article is named by is another paper, whatever else agrees, and takes part in no pass.

**The four passes, tried in this order for every open article:**

| pass | rule | result |
|---|---|---|
| 1 | The paper is of the article's kind (or compatible) and bears the article's own number as ITS OWN. If a date, amount, security (coupon rate) or period written on both differs, it says what differs. | MATCHED; PROBABLE when something written differs ("Open both pages") |
| 1 (misreading) | A paper of the kind whose own number differs from the article's in ONE figure (numbers of 4 digits or more), while at least two other things agree and nothing differs. | PROBABLE, "One of the two numbers may be misread" |
| 2 | Same kind, same date AND same amount, all written on both sides, and nothing else written on both differs (security, period). Not on a page that carries a table of dates or amounts. | PROBABLE (a proposal, not a match; the D-30 entry of `docs/DECISIONS.md` says this departs from the specification's pass 2 and awaits the user's confirmation) |
| 2 (proposals) | Same bank AND same period stated on both, in a paper of a compatible kind (D-27). Or, only for an article NOT named by a number: the same date and the same name in the paper's head (a name counts only if it stands in the head of at most 3 % of the papers, and never fewer than 3 allowed). At most 3 proposals. | PROBABLE |
| 3 | Physical objects only: the same serial number, or the same label text. A label that is at least 85 % alike. Two different serials are two objects. Make or capacity alone NEVER match. | MATCHED; PROBABLE for a near label |
| 4 | Semantic likeness of the two descriptions, only with an embedder that understands meaning (`ALIP_EMBEDDER = bge_m3_onnx`), only between compatible kinds, only where the paper bears the article's date if the article gives one, never for an article named by a number; the one most alike paper at a score of at least `ALIP_PROBABLE_THRESHOLD` (default 0.70). A paper proposed this way for more than 3 articles is dropped. With the default `hashing` stand-in, pass 4 is OFF. | PROBABLE only; the database refuses MATCHED for pass 4 unless a person confirmed it |

**The line's status.** From the best result: MATCHED; or PARTIAL when some of the article's own numbers were found and some were not (the missing ones are named: "not found: cheque 550704"), or when a person recorded what is missing; PROBABLE; NOT_SUPPLIED when nothing was found. A supplied paper that no article refers to gets a line of its own: UNLISTED. A pair a person rejected is never proposed again (REJECTED).

**What is decided again on every run.** Everything the machine concluded and no person confirmed is worked out afresh, so a match made under an earlier rule does not outlive it. A line a person confirmed is never re-decided; it can only GAIN a reference from an exact pass (1-3) if new papers hold the article again.

**The M33 status of each report** (`suggest_m33_status`, D-26), a suggestion only:

- PRESENT: every article of the report's memos is found supplied (MATCHED or PARTIAL);
- PARTIAL: later handovers exist and some articles are still not found (a likeness nobody confirmed counts as not found, and the remark says how many wait);
- nothing (left for a person): articles are open and no additional documents have been uploaded. The system never suggests MISSING.

A status a person set or confirmed is never changed.

---

## 6. Other rule checks named on this page

- **Doubts about labels** (`backend/app/pipeline/s12b_doubts.py`, stage `doubts` / `final_check`, D-31). Six checks, none calls a model or reads a page again: `label_disagreement` (the heading cues read the span's first page as another code), `label_other_paper` (a later page of the span opens with another code's heading), `label_without_proof` (the words the model quoted for its label are not on the page), `labels_overlap` (two labels of different codes cover the same whole page), `index_label_mismatch` (the police index lists a statement at these pages and the label says otherwise), `label_words_missing` (section 2.5).
- **Which issues wait for a person**: the table `issue_kind_policy` (migration 0023); see `data_model.md`.
- **The index tally** (`backend/app/pipeline/s4b_index_tally.py`, D-28, D-32, D-33): an index line is FOUND by the police's own handwritten serial mark at the head of a page ("S. No 97", "Sr. 107", "S-146"; a mark far from the serials on neighbouring pages is dropped), by a memo of the same number, by the statement of the same person (same date = FOUND), by the arrest form of the named person, by the charge-sheet form or FIR of the same number, or by a complaint of the same maker; PROBABLE by a document of the same date whose title reads alike; otherwise NOT_FOUND ("not found in the files uploaded so far"). The sheet number written on a page is NOT used: on the first real file it is a different numbering from the index's.
- **Exact and near duplicate pages** (`backend/app/pipeline/s6_duplicates.py`): same image hash or same text hash = exact; text similarity ≥ `ALIP_NEAR_DUPLICATE_THRESHOLD` (default 0.90, "a STARTING GUESS") = near, with an issue.
- **OCR comparison** (`backend/app/pipeline/s3_compare_ocr.py`, `pipeline/ocr/align.py`): words aligned by their position on the page (boxes overlapping by `ALIP_OCR_BOX_OVERLAP`, default 0.30); any disagreement involving a digit always raises an issue; a page with agreement below `ALIP_OCR_POOR_PAGE_AGREEMENT` (default 0.80) is a poor page.
