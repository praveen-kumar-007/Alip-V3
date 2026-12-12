import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import * as ep from "../api/endpoints";
import type { CaseEntity, EntitySuggestion, Person, PeopleSuggestion } from "../api/types";
import { useAuth } from "../auth";
import { PageHeader } from "../components/kit";
import { useCase } from "../components/Layout";
import { Badge, Empty, PageLink, QueryView, Section, useWrite } from "../components/ui";

/** Every person of the case, with every way the papers write the name (D-35, 5 December 2026); then the places, banks,
 * police stations, courts, offices and companies, grouped the same way (D-37, 6 December 2026). */
export function PeoplePage() {
  const { caseId } = useCase();
  const people = useQuery({ queryKey: ["people", caseId], queryFn: () => ep.people(caseId) });
  const [filter, setFilter] = useState("");
  return (
    <div>
      <PageHeader
        title="People and places"
        sub="One row per person. A name written short or spelt differently (“Sunil Kedar”, “Shri Sunil Chhatrapal Kedar”, “A. N. Chaudhari”) is joined to its person by fixed rules, each with its pages. A name that may belong to more than one person is not joined: a person decides it below."
      />
      <QueryView query={people} what="the people of the case" isEmpty={(d) => d.people.length === 0} empty="No person's name has been read for this case yet.">
        {(d) => {
          const shown = filter
            ? d.people.filter((p) => [p.canonical_name, ...p.spellings].some((s) => s.toLowerCase().includes(filter.toLowerCase())))
            : d.people;
          const joined = d.people.filter((p) => p.spellings.length > 1).length;
          return (
            <>
              <Section title={`Names that may be one person: to decide (${d.may_be_same.length})`}>
                {d.may_be_same.length === 0 ? (
                  <Empty>Nothing to decide: every name was either joined to its person or fits no one else.</Empty>
                ) : (
                  <ul className="plain-list">
                    {d.may_be_same.map((s) => (
                      <Suggestion key={s.id} caseId={caseId} s={s} />
                    ))}
                  </ul>
                )}
              </Section>
              <Section title={`People (${d.people.length}; ${joined} written in more than one way)`}>
                <label className="row row-tight">
                  <span>Find a name</span>
                  <input type="search" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Find a name" />
                </label>
                <div className="table-wrap">
                  <table className="table table-dense">
                    <thead>
                      <tr>
                        <th scope="col">Person</th>
                        <th scope="col">How the papers write the name</th>
                        <th scope="col">Where</th>
                      </tr>
                    </thead>
                    <tbody>
                      {shown.map((p) => (
                        <PersonRow key={p.id} caseId={caseId} p={p} />
                      ))}
                    </tbody>
                  </table>
                </div>
              </Section>
              {d.decided.length > 0 && (
                <Section title={`Decided by a person (${d.decided.length})`}>
                  <ul className="plain-list">
                    {d.decided.map((x) => (
                      <li key={`${x.name_a}|${x.name_b}`}>
                        {x.name_a} and {x.name_b}: <Badge tone={x.decision === "same_person" ? "ok" : "neutral"}>{x.decision === "same_person" ? "same person" : "different people"}</Badge>{" "}
                        <span className="muted small">by {x.decided_by}</span>
                      </li>
                    ))}
                  </ul>
                </Section>
              )}
            </>
          );
        }}
      </QueryView>
      <EntitiesSection caseId={caseId} />
    </div>
  );
}

const KIND_LABEL: Record<string, string> = {
  place: "Place",
  police_station: "Police station",
  court: "Court",
  bank: "Bank",
  bank_branch: "Bank branch",
  organisation: "Company or body",
  office: "Office",
};
const TABLE_LABEL: Record<string, string> = {
  fir: "FIR",
  charge_sheet: "Report header",
  seizure: "Seizure list",
  seized_item: "Seized article",
  panchnama: "Panchnama",
  statement: "Statement",
  complainant: "Complainant",
  charge_sheet_property: "Property",
  custody_movement: "Custody of articles",
  custody_event: "Custody",
  sanction: "Sanction",
  expert_report: "Expert report",
  annexure_document: "Annexure",
};

/** Places, police stations, courts, banks, branches, offices and companies (D-37). */
function EntitiesSection({ caseId }: { caseId: number }) {
  const list = useQuery({ queryKey: ["entities", caseId], queryFn: () => ep.entities(caseId) });
  const [filter, setFilter] = useState("");
  return (
    <QueryView query={list} what="the places, banks and organisations" isEmpty={(d) => d.entities.length === 0} empty="No place, bank, police station, court, office or company has been read for this case yet.">
      {(d) => {
        const shown = filter
          ? d.entities.filter((e) => [e.canonical_name, ...e.spellings].some((s) => s.toLowerCase().includes(filter.toLowerCase())))
          : d.entities;
        const joined = d.entities.filter((e) => e.spellings.length > 1).length;
        const open = d.conflicts.filter((c) => c.status === "open");
        return (
          <>
            <Section title={`Places, banks and organisations: may be one, to decide (${d.may_be_same.length})`}>
              {d.may_be_same.length === 0 ? (
                <Empty>Nothing to decide: every value was either joined to its place or body or fits no other.</Empty>
              ) : (
                <ul className="plain-list">
                  {d.may_be_same.map((s) => (
                    <EntitySuggestionRow key={s.id} caseId={caseId} s={s} />
                  ))}
                </ul>
              )}
            </Section>
            {open.length > 0 && (
              <Section title={`Values that contradict each other (${open.length})`}>
                <ul className="plain-list">
                  {open.map((c) => (
                    <li key={c.id}>
                      <Badge tone="warn">to check</Badge> {c.description}
                    </li>
                  ))}
                </ul>
              </Section>
            )}
            <Section title={`Places, banks and organisations (${d.entities.length}; ${joined} written in more than one way)`}>
              <label className="row row-tight">
                <span>Find a place or body</span>
                <input type="search" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Find a place or body" />
              </label>
              <div className="table-wrap">
                <table className="table table-dense">
                  <thead>
                    <tr>
                      <th scope="col">Place or body</th>
                      <th scope="col">How the papers write it</th>
                      <th scope="col">Where</th>
                    </tr>
                  </thead>
                  <tbody>
                    {shown.map((e) => (
                      <EntityRow key={e.id} caseId={caseId} e={e} />
                    ))}
                  </tbody>
                </table>
              </div>
            </Section>
            {d.decided.length > 0 && (
              <Section title={`Places and bodies decided by a person (${d.decided.length})`}>
                <ul className="plain-list">
                  {d.decided.map((x) => (
                    <li key={`${x.kind}|${x.name_a}|${x.name_b}`}>
                      {x.name_a} and {x.name_b}:{" "}
                      <Badge tone={x.decision === "same_entity" ? "ok" : "neutral"}>{x.decision === "same_entity" ? "the same" : "different"}</Badge>{" "}
                      <span className="muted small">by {x.decided_by}</span>
                    </li>
                  ))}
                </ul>
              </Section>
            )}
          </>
        );
      }}
    </QueryView>
  );
}

function EntityRow({ caseId, e }: { caseId: number; e: CaseEntity }) {
  const places = e.variants.slice(0, 12);
  return (
    <tr>
      <th scope="row">
        {e.canonical_name}
        <span className="cell-sub">{KIND_LABEL[e.kind] ?? e.kind}</span>
      </th>
      <td>
        {e.spellings.length === 1 ? (
          <span className="muted">only as above</span>
        ) : (
          <ul className="plain-list tight">
            {e.spellings.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
        )}
        {e.notes && <span className="cell-sub">{e.notes}</span>}
      </td>
      <td>
        <ul className="plain-list tight">
          {places.map((v, i) => (
            <li key={i}>
              {v.book_id != null && v.page_ref != null ? (
                <PageLink caseId={caseId} bookId={v.book_id} page={v.page_ref} fileName={v.file_name ?? undefined} />
              ) : (
                <span className="muted small">[page not recorded]</span>
              )}{" "}
              <span className="muted small">
                {TABLE_LABEL[v.tbl] ?? v.tbl}: “{v.written_name}”
              </span>
            </li>
          ))}
          {e.variants.length > places.length && <li className="muted small">and {e.variants.length - places.length} more places</li>}
        </ul>
      </td>
    </tr>
  );
}

function EntitySuggestionRow({ caseId, s }: { caseId: number; s: EntitySuggestion }) {
  const { canWrite } = useAuth();
  const decide = useWrite((decision: "same_entity" | "different_entities") => ep.decideEntities(caseId, { suggestion_id: s.id, decision }), undefined, "Decision recorded");
  return (
    <li>
      <span className="muted small">{KIND_LABEL[s.kind] ?? s.kind}:</span> <strong>{s.name_a}</strong> and <strong>{s.name_b}</strong>: <span className="muted">{s.reason}</span>{" "}
      {canWrite && (
        <span className="row row-tight">
          <button type="button" className="btn btn-small btn-primary" disabled={decide.isPending} onClick={() => decide.mutate("same_entity")}>
            The same
          </button>
          <button type="button" className="btn btn-small" disabled={decide.isPending} onClick={() => decide.mutate("different_entities")}>
            Different
          </button>
        </span>
      )}
    </li>
  );
}

function PersonRow({ caseId, p }: { caseId: number; p: Person }) {
  const places = p.variants.slice(0, 12);
  const { canWrite } = useAuth();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(p.canonical_name);
  const save = useWrite((n: string) => ep.choosePersonName(caseId, p.id, { name: n, reason: "spelling corrected on the People screen" }), () => setEditing(false), "Name corrected");
  return (
    <tr>
      <th scope="row">
        {editing ? (
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              if (name.trim()) save.mutate(name.trim());
            }}
          >
            <input value={name} onChange={(e) => setName(e.target.value)} aria-label={`Correct spelling of ${p.canonical_name}`} maxLength={200} autoFocus />
            <span className="row row-tight">
              <button type="submit" className="btn btn-small btn-primary" disabled={save.isPending || !name.trim()}>
                Save
              </button>
              <button type="button" className="btn btn-small" disabled={save.isPending} onClick={() => (setEditing(false), setName(p.canonical_name))}>
                Cancel
              </button>
            </span>
            <span className="cell-sub">Every screen, Ask ALIP and /mcp will use this spelling. The papers' own words stay as written.</span>
          </form>
        ) : (
          <>
            {p.canonical_name}
            {canWrite && (
              <button type="button" className="btn btn-small btn-quiet" title="Correct the spelling of this person's name" onClick={() => setEditing(true)}>
                Correct spelling
              </button>
            )}
          </>
        )}
        <span className="cell-sub">{p.roles.join(" · ")}</span>
      </th>
      <td>
        {p.spellings.length === 1 ? (
          <span className="muted">only as above</span>
        ) : (
          <ul className="plain-list tight">
            {p.spellings.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
        )}
        {p.notes && <span className="cell-sub">{p.notes}</span>}
      </td>
      <td>
        <ul className="plain-list tight">
          {places.map((v, i) => (
            <li key={i}>
              <PageLink caseId={caseId} bookId={v.book_id} page={v.page_ref} fileName={v.file_name ?? undefined} /> <span className="muted small">“{v.written_name}”</span>
            </li>
          ))}
          {p.variants.length > places.length && <li className="muted small">and {p.variants.length - places.length} more places</li>}
        </ul>
      </td>
    </tr>
  );
}

function Suggestion({ caseId, s }: { caseId: number; s: PeopleSuggestion }) {
  const { canWrite } = useAuth();
  const decide = useWrite((decision: "same_person" | "different_people") => ep.decidePeople(caseId, { suggestion_id: s.id, decision }), undefined, "Decision recorded");
  return (
    <li>
      <strong>{s.name_a}</strong> and <strong>{s.name_b}</strong>: <span className="muted">{s.reason}</span>{" "}
      {canWrite && (
        <span className="row row-tight">
          <button type="button" className="btn btn-small btn-primary" disabled={decide.isPending} onClick={() => decide.mutate("same_person")}>
            Same person
          </button>
          <button type="button" className="btn btn-small" disabled={decide.isPending} onClick={() => decide.mutate("different_people")}>
            Different people
          </button>
        </span>
      )}
    </li>
  );
}
