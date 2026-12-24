import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { fetchMe, signIn as openSession, signOut as closeSession } from "../api/admin";
import { getToken, setToken } from "../api/client";
import { ROLES } from "../api/types";
import type { Role, User } from "../api/types";
import { useI18n } from "../i18n";

type SessionState = {
  user: User | null;
  ready: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  can: (role: Role) => boolean;
};

const SessionContext = createContext<SessionState | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const { setLocale } = useI18n();
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(getToken() === null);

  useEffect(() => {
    const forget = () => setUser(null);
    window.addEventListener("larkspur:signed-out", forget);
    if (getToken()) {
      fetchMe()
        .then(setUser, forget)
        .finally(() => setReady(true));
    }
    return () => window.removeEventListener("larkspur:signed-out", forget);
  }, []);

  const signIn = useCallback(
    async (email: string, password: string) => {
      const session = await openSession(email, password);
      setToken(session.token);
      setLocale(session.user.locale);
      setUser(session.user);
    },
    [setLocale],
  );

  const signOut = useCallback(async () => {
    // The local session ends even if the server cannot be told.
    await closeSession().catch(() => undefined);
    setToken(null);
    setUser(null);
  }, []);

  const value = useMemo<SessionState>(() => {
    const can = (role: Role) => user !== null && ROLES.indexOf(user.role) >= ROLES.indexOf(role);
    return { user, ready, signIn, signOut, can };
  }, [user, ready, signIn, signOut]);

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionState {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession needs a SessionProvider above it");
  return value;
}
