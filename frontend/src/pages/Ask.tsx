/**
 * Ask ALIP (decision D-38): the chat of ALIP v2, on v3's record only. The answer is written by the server as a job and
 * read here as Server-Sent Events; closing the page does not stop it, and coming back to the conversation shows it.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, buildUrl, csrfHeaders, notifyUnauthorized } from "../api/client";
import { Icon, type IconName } from "../components/icons";
import { CopyButton, ErrorNote } from "../components/ui";
import { Markdown } from "../lib/markdown";

interface Conversation {
  id: number;
  title: string;
  case_id: number | null;
  case_label: string | null;
  updated_at: string;
}
interface Message {
  id?: number;
  role: "user" | "assistant";
  content: string;
  status?: string;
  steps?: string[];
  unverified?: string[];
}
interface Status {
  enabled: boolean;
  reason: string | null;
}
interface Pref {
  depth: string;
  choices: { key: string; label: string; about: string }[];
}
interface CaseChoice {
  id: number;
  label: string;
}

const STARTERS: { title: string; icon: IconName; text: string }[] = [
  { title: "What I have", icon: "pages", text: "What data and which documents do I have in this case? List every file and the papers in it with their pages." },
  { title: "Additional documents (M33)", icon: "inbox", text: "List the additional documents the police handed over later (M33), what each one is, and which seizure memo article each answers." },
  { title: "Not supplied", icon: "alert", text: "Which seized articles were not supplied to the defence? Memo by memo, with pages." },
  { title: "Brief me", icon: "law", text: "Give me a brief of this case: accused, offences, the prosecution story in date order, key witnesses and weak points." },
];

type Event = { type: string; [k: string]: unknown };

/** "6 Dec, 02:20" (this year) or "6 Dec 2025": short enough for the list of conversations. */
function when(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const sameYear = d.getFullYear() === new Date().getFullYear();
  return sameYear
    ? `${d.toLocaleDateString("en-IN", { day: "numeric", month: "short" })}, ${d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false })}`
    : d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

/** The thread with its last message (the answer being written) changed. */
function patchLast(m: Message[], patch: (last: Message) => Partial<Message>): Message[] {
  const last = m[m.length - 1];
  if (!last) return m;
  return [...m.slice(0, -1), { ...last, ...patch(last) }];
}

async function* readEvents(res: Response): AsyncGenerator<Event> {
  const reader = res.body?.getReader();
  if (!reader) return;
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let cut = buf.indexOf("\n\n");
    while (cut >= 0) {
      const block = buf.slice(0, cut);
      buf = buf.slice(cut + 2);
      const data = block
        .split("\n")
        .filter((l) => l.startsWith("data: "))
        .map((l) => l.slice(6))
        .join("");
      if (data) {
        try {
          yield JSON.parse(data) as Event;
        } catch {
          /* a broken line is skipped */
        }
      }
      cut = buf.indexOf("\n\n");
    }
  }
}

export function AskPage() {
  const params = useParams();
  const [search] = useSearchParams();
  const qc = useQueryClient();
  const fixedCase = Number(params.caseId ?? search.get("case") ?? 0) || null;
  const status = useQuery({ queryKey: ["assistant", "status"], queryFn: () => api.get<Status>("/assistant/status") });
  const cases = useQuery({ queryKey: ["assistant", "cases"], queryFn: () => api.get<CaseChoice[]>("/assistant/cases") });
  const pref = useQuery({ queryKey: ["assistant", "pref"], queryFn: () => api.get<Pref>("/assistant/preferences") });
  const convs = useQuery({ queryKey: ["assistant", "conversations"], queryFn: () => api.get<Conversation[]>("/assistant/conversations") });
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [caseId, setCaseId] = useState<number | null>(fixedCase);
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState<{ mid: number | null } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const abort = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const only = cases.data?.length === 1 ? cases.data[0] : undefined;
    if (!fixedCase && caseId === null && only) setCaseId(only.id);
  }, [cases.data, caseId, fixedCase]);
  useEffect(() => {
    bottom.current?.scrollIntoView?.({ block: "end" });
  }, [messages]);
  useEffect(() => () => abort.current?.abort(), []);

  const follow = useCallback(
    async (res: Response) => {
      let seq = 0;
      let text = "";
      for await (const ev of readEvents(res)) {
        if (typeof ev.seq === "number") seq = ev.seq;
        if (ev.type === "start") {
          setConversationId(ev.conversation_id as number);
          setBusy({ mid: ev.message_id as number });
        } else if (ev.type === "status") {
          setMessages((m) => patchLast(m, (last) => ({ steps: [...(last.steps ?? []), String(ev.text)] })));
        } else if (ev.type === "delta") {
          text += String(ev.text);
          setMessages((m) => patchLast(m, () => ({ content: text })));
        } else if (ev.type === "reset") {
          text = "";
          setMessages((m) => patchLast(m, () => ({ content: "" })));
        } else if (ev.type === "final") {
          const cit = (ev.citations ?? {}) as { unverified?: string[] };
          setMessages((m) =>
            patchLast(m, () => ({ id: ev.message_id as number, content: String(ev.content ?? ""), status: String(ev.status), unverified: cit.unverified })),
          );
        } else if (ev.type === "error") {
          setMessages((m) => patchLast(m, () => ({ content: String(ev.message ?? "The answer failed."), status: "error" })));
        }
      }
      return seq;
    },
    [],
  );

  const open = async (id: number) => {
    abort.current?.abort();
    setError(null);
    try {
      const d = await api.get<{ id: number; case_id: number | null; messages: (Message & { tools: number })[] }>(`/assistant/conversations/${id}`);
      setConversationId(d.id);
      setCaseId(d.case_id);
      setMessages(d.messages.map((m) => ({ id: m.id, role: m.role, content: m.content, status: m.status })));
      const running = [...d.messages].reverse().find((m) => m.role === "assistant" && m.status === "running");
      if (running?.id) {
        setBusy({ mid: running.id });
        const ctrl = new AbortController();
        abort.current = ctrl;
        const res = await fetch(buildUrl(`/assistant/messages/${running.id}/stream`, { after: 0 }), { credentials: "include", signal: ctrl.signal });
        await follow(res);
        setBusy(null);
        void qc.invalidateQueries({ queryKey: ["assistant", "conversations"] });
      } else setBusy(null);
    } catch (e) {
      if (!(e instanceof DOMException)) setError(e);
    }
  };

  const ask = async (q: string) => {
    const words = q.trim();
    if (!words || busy) return;
    setError(null);
    setQuestion("");
    setMessages((m) => [...m, { role: "user", content: words }, { role: "assistant", content: "", status: "running", steps: [] }]);
    setBusy({ mid: null });
    const ctrl = new AbortController();
    abort.current = ctrl;
    try {
      const res = await fetch(buildUrl("/assistant/chat"), {
        method: "POST",
        credentials: "include",
        signal: ctrl.signal,
        headers: { "Content-Type": "application/json", Accept: "text/event-stream", ...csrfHeaders() },
        body: JSON.stringify({ question: words, conversation_id: conversationId, case_id: caseId }),
      });
      if (!res.ok) {
        if (res.status === 401) notifyUnauthorized();
        let detail = `The server answered ${res.status}.`;
        try {
          detail = ((await res.json()) as { detail?: string }).detail ?? detail;
        } catch {
          /* keep the status */
        }
        throw new ApiError(res.status, detail);
      }
      await follow(res);
    } catch (e) {
      if (!(e instanceof DOMException && e.name === "AbortError")) {
        setError(e);
        setMessages((m) => m.slice(0, -1));
      }
    } finally {
      setBusy(null);
      void qc.invalidateQueries({ queryKey: ["assistant", "conversations"] });
    }
  };

  const stop = async () => {
    if (busy?.mid) await api.post(`/assistant/messages/${busy.mid}/stop`);
  };

  const fresh = () => {
    abort.current?.abort();
    setConversationId(null);
    setMessages([]);
    setBusy(null);
    setError(null);
    if (!fixedCase) setCaseId(cases.data?.length === 1 ? (cases.data[0]?.id ?? null) : null);
  };

  const remove = async (id: number) => {
    await api.del(`/assistant/conversations/${id}`);
    if (id === conversationId) fresh();
    void qc.invalidateQueries({ queryKey: ["assistant", "conversations"] });
  };

  const setDepth = async (depth: string) => {
    await api.put("/assistant/preferences", { depth });
    void qc.invalidateQueries({ queryKey: ["assistant", "pref"] });
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void ask(question);
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void ask(question);
    }
  };

  const off = status.data && !status.data.enabled;
  const caseName = cases.data?.find((c) => c.id === caseId)?.label;
  const depthNow = pref.data?.depth ?? "no_limit";
  const depthAbout = pref.data?.choices.find((c) => c.key === depthNow)?.about;
  return (
    <div className="ask">
      <div className="ask-layout">
        <aside className="ask-rail" aria-label="Conversations">
          <button type="button" className="btn btn-primary ask-new" onClick={fresh}>
            <Icon name="plus" /> New conversation
          </button>
          <div className="ask-rail-title">Recent conversations</div>
          {(convs.data ?? []).length === 0 ? (
            <p className="ask-rail-empty">Your questions and ALIP's answers are kept here.</p>
          ) : (
            <ul>
              {(convs.data ?? []).map((c) => (
                <li key={c.id} className={c.id === conversationId ? "active" : undefined}>
                  <button type="button" className="ask-conv" onClick={() => void open(c.id)} title={c.title}>
                    <span className="ask-conv-title">{c.title}</span>
                    <span className="ask-conv-meta">
                      {c.case_label ? `${c.case_label} · ` : ""}
                      {when(c.updated_at)}
                    </span>
                  </button>
                  <button type="button" className="ask-del" aria-label={`Remove ${c.title}`} title="Remove from the list" onClick={() => void remove(c.id)}>
                    <Icon name="close" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        <section className="ask-main">
          <header className="ask-head">
            <div className="ask-title">
              <span className="ask-mark" aria-hidden="true">
                <Icon name="chat" />
              </span>
              <div>
                <h1>Ask ALIP</h1>
                <p>Answers from the record of ALIP v3, every fact with its file and page.</p>
              </div>
            </div>
            <div className="ask-controls">
              <label className="ask-select">
                <span>Case</span>
                <select value={caseId ?? ""} disabled={!!fixedCase || !!busy} onChange={(e) => setCaseId(e.target.value ? Number(e.target.value) : null)}>
                  <option value="">Any case (ALIP asks which)</option>
                  {(cases.data ?? []).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.id}: {c.label}
                    </option>
                  ))}
                </select>
              </label>
              <div className="ask-depth" role="radiogroup" aria-label="Depth of answers" title={depthAbout}>
                <span>Depth</span>
                {(pref.data?.choices ?? []).map((c) => (
                  <button
                    key={c.key}
                    type="button"
                    role="radio"
                    aria-checked={c.key === depthNow}
                    className={c.key === depthNow ? "on" : undefined}
                    title={c.about}
                    disabled={!!busy}
                    onClick={() => void setDepth(c.key)}
                  >
                    {c.label}
                  </button>
                ))}
              </div>
            </div>
          </header>

          <div className="ask-thread" aria-live="polite">
            {off && (
              <div className="ask-note ask-note-warn">
                <Icon name="alert" /> {status.data?.reason ?? "Ask ALIP is not available on this server."}
              </div>
            )}
            {error !== null && <ErrorNote error={error} title="The question could not be answered" />}
            {messages.length === 0 && (
              <div className="ask-welcome">
                <span className="ask-welcome-mark" aria-hidden="true">
                  <Icon name="chat" large />
                </span>
                <h2>{caseName ? `What would you like to know about ${caseName}?` : "What would you like to know?"}</h2>
                <p>ALIP reads the papers of the case, the tables, the seizure list and the documents supplied, and answers like a senior advocate, with proof.</p>
                <div className="ask-starters">
                  {STARTERS.map((s) => (
                    <button key={s.title} type="button" className="ask-starter" disabled={!!off} onClick={() => void ask(s.text)}>
                      <span className="ask-starter-icon" aria-hidden="true">
                        <Icon name={s.icon} />
                      </span>
                      <span className="ask-starter-body">
                        <strong>{s.title}</strong>
                        <span>{s.text}</span>
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m, i) => (
              <div key={m.id ?? `n${i}`} className={`ask-msg ask-${m.role}`}>
                {m.role === "user" ? (
                  <div className="ask-bubble">{m.content}</div>
                ) : (
                  <>
                    <span className="ask-avatar" aria-hidden="true">
                      A
                    </span>
                    <div className="ask-answer">
                      <div className="ask-answer-head">
                        <strong>ALIP</strong>
                        {m.status === "running" && (
                          <span className="ask-working">
                            <span className="ask-dots" aria-hidden="true">
                              <i />
                              <i />
                              <i />
                            </span>
                            {m.steps?.length ? `Reading: ${m.steps[m.steps.length - 1]}` : "Thinking"}
                            {m.steps && m.steps.length > 1 && <em> · {m.steps.length} lookups</em>}
                          </span>
                        )}
                        {m.status === "stopped" && <span className="ask-tag">Stopped</span>}
                        {m.status === "error" && <span className="ask-tag ask-tag-bad">Not answered</span>}
                        {m.status !== "running" && m.content && (
                          <span className="ask-copy">
                            <CopyButton value={m.content} label="Copy" />
                          </span>
                        )}
                      </div>
                      {m.content ? <Markdown text={m.content} /> : m.status === "running" ? <div className="ask-skeleton" aria-hidden="true" /> : null}
                      {m.status === "stopped" && <p className="ask-foot">Stopped before the end. Reply “continue” to let ALIP finish.</p>}
                      {m.unverified && m.unverified.length > 0 && (
                        <p className="ask-foot ask-foot-warn">
                          {m.unverified.length} citation(s) could not be matched to a page ALIP read in this answer; they are marked [citation not verified].
                        </p>
                      )}
                    </div>
                  </>
                )}
              </div>
            ))}
            <div ref={bottom} />
          </div>

          <form className="ask-composer" onSubmit={submit}>
            <div className="ask-input">
              <label htmlFor="ask-q" className="sr-only">
                Your question
              </label>
              <textarea
                id="ask-q"
                rows={2}
                value={question}
                placeholder={caseName ? `Ask about ${caseName}, or ask for a draft…` : "Ask a question or ask for a draft…"}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={onKey}
                disabled={!!off}
              />
              {busy ? (
                <button type="button" className="ask-send ask-stop" onClick={() => void stop()} disabled={!busy.mid} aria-label="Stop" title="Stop">
                  <Icon name="stop" />
                </button>
              ) : (
                <button type="submit" className="ask-send" disabled={!question.trim() || !!off} aria-label="Ask" title="Ask (Enter)">
                  <Icon name="send" />
                </button>
              )}
            </div>
            <p className="ask-hint">Enter to ask · Shift + Enter for a new line · open any [file, p. N] link to check the page</p>
          </form>
        </section>
      </div>
    </div>
  );
}
