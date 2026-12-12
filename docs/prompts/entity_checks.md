# Checking the names in the tables: people, places, banks, courts, offices and companies

Decision D-37 (6 December 2026). The user's instruction: "'V B Singh' or 'Vikash Bharti Singh': they are the same; if
yes make them correct. Fix this problem with names of persons, places, things, entities. No need to run all the pages
again; just fix this data only."

This is a layer of fixed rules over the rows the extraction has already stored. It reads no page again and calls no
language model, so it costs nothing to run. It is run by the stages `people` and `entities` in every new upload, and on
an existing case by:

    cd backend
    .venv\Scripts\python.exe -m app.cli retally <case number or label>

All the examples below are invented. None is taken from a case paper.

## What "make them correct" means here

The words the page wrote are the proof, so they are never overwritten. For each name field of each row, the system
records which person, place or body the name stands for, and the screens show that one corrected (canonical) name,
with the words as written below it:

| Column in the table | Shown |
|---|---|
| `Shri V.B. Singh` | **Vikash Bharti Singh**, then "written as “Shri V.B. Singh”" |
| `P.S. Sitabuldi` | **Sitabuldi Police Station**, then "written as “P.S. Sitabuldi”" |
| `Vikash Bharti Singh` | Vikash Bharti Singh (nothing to add) |

The canonical name is always one of the forms the papers actually write. The system never makes up a spelling. It
picks the fullest form, meaning the one with the most words written out and not shortened. Between two equally full
forms it picks the one the papers write most often.

Where to see it:
- the Parts tables (each of the 23 parts);
- the Seizure list ("Place" and "Seized from");
- the "People and places" screen, which lists every person, place and body with every way it is written, the file and
  page of each, and what waits for a person.

API: `GET /cases/{id}/facts/{table}` returns `canonical_names` for each row, as {column: corrected name}. The seizure
list returns `canonical`. `GET /cases/{id}/entities` returns the places and bodies.

## The three outcomes

Every pair of written names ends in one of three outcomes:

1. **The same.** The rules are certain. The names are joined automatically, and the reason is stored beside the person
   or entity ("Also written as: ...").
2. **May be the same.** The rules cannot tell. Nothing is joined. The pair is listed on the "People and places" screen
   for a person to decide: "Same person / Different people" or "The same / Different".
3. **Different.** Nothing happens.

A person's decision is stored by the two names. It is obeyed every time the stages run again, including after a new
upload. The machine never changes a person's decision.

## People (stage `people`, rules in `backend/app/domain/names.py`)

Before comparing, the rules remove honorifics (Shri, Smt., Ku., Mr., Dr., M/s), the relation words (s/o, d/o, w/o)
and whatever follows a comma ("..., age 45, R/o ...").

**Initials are read as initials:**
- "V. B. Singh", "V B Singh", "Shri V.B.Singh" and "VB Singh" all become "V. B. Singh".
- Capitals count as initials only before a written-out surname. In a name written all in capitals, such as
  "VIKASH BHARTI SINGH", "VIKASH" is a name and not six initials.

**Two full names are one person** when all three of these hold:
- the surnames agree. Spellings that sound alike count: Seth / Sheth, Mevawala / Mewawala, Chaudhari / Choudhari;
- the first given names agree: Vikash / Vikas, Pradip / Pradipkumar, Ashatai / Asha;
- where both names write a middle name, the middle names agree: Bharti / Bharati.

Example: "Vikash Bharti Singh" and "Vikas Bharati Singh" are one person.

**A short name is joined only when exactly one person fits it.** A short name is an initial or a bare surname.
- "V B Singh" with only "Vikash Bharti Singh" in the case: joined.
- "V B Singh" with both "Vikash Bharti Singh" and "Vinod Bihari Singh" in the case: not joined. It is listed twice
  for a person: "V B Singh may be Vikash Bharti Singh" and "V B Singh may be Vinod Bihari Singh".

**Middle names that differ go to a person.** "Vinay Bhimrao Dhole" and "Vinay Natthuji Dhole" may be the same man
written wrongly, or two men.

**An initial that does not fit is not joined.** "V. K. Singh" is not "Vikash Bharti Singh".

## Places, police stations, courts, banks, offices and companies (stage `entities`, rules in `backend/app/domain/entities.py`)

### Which columns are read

| Columns | Read as |
|---|---|
| FIR police station; report header police station | police station |
| Report header court | court |
| FIR place, report header district, seizure place, panchnama place, statement place | place |
| The bank named in a seized article's line | bank, and the branch when one is named |
| Complainant's organisation | company or body |
| "Sent to", "deposited with", "other agency", sanction authority | office |
| Custody authority, expert report author, annexure author | only what their own words show. "J.M.F.C. Nagpur" is a court; "FSL Nagpur" is an office; a person's name there is left out |

A value in an office or company column can be re-read by its own words. "P.S. Sitabuldi" in an "other agency" column
is a police station. A value in a place column always stays a place.

### Values that are left out

These are not names, so nothing is grouped from them:
- values that say nothing: "N.A.", "nil", "not stated", "[not legible]", "-";
- values with no telling word left once the kind's own words are taken away: "Police Station", "Bank", "Court";
- whole addresses and descriptions longer than 200 characters.

### What is set aside before comparing

- Upper and lower case, punctuation, and the reader's notes in square brackets.
- "M/s", "Messrs", "At post", "Place:".
- These abbreviations are read as the full words:

| Written | Read as |
|---|---|
| P.S., PS, P. Stn., Police Stn., Thana | Police Station |
| Bk | Bank |
| Br., Brn. | Branch |
| Pvt. | Private |
| Ltd. | Limited |
| Co-op, Co-op., Co-operative, Cooperative, Sahakari | Co-operative |
| Corp., Corpn. | Corporation |
| Dept., Deptt. | Department |
| Govt. | Government |
| Dist., Distt. | District |
| J.M.F.C. | Judicial Magistrate First Class |
| C.J.M. | Chief Judicial Magistrate |
| F.S.L. | Forensic Science Laboratory |
| Addl. | Additional |

  Other short forms are handled the same way: Rd., Soc., Assn., Mfg., Spl., Dy., Asst., Commr., Lab., Hosp.
- Small words: the, of, at, and, in, on, post.
- Words the kind itself already says. In a police-station column, "Sitabuldi" means "Sitabuldi Police Station". A
  company is the same with or without "Ltd." or "Pvt.".
- Spelling by sound, using the same rule as for names: Peth / Pet, Dharampeth / Dharampet. A final silent "e" on a long
  word is also ignored: Nagpur / Nagpure.
- Known short forms of banks: B.O.I. = Bank of India; MSC Bank = Maha. State Co-op. Bank = Maharashtra State Co-op.
  Bank; ICICI, HDFC, IDBI, RBI and the others listed in `app/domain/details.py`.

### The same: joined automatically

Two values are joined when, after all of the above, either:
- the remaining words are the same, even when written together: "Ganesh Peth" = "Ganeshpeth" = "Ganeshpet"; or
- the remaining words are the same in another order: "Court of Sessions, Nagpur" = "Sessions Court Nagpur".

More examples:
- "P.S. Sitabuldi" = "Sitabuldi Police Station" = "SITABULDI P. STN." = "Thana Sitabuldi"
- "M/s Sample Traders Pvt. Ltd." = "Sample Traders Private Limited" = "SAMPLE TRADERS"
- "Sample Co-op. Bank" = "Sample Co-operative Bk." = "Sample Sahakari Bank"
- "J.M.F.C. Nagpur" = "Judicial Magistrate First Class, Nagpur"

### A part of another's name

Sometimes the words of one value are only a part of another's.

- **Court, police station, office or bank branch:** joined automatically when exactly one entity of the case fits, and
  the reason says so ("the only court of that name in the case"). Example: "Sessions Court" joins "Sessions Court,
  Nagpur" when that is the only sessions court in the case. When two or three fit, such as "Sessions Court, Nagpur"
  and "Sessions Court, Mumbai", it is put to a person.
- **Place:** always put to a person. "Dharampeth" and "Dharampeth, Nagpur" are probably the same, but the city could
  be a different one, and the rules cannot know.
- **Company or bank:** always put to a person. "Sample Trade Ltd." may be a different company from "Sample Trade
  Finance Ltd.", and "Sample Bank" a different bank from "Sample Urban Co-op. Bank".

### Nearly the same spelling

Two values whose remaining words are 90 % alike and start with the same letter are put to a person.

### Different

Everything else is treated as different:
- "Sitabuldi Police Station" is not "Sadar Police Station";
- "Bank of India" is not "Indian Bank";
- "Sample Traders Ltd." is not "Sample Finance Ltd.".

### Banks and branches

A bank value that names its branch names two things: the bank and the branch. For example, "Bank of India, Sitabuldi
Branch" names the bank "Bank of India" and the branch "Bank of India, Sitabuldi Branch". The bank is grouped with every
other spelling of that bank. The branch is grouped only with the same branch of the same bank. The table shows the
branch, because it is the fuller answer.

## Values that contradict each other (issue kind `entity_value_conflict`)

After grouping, two checks look for rows that disagree. Each finding becomes an issue that waits for a person, with
every value quoted and its file and page:

- **One account number, two banks.** For example, "Account No. 99001 is written with 2 different banks: “Sample Co-op.
  Bank” (file, p. 7); “Other Urban Bank” (file, p. 8)." Either one of the readings is wrong, or the paper is.
- **One seizure memo, two places.** The seizure list gives one place and the Panchnamas part gives another place for
  the same memo.

The checks are careful about doubt:
- A pair the rules could not tell apart is not a contradiction. It waits as a "may be the same" pair instead.
- If a person then decides the pair is different, the contradiction is raised.
- A contradiction that no longer holds is removed on the next run, but only while it is open and no person has acted
  on it.

## What this does not do

- It has not yet been run on a real case.
- It does not group "things" (the seized articles). Each article is already kept once by the stage `seizure_tidy`
  (D-36), and a cheque or account number written on two articles is already a conflict for a person (the Conflicts
  screen).
- It does not group addresses or long descriptions.
- It never decides between two candidates on its own. That is always left to a person.
