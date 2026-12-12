# ALIP v3: prompts and flows, in plain English

This folder explains how ALIP v3 works: the path of an uploaded file through the system, every instruction the system sends to the Claude model, the fixed rules used where no model is called, and the tables where the results are kept. It is written for the owner of the system, a lawyer, and says for every point which file of the code it was read from. Where something could not be confirmed in the code it is marked **[not verified]**. Written on 6 December 2026 from the code as it stood that day; nothing in the code was changed and nothing was run against the Claude API, the server or the deployment to write it.

| file | what it covers |
|---|---|
| `pipeline_flow.md` | the whole path of a file from upload to finished: the job queue and worker, phase 1 and phase 2 for a charge sheet and for a supplementary upload, what each stage does, which stages call the model and which are rules only, the gates, and the command-line commands |
| `llm_prompts.md` | every prompt sent to the Claude API, copied word for word, with its source, stage, model and effort setting, the answer format it asks for, how the answer is checked (the quote check) and what is thrown away; batch and prompt-cache use |
| `rules_and_cues.md` | the rules of the stages that call no model: the segment codes and statuses, the word lists of `segment_cues.yaml`, the name rules, original/xerox and identifier normalisation, dates and amounts, what a paper bears itself, and the four tally passes |
| `data_model.md` | the main tables of the record (book, page, spans, reports, the part tables, seizure list, supplied papers, tally, people, issues, indexes, jobs), one line each, with the migration that makes them |
| `assistant_and_mcp.md` | the Ask ALIP chat and the /mcp connector: how a question flows, the 18 read-only tools, how to connect Claude, and the full text of their prompts |
| `supplied_papers.md` | how a file of additional documents (M33) is divided into whole papers, what starts and closes a paper, and the result on the Nagpur file |
| `entity_checks.md` | the check layer for names of persons, places, banks, police stations, courts, offices and companies: how written forms are grouped and the tables show the corrected name |

Related documents elsewhere in the repository:

- `CLAUDE.md` (repository root of v3): the rules for every working session.
- `docs/spec/ALIP_v3_Claude_Code_Prompts.md`: the step-by-step build prompts the system was built from (the source of the rules block in `CLAUDE.md`).
- `docs/DECISIONS.md`: every decision taken where the specification was silent (D-01 onwards); the pages here cite them as D-nn.
- `docs/ARCHITECTURE.md`, `docs/RUNBOOK.md`, `docs/BUILD_STATUS.md`: the code map, operations, and what is built and verified.
