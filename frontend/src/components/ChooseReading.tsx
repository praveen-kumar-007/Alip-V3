import { useId, useState } from "react";
import * as ep from "../api/endpoints";
import type { Disagreement } from "../api/types";
import { Badge, ErrorNote, useWrite } from "./ui";

/**
 * One place where two readings of a page differ. A reviewer says what the page really shows:
 * reading 1, reading 2, or their own typing. The machine readings themselves are never changed.
 */
export function ChooseReading({ d, canWrite, onHover }: { d: Disagreement; canWrite: boolean; onHover?: (id: number | null) => void }) {
  const [typed, setTyped] = useState("");
  const inputId = useId();
  const choose = useWrite((reading: string) => ep.chooseReading(d.id, reading));
  const decided = d.chosen_reading !== null;

  return (
    <div className={`disagreement${d.is_digit ? " disagreement-digit" : ""}`} onMouseEnter={() => onHover?.(d.id)} onMouseLeave={() => onHover?.(null)}>
      <div className="row">
        {d.is_digit ? <Badge tone="bad">number</Badge> : <Badge tone="neutral">word</Badge>}
        <span>
          Reading 1 ({d.engine_1 ?? "engine not stated"}): <strong className="reading">{d.reading_1}</strong>
        </span>
        <span>
          Reading 2 ({d.engine_2 ?? "engine not stated"}): <strong className="reading">{d.reading_2}</strong>
        </span>
      </div>
      {decided ? (
        <p className="decided">
          <Badge tone="ok">chosen</Badge> <strong className="reading">{d.chosen_reading}</strong> by {d.resolved_by ?? "not stated"}
        </p>
      ) : (
        <p className="muted">No reading chosen yet.</p>
      )}
      {canWrite && (
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault();
            if (typed.trim()) choose.mutate(typed.trim());
          }}
        >
          <button type="button" className="btn btn-small" disabled={choose.isPending} onClick={() => choose.mutate(d.reading_1)}>
            Reading 1 is right
          </button>
          <button type="button" className="btn btn-small" disabled={choose.isPending} onClick={() => choose.mutate(d.reading_2)}>
            Reading 2 is right
          </button>
          <label htmlFor={inputId} className="inline-label">
            or type what the page shows
          </label>
          <input id={inputId} className="input-small" value={typed} maxLength={200} onChange={(e) => setTyped(e.target.value)} />
          <button type="submit" className="btn btn-small" disabled={choose.isPending || !typed.trim()}>
            Use typed reading
          </button>
        </form>
      )}
      <ErrorNote error={choose.error} />
    </div>
  );
}
