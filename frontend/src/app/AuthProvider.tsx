import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { api, tokenStore } from '@/lib/api';
import type { Role, TokenResponse, UserSummary } from '@/lib/types';

type Status = 'loading' | 'authenticated' | 'anonymous';

interface AuthContextValue {
  status: Status;
  user: UserSummary | null;
  signIn: (email: string, password: string, organization?: string) => Promise<void>;
  signOut: () => Promise<void>;
  /** Persist a rotated token (e.g. after a password change) and refresh the profile. */
  updateSession: (session: TokenResponse) => void;
  /** Client-side affordance only: the backend still enforces every role. */
  can: (...roles: Role[]) => boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>(() => (tokenStore.read() ? 'loading' : 'anonymous'));
  const [user, setUser] = useState<UserSummary | null>(null);

  useEffect(() => {
    let cancelled = false;
    if (!tokenStore.read()) {
      setStatus('anonymous');
      return () => {
        cancelled = true;
      };
    }
    api.auth
      .me()
      .then((profile) => {
        if (cancelled) return;
        setUser(profile);
        setStatus('authenticated');
      })
      .catch(() => {
        if (cancelled) return;
        tokenStore.clear();
        setUser(null);
        setStatus('anonymous');
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const updateSession = useCallback((session: TokenResponse) => {
    tokenStore.write(session.access_token);
    setUser(session.user);
    setStatus('authenticated');
  }, []);

  const signIn = useCallback(
    async (email: string, password: string, organization?: string) => {
      const result = await api.auth.login(email, password, organization);
      updateSession(result);
    },
    [updateSession],
  );

  const signOut = useCallback(async () => {
    try {
      await api.auth.logout();
    } catch {
      // A revoked or expired session is still a signed-out session.
    }
    tokenStore.clear();
    setUser(null);
    setStatus('anonymous');
  }, []);

  const can = useCallback(
    (...roles: Role[]) => {
      if (!user) return false;
      if (user.roles.includes('admin')) return true;
      return roles.some((role) => user.roles.includes(role));
    },
    [user],
  );

  const value = useMemo<AuthContextValue>(
    () => ({ status, user, signIn, signOut, updateSession, can }),
    [status, user, signIn, signOut, updateSession, can],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used inside <AuthProvider>.');
  return context;
}
