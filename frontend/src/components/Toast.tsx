import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Icon } from "./icons";

export interface ToastItem {
  id: number;
  text: string;
  tone: "ok" | "error";
}

type Show = (text: string, tone?: ToastItem["tone"]) => void;

const ToastContext = createContext<Show | null>(null);
const LIFE_MS = 6000;

/**
 * Short messages that confirm an action the server has accepted ("Span confirmed"). They are announced to
 * screen readers, can be closed by hand and go away by themselves. A refusal is never shown only as a
 * toast: it stays on the screen beside the control that caused it.
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const nextId = useRef(1);
  const timers = useRef(new Map<number, ReturnType<typeof setTimeout>>());

  const close = useCallback((id: number) => {
    setItems((list) => list.filter((t) => t.id !== id));
    const timer = timers.current.get(id);
    if (timer) clearTimeout(timer);
    timers.current.delete(id);
  }, []);

  const show = useCallback<Show>(
    (text, tone = "ok") => {
      const id = nextId.current++;
      setItems((list) => [...list.slice(-3), { id, text, tone }]);
      timers.current.set(
        id,
        setTimeout(() => close(id), LIFE_MS),
      );
    },
    [close],
  );

  useEffect(() => {
    const all = timers.current;
    return () => all.forEach((t) => clearTimeout(t));
  }, []);

  const value = useMemo(() => show, [show]);
  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={`toast${t.tone === "error" ? " toast-error" : ""}`}>
            <Icon name={t.tone === "error" ? "alert" : "check"} />
            <span className="toast-text">{t.text}</span>
            <button type="button" aria-label="Close this message" onClick={() => close(t.id)}>
              <Icon name="close" />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

const NOOP: Show = () => undefined;

/** Outside a ToastProvider (a component rendered alone in a test) the message is simply not shown. */
export function useToast(): Show {
  return useContext(ToastContext) ?? NOOP;
}
