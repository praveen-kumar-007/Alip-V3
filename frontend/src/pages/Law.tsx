import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import * as ep from "../api/endpoints";
import type { LawNotFound, LawSection } from "../api/types";
import { useAuth } from "../auth";
import { DataTable, type Column } from "../components/DataTable";
import { Dash, PageHeader } from "../components/kit";
import { ActionDialog, Badge, Field, QueryView, Section, useWrite } from "../components/ui";
import { formatDateTime, text } from "../lib/format";

export function LawPage() {
  const { isAdmin } = useAuth();
  const law = useQuery({ queryKey: ["law"], queryFn: ep.lawSections });
  const [act, setAct] = useState("");
  const [only, setOnly] = useState(false);
  const [verifying, setVerifying] = useState<LawSection | null>(null);
  const verify = useWrite((id: number) => ep.lawVerify(id), undefined, "Row marked verified");

  return (
    <div>
      <PageHeader title="Law table" sub="A working table of sections and the corresponding section of the new codes. It is not the Act: check the wording against the bare text before citing." />
      <QueryView query={law} what="the law table">
        {(d) => {
          const acts = Array.from(new Set(d.sections.map((s) => s.act))).sort();
          const shown = d.sections.filter((s) => (!act || s.act === act) && (!only || !s.verified));
          const unverified = d.sections.filter((s) => !s.verified).length;
          const columns: Column<LawSection>[] = [
            { id: "act", header: "Act", value: (s) => s.act, kind: "nowrap" },
            { id: "section", header: "Section", value: (s) => s.section, rowHeader: true, kind: "nowrap" },
            { id: "title", header: "Subject", value: (s) => s.title, kind: "wide" },
            { id: "new_act", header: "New code", value: (s) => s.new_act, kind: "nowrap" },
            { id: "new_section", header: "New section", value: (s) => s.new_section, kind: "nowrap" },
            { id: "parts", header: "Parts", value: (s) => (s.alip_parts?.length ? s.alip_parts.join(", ") : null) },
            {
              id: "checked",
              header: "Checked?",
              value: (s) => (s.verified ? `verified by ${s.verified_by ?? "not stated"}` : "[verify]"),
              cell: (s) =>
                s.verified ? (
                  <Badge tone="ok" title={s.verified_at ? formatDateTime(s.verified_at) : undefined}>
                    verified by {s.verified_by ?? "not stated"}
                  </Badge>
                ) : (
                  <Badge tone="warn">[verify]</Badge>
                ),
            },
            { id: "source", header: "Source", value: (s) => s.source, cell: (s) => (s.source ? <span className="small">{s.source}</span> : <Dash />) },
          ];
          if (isAdmin) {
            columns.push({
              id: "action",
              header: "Action",
              kind: "actions",
              fixed: true,
              cell: (s) =>
                !s.verified && (
                  <button type="button" className="btn btn-small" onClick={() => setVerifying(s)}>
                    Mark verified
                  </button>
                ),
            });
          }
          return (
            <>
              <p className="notice">{d.note}</p>
              <DataTable
                rows={shown}
                columns={columns}
                rowKey={(s) => s.id}
                caption="Sections and the corresponding section of the new codes"
                noun="rows"
                prefsKey="law"
                filterLabel="Search an Act, section or subject"
                empty={d.sections.length === 0 ? "The law table is empty." : "No row matches these filters."}
                toolbar={
                  <>
                    <Field label="Act">
                      {(id) => (
                        <select id={id} value={act} onChange={(e) => setAct(e.target.value)}>
                          <option value="">every Act</option>
                          {acts.map((a) => (
                            <option key={a} value={a}>
                              {a}
                            </option>
                          ))}
                        </select>
                      )}
                    </Field>
                    <label className="check">
                      <input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> Only rows still marked [verify]
                    </label>
                    <span className="muted small">{unverified} still marked [verify]</span>
                  </>
                }
              />
              <Section title="Sections met in the papers but not in this table">
                <DataTable<LawNotFound>
                  rows={d.not_found}
                  rowKey={(n) => n.id}
                  caption="Sections met in the papers but not in the law table"
                  noun="sections"
                  plain
                  empty="None recorded."
                  columns={[
                    { id: "act", header: "Act", value: (n) => n.act },
                    { id: "section", header: "Section", value: (n) => n.section, rowHeader: true },
                    { id: "mark", header: "Checked?", cell: () => <Badge tone="warn">[verify]</Badge> },
                    { id: "seen", header: "First seen", value: (n) => n.first_seen_at, kind: "nowrap", cell: (n) => formatDateTime(n.first_seen_at) },
                    { id: "case", header: "Case number", value: (n) => n.case_id, align: "right" },
                    { id: "page", header: "File page", value: (n) => n.page_ref, align: "right", cell: (n) => (n.page_ref != null ? `file ${text(n.book_id)}, p. ${n.page_ref}` : <span className="muted">page not recorded</span>) },
                  ]}
                />
              </Section>
            </>
          );
        }}
      </QueryView>
      {verifying && (
        <ActionDialog
          title={`Mark verified: ${verifying.act} ${verifying.section}`}
          confirmLabel="Mark verified"
          onConfirm={() => verify.mutateAsync(verifying.id)}
          onClose={() => setVerifying(null)}
        >
          <p>
            You are recording, in your name, that a lawyer has checked this row against the bare Act: {verifying.act} {verifying.section} corresponds to {text(verifying.new_act)}{" "}
            {text(verifying.new_section)}.
          </p>
        </ActionDialog>
      )}
    </div>
  );
}
