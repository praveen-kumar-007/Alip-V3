import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { AdminUser, AuditRow, AuditVerify, CaseMember, Json, Role } from "../api/types";
import { useAuth } from "../auth";
import { DataTable, type Column } from "../components/DataTable";
import { Icon } from "../components/icons";
import { Dash, EmptyState, PageHeader, Tabs } from "../components/kit";
import { ActionDialog, Badge, Dialog, Empty, ErrorNote, Field, QueryView, Section, useWrite } from "../components/ui";
import { formatDateTime, text } from "../lib/format";

const ROLES: Role[] = ["reader", "reviewer", "administrator"];
type Tab = "users" | "members" | "audit";

export function AdminPage() {
  const { isAdmin } = useAuth();
  const [params, setParams] = useSearchParams();
  const asked = params.get("tab");
  const tab: Tab = asked === "members" || asked === "audit" ? asked : "users";
  if (!isAdmin) {
    return (
      <EmptyState icon="members" title="This screen needs the administrator role">
        <p>Your sign-in does not allow managing users, case members or the audit log.</p>
      </EmptyState>
    );
  }
  return (
    <div>
      <PageHeader title="Administration" sub="Users, who may open which case, and the record of everything that was done." />
      <Tabs<Tab>
        label="Administration"
        active={tab}
        onChange={(t) => setParams(t === "users" ? {} : { tab: t }, { replace: true })}
        tabs={[
          { id: "users", label: "Users" },
          { id: "members", label: "Case members" },
          { id: "audit", label: "Audit log" },
        ]}
      />
      {tab === "users" && <Users />}
      {tab === "members" && <Members />}
      {tab === "audit" && <Audit />}
    </div>
  );
}

// ---------------------------------------------------------------- users
type UserDialog = { kind: "create" } | { kind: "password"; user: AdminUser } | { kind: "active"; user: AdminUser } | { kind: "role"; user: AdminUser; role: Role } | null;

function Users() {
  const { user: me } = useAuth();
  const users = useQuery({ queryKey: ["admin-users"], queryFn: ep.listUsers });
  const [dialog, setDialog] = useState<UserDialog>(null);
  const change = useWrite((a: { id: number; body: { role?: Role; is_active?: boolean; new_password?: string } }) => ep.changeUser(a.id, a.body), undefined, "User updated");

  const columns: Column<AdminUser>[] = [
    {
      id: "username",
      header: "User name",
      value: (u) => u.username,
      rowHeader: true,
      fixed: true,
      kind: "mono",
      cell: (u) => (
        <>
          {u.username}
          {u.id === me?.id && <span className="muted small"> (you)</span>}
        </>
      ),
    },
    { id: "name", header: "Full name", value: (u) => u.full_name },
    {
      id: "role",
      header: "Role",
      value: (u) => u.role,
      cell: (u) => (
        <>
          <label className="sr-only" htmlFor={`role-${u.id}`}>
            Role of {u.username}
          </label>
          <select
            id={`role-${u.id}`}
            value={u.role}
            onChange={(e) => {
              const role = e.target.value as Role;
              if (role !== u.role) setDialog({ kind: "role", user: u, role });
            }}
          >
            {ROLES.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        </>
      ),
    },
    {
      id: "state",
      header: "State",
      value: (u) => (u.is_active ? "active" : "deactivated"),
      cell: (u) => (
        <span className="prov">
          {u.is_active ? <Badge tone="ok">active</Badge> : <Badge tone="neutral">deactivated</Badge>}
          {u.must_change_password && <Badge tone="warn">must change password</Badge>}
          {u.locked_until && <Badge tone="bad">locked until {formatDateTime(u.locked_until)}</Badge>}
        </span>
      ),
    },
    { id: "created", header: "Created", value: (u) => u.created_at, kind: "nowrap", cell: (u) => formatDateTime(u.created_at) },
    {
      id: "actions",
      header: "Actions",
      kind: "actions",
      fixed: true,
      cell: (u) => (
        <span className="row row-tight">
          <button type="button" className="btn btn-small" onClick={() => setDialog({ kind: "password", user: u })}>
            Reset password
          </button>
          <button type="button" className={`btn btn-small${u.is_active ? " btn-danger" : ""}`} onClick={() => setDialog({ kind: "active", user: u })}>
            {u.is_active ? "Deactivate" : "Activate"}
          </button>
        </span>
      ),
    },
  ];

  return (
    <Section
      title="Users"
      actions={
        <button type="button" className="btn btn-primary" onClick={() => setDialog({ kind: "create" })}>
          <Icon name="plus" /> New user
        </button>
      }
    >
      <p className="muted">Changing a role or a password, or deactivating a user, signs that user out everywhere at once.</p>
      <QueryView query={users} what="the users" isEmpty={(d) => d.length === 0} empty="No user exists.">
        {(list) => <DataTable rows={list} columns={columns} rowKey={(u) => u.id} caption="Users" noun="users" prefsKey="admin-users" initialSort={{ id: "username", dir: "asc" }} />}
      </QueryView>
      {dialog?.kind === "create" && <CreateUser onClose={() => setDialog(null)} />}
      {dialog?.kind === "password" && <ResetPassword user={dialog.user} onClose={() => setDialog(null)} />}
      {dialog?.kind === "active" && (
        <ActionDialog
          title={dialog.user.is_active ? `Deactivate ${dialog.user.username}` : `Activate ${dialog.user.username}`}
          confirmLabel={dialog.user.is_active ? "Deactivate" : "Activate"}
          danger={dialog.user.is_active}
          onConfirm={() => change.mutateAsync({ id: dialog.user.id, body: { is_active: !dialog.user.is_active } })}
          onClose={() => setDialog(null)}
        >
          <p>{dialog.user.is_active ? "The user can no longer sign in and is signed out everywhere. Nothing they did is removed." : "The user can sign in again."}</p>
        </ActionDialog>
      )}
      {dialog?.kind === "role" && (
        <ActionDialog
          title={`Change the role of ${dialog.user.username}`}
          confirmLabel={`Make ${dialog.role}`}
          onConfirm={() => change.mutateAsync({ id: dialog.user.id, body: { role: dialog.role } })}
          onClose={() => setDialog(null)}
        >
          <p>
            From {dialog.user.role} to {dialog.role}. The user is signed out everywhere and the change is written to the audit log in your name.
          </p>
        </ActionDialog>
      )}
    </Section>
  );
}

function CreateUser({ onClose }: { onClose: () => void }) {
  const [username, setUsername] = useState("");
  const [fullName, setFullName] = useState("");
  const [role, setRole] = useState<Role>("reader");
  const [password, setPassword] = useState("");
  const create = useWrite(ep.createUser, onClose, "User created");
  const ready = username.trim().length >= 3 && fullName.trim().length >= 1 && password.length >= 1;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (ready) create.mutate({ username: username.trim(), full_name: fullName.trim(), role, password });
  }
  return (
    <Dialog title="New user" onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <Field label="User name" hint="3 to 40 characters.">
          {(id) => <input id={id} data-autofocus required minLength={3} maxLength={40} autoComplete="off" value={username} onChange={(e) => setUsername(e.target.value)} />}
        </Field>
        <Field label="Full name">{(id) => <input id={id} required maxLength={120} autoComplete="off" value={fullName} onChange={(e) => setFullName(e.target.value)} />}</Field>
        <Field label="Role">
          {(id) => (
            <select id={id} value={role} onChange={(e) => setRole(e.target.value as Role)}>
              {ROLES.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="First password" hint="Give it to the user by a safe route. The server checks its strength.">
          {(id) => <input id={id} type="password" required maxLength={256} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />}
        </Field>
        <ErrorNote error={create.error} title="The user was not created." />
        <div className="row row-end">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={!ready || create.isPending}>
            {create.isPending ? "Creating…" : "Create user"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function ResetPassword({ user, onClose }: { user: AdminUser; onClose: () => void }) {
  const [password, setPassword] = useState("");
  const reset = useWrite((pw: string) => ep.changeUser(user.id, { new_password: pw }), onClose, "Password reset");
  return (
    <Dialog title={`Reset the password of ${user.username}`} onClose={onClose}>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          if (password) reset.mutate(password);
        }}
      >
        <p>The user is signed out everywhere and must choose a new password at the next sign-in.</p>
        <Field label="Temporary password">
          {(id) => <input id={id} data-autofocus type="password" required maxLength={256} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />}
        </Field>
        <ErrorNote error={reset.error} title="The password was not reset." />
        <div className="row row-end">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={!password || reset.isPending}>
            {reset.isPending ? "Resetting…" : "Reset password"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

// ---------------------------------------------------------------- case members
function Members() {
  const cases = useQuery({ queryKey: ["cases"], queryFn: ep.listCases });
  const users = useQuery({ queryKey: ["admin-users"], queryFn: ep.listUsers });
  const [caseId, setCaseId] = useState("");
  const [userId, setUserId] = useState("");
  const [removing, setRemoving] = useState<{ id: number; username: string } | null>(null);
  const id = Number(caseId);
  const members = useQuery({ queryKey: ["members", id], queryFn: () => ep.listMembers(id), enabled: caseId !== "" });
  const add = useWrite((uid: number) => ep.addMember(id, uid), () => setUserId(""), "Member added");
  const remove = useWrite((uid: number) => ep.removeMember(id, uid), undefined, "Member removed");
  const memberIds = new Set((members.data ?? []).map((m) => m.id));

  const memberColumns: Column<CaseMember>[] = [
    { id: "user", header: "User name", value: (m) => m.username, rowHeader: true, kind: "mono" },
    { id: "name", header: "Full name", value: (m) => m.full_name },
    { id: "role", header: "Role", value: (m) => m.role },
    { id: "by", header: "Added by", value: (m) => m.added_by },
    { id: "at", header: "Added", value: (m) => m.added_at, kind: "nowrap", cell: (m) => formatDateTime(m.added_at) },
    {
      id: "action",
      header: "Action",
      kind: "actions",
      cell: (m) => (
        <button type="button" className="btn btn-small btn-danger" onClick={() => setRemoving({ id: m.id, username: m.username })}>
          Remove
        </button>
      ),
    },
  ];

  return (
    <Section title="Case members">
      <p className="muted">A reader or reviewer sees only the cases they are a member of. Administrators see every case.</p>
      <QueryView query={cases} what="the cases" isEmpty={(d) => d.length === 0} empty="There is no case yet.">
        {(list) => (
          <Field label="Case">
            {(fid) => (
              <select id={fid} value={caseId} onChange={(e) => setCaseId(e.target.value)}>
                <option value="">choose a case</option>
                {list.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            )}
          </Field>
        )}
      </QueryView>
      {caseId === "" ? (
        <Empty>Choose a case to see who can open it.</Empty>
      ) : (
        <>
          <QueryView query={members} what="the members" isEmpty={(d) => d.length === 0} empty="Nobody has been added to this case. Only administrators can open it.">
            {(list) => <DataTable rows={list} columns={memberColumns} rowKey={(m) => m.id} caption="Members of the chosen case" noun="members" filter={list.length > 8} pageSize={0} />}
          </QueryView>
          <form
            className="row"
            onSubmit={(e) => {
              e.preventDefault();
              if (userId) add.mutate(Number(userId));
            }}
          >
            <Field label="Add a user to this case">
              {(fid) => (
                <select id={fid} value={userId} onChange={(e) => setUserId(e.target.value)}>
                  <option value="">choose a user</option>
                  {(users.data ?? [])
                    .filter((u) => u.is_active && !memberIds.has(u.id))
                    .map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.username} ({u.role})
                      </option>
                    ))}
                </select>
              )}
            </Field>
            <button type="submit" className="btn btn-primary" disabled={!userId || add.isPending}>
              Add to case
            </button>
          </form>
          <ErrorNote error={users.error} title="Could not load the users." />
          <ErrorNote error={add.error} title="The user was not added." />
        </>
      )}
      {removing && (
        <ActionDialog title={`Remove ${removing.username} from the case`} confirmLabel="Remove" danger onConfirm={() => remove.mutateAsync(removing.id)} onClose={() => setRemoving(null)}>
          <p>The user can no longer open this case. Nothing they did in it is removed.</p>
        </ActionDialog>
      )}
    </Section>
  );
}

// ---------------------------------------------------------------- audit
function JsonBlock({ label, value }: { label: string; value: Json }) {
  return (
    <div className="diff-col">
      <h4>{label}</h4>
      {value === null || value === undefined ? <p className="muted">nothing recorded</p> : <pre className="paper-text json">{JSON.stringify(value, null, 2)}</pre>}
    </div>
  );
}

function Audit() {
  const cases = useQuery({ queryKey: ["cases"], queryFn: ep.listCases });
  const [draft, setDraft] = useState({ caseId: "", actor: "", action: "" });
  const [filters, setFilters] = useState(draft);
  const [cursors, setCursors] = useState<(number | null)[]>([null]); // before_id of each page opened so far
  const before = cursors[cursors.length - 1] ?? null;
  const log = useQuery({
    queryKey: ["audit", filters, before],
    queryFn: () => ep.auditLog({ case_id: filters.caseId ? Number(filters.caseId) : null, actor: filters.actor.trim(), action: filters.action.trim(), limit: 50, before_id: before }),
  });
  const [verified, setVerified] = useState<AuditVerify | null>(null);
  const verify = useWrite(() => ep.auditVerify(), setVerified);
  const [open, setOpen] = useState<AuditRow | null>(null);

  function apply(e: FormEvent) {
    e.preventDefault();
    setFilters(draft);
    setCursors([null]);
  }

  const caseLabel = (id: number | null) => (id === null ? null : (cases.data?.find((c) => c.id === id)?.label ?? `case ${id}`));
  const auditColumns: Column<AuditRow>[] = [
    { id: "id", header: "No.", value: (r) => r.id, kind: "mono", align: "right" },
    { id: "at", header: "When", value: (r) => r.at, kind: "nowrap", cell: (r) => formatDateTime(r.at) },
    {
      id: "who",
      header: "Who",
      value: (r) => r.actor,
      cell: (r) => (
        <>
          {r.actor}
          <span className="cell-sub">{r.actor_role ?? "role not recorded"}</span>
        </>
      ),
    },
    { id: "action", header: "Action", value: (r) => r.action, kind: "mono", rowHeader: true },
    { id: "on", header: "On", value: (r) => [r.entity, r.entity_id].filter(Boolean).join(" ") || null },
    { id: "case", header: "Case", value: (r) => caseLabel(r.case_id) },
    { id: "ip", header: "Address", value: (r) => r.ip, kind: "mono" },
    { id: "request", header: "Request", value: (r) => r.request_id, kind: "mono", hiddenByDefault: true },
    {
      id: "change",
      header: "Before / after",
      kind: "actions",
      fixed: true,
      cell: (r) =>
        r.before === null && r.after === null ? (
          <Dash />
        ) : (
          <button type="button" className="btn btn-small" onClick={() => setOpen(r)}>
            Show
          </button>
        ),
    },
  ];

  return (
    <Section
      title="Audit log"
      actions={
        <button type="button" className="btn" disabled={verify.isPending} onClick={() => verify.mutate(undefined)}>
          {verify.isPending ? "Verifying…" : "Verify chain"}
        </button>
      }
    >
      <p className="muted">Every sign-in and every change, newest first. The log cannot be edited; each row is chained to the one before it.</p>
      <ErrorNote error={verify.error} title="The chain could not be verified." />
      {verified && (
        <p className="notice" role="status">
          {verified.intact ? <Badge tone="ok">✓ chain intact</Badge> : <Badge tone="bad">CHAIN BROKEN</Badge>} {verified.rows} rows checked.
          {!verified.intact && ` Rows whose stored hash does not match: ${verified.broken.join(", ")}.`}
        </p>
      )}
      <form className="row filters" onSubmit={apply}>
        <Field label="Case">
          {(id) => (
            <select id={id} value={draft.caseId} onChange={(e) => setDraft({ ...draft, caseId: e.target.value })}>
              <option value="">every case</option>
              {(cases.data ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.label}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="User name (exact)">{(id) => <input id={id} value={draft.actor} onChange={(e) => setDraft({ ...draft, actor: e.target.value })} />}</Field>
        <Field label="Action begins with" hint="For example span. or auth.login">
          {(id) => <input id={id} value={draft.action} onChange={(e) => setDraft({ ...draft, action: e.target.value })} />}
        </Field>
        <button type="submit" className="btn">
          Apply filters
        </button>
      </form>
      <QueryView query={log} what="the audit log" isEmpty={(d) => d.items.length === 0} empty="No audit row matches these filters.">
        {(d) => (
          <>
            <DataTable rows={d.items} columns={auditColumns} rowKey={(r) => r.id} caption="Audit log, newest first" noun="rows" filterLabel="Filter the rows of this page" pageSize={0} sortable={false} prefsKey="audit" onRowClick={(r) => (r.before === null && r.after === null ? undefined : setOpen(r))} />
            <div className="row">
              <button type="button" className="btn btn-small" disabled={cursors.length <= 1} onClick={() => setCursors((c) => c.slice(0, -1))}>
                <Icon name="chevronLeft" /> Newer
              </button>
              <span className="muted">Page {cursors.length}</span>
              <button type="button" className="btn btn-small" disabled={d.next_before_id === null} onClick={() => d.next_before_id !== null && setCursors((c) => [...c, d.next_before_id])}>
                Older <Icon name="chevronRight" />
              </button>
            </div>
          </>
        )}
      </QueryView>
      {open && (
        <Dialog title={`Audit row ${open.id}: ${open.action}`} onClose={() => setOpen(null)} wide>
          <p className="small">
            {formatDateTime(open.at)} · {open.actor} ({text(open.actor_role)}) · {text(open.entity)} {open.entity_id ?? ""} · request {text(open.request_id)}
          </p>
          <div className="diff">
            <JsonBlock label="Before" value={open.before} />
            <JsonBlock label="After" value={open.after} />
          </div>
        </Dialog>
      )}
    </Section>
  );
}
