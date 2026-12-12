import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiError, setUnauthorizedHandler } from "./api/client";
import * as ep from "./api/endpoints";
import type { User } from "./api/types";
import { roleAtLeast } from "./lib/format";

interface AuthState {
  /** "loading" until /auth/me has answered once. */
  phase: "loading" | "in" | "out";
  user: User | null;
  startError: ApiError | null;
  signIn: (username: string, password: string) => Promise<User>;
  signOut: () => Promise<void>;
  /** After a password change the server ends every session: forget the user locally too. */
  forget: () => void;
  canWrite: boolean;
  isAdmin: boolean;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [phase, setPhase] = useState<AuthState["phase"]>("loading");
  const [user, setUser] = useState<User | null>(null);
  const [startError, setStartError] = useState<ApiError | null>(null);

  const forget = useCallback(() => {
    setUser(null);
    setPhase("out");
    queryClient.clear(); // nothing of one user's session may be shown to the next
  }, [queryClient]);

  useEffect(() => {
    setUnauthorizedHandler(forget);
    let cancelled = false;
    ep.me()
      .then((session) => {
        if (cancelled) return;
        setUser(session.user);
        setPhase("in");
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status !== 401) setStartError(err);
        setPhase("out");
      });
    return () => {
      cancelled = true;
      setUnauthorizedHandler(null);
    };
  }, [forget]);

  const signIn = useCallback(async (username: string, password: string) => {
    const session = await ep.login(username, password);
    setStartError(null);
    setUser(session.user);
    setPhase("in");
    return session.user;
  }, []);

  const signOut = useCallback(async () => {
    try {
      await ep.logout();
    } catch {
      // the session may already be gone; either way this browser forgets it
    }
    forget();
  }, [forget]);

  const value = useMemo<AuthState>(
    () => ({
      phase,
      user,
      startError,
      signIn,
      signOut,
      forget,
      canWrite: roleAtLeast(user?.role, "reviewer"),
      isAdmin: roleAtLeast(user?.role, "administrator"),
    }),
    [phase, user, startError, signIn, signOut, forget],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
