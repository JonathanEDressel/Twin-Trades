import * as React from 'react';
import { useQueryClient } from '@tanstack/react-query';
import type { User } from '@shared/models/User';
import type { AuthToken } from '@shared/models/AuthToken';
import type { MfaStatus } from '@/models/Auth';
import * as authApi from '@/api/auth';
import { errorMessage } from '@/api/client';
import { mfaEvents, readClaims, tokenStore, type SessionEndReason } from './tokenStore';
import { useIdleTimer } from './useIdleTimer';

export type Stage =
  | 'signedOut'
  | 'loading'
  | 'changePassword'
  | 'enroll'
  | 'verify'
  | 'ready';

const ADMIN_ROLES = new Set(['admin', 'ultimate_admin']);

const END_NOTICES: Record<SessionEndReason, string | null> = {
  signed_out: null,
  expired: 'Your session ended. Please sign in again.',
  idle: 'You were signed out after 15 minutes without activity.',
};

interface AuthValue {
  stage: Stage;
  user: User | null;
  mfa: MfaStatus | null;
  notice: string | null;
  isSiteAdmin: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  /** After change-password, 2FA enrolment or verification: the server issued a new pair. */
  acceptTokens: (tokens: AuthToken, opts?: { holdStage?: boolean }) => Promise<void>;
  /** Re-run the checks (role, 2FA) and move to the right stage. */
  resolve: () => Promise<void>;
  signOut: (reason?: SessionEndReason) => Promise<void>;
  idleWarning: boolean;
  stayActive: () => void;
}

const AuthContext = React.createContext<AuthValue | null>(null);

export function useAuth(): AuthValue {
  const value = React.useContext(AuthContext);
  if (!value) throw new Error('useAuth outside AuthProvider');
  return value;
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const [stage, setStage] = React.useState<Stage>(tokenStore.get() ? 'loading' : 'signedOut');
  const [user, setUser] = React.useState<User | null>(null);
  const [mfa, setMfa] = React.useState<MfaStatus | null>(null);
  const [notice, setNotice] = React.useState<string | null>(null);

  // Whenever the tokens go away (sign-out, failed refresh, idle), drop everything held.
  React.useEffect(
    () =>
      tokenStore.subscribe((tokens, reason) => {
        if (tokens) return;
        queryClient.clear();
        setUser(null);
        setMfa(null);
        setStage('signedOut');
        setNotice(reason ? END_NOTICES[reason] : null);
      }),
    [queryClient],
  );

  const signOut = React.useCallback(async (reason: SessionEndReason = 'signed_out') => {
    const tokens = tokenStore.get();
    if (tokens) {
      try {
        await authApi.logout(tokens.refresh); // revokes the session server-side
      } catch {
        // The session may already be gone; local sign-out still happens.
      }
    }
    tokenStore.clear(reason);
  }, []);

  const resolve = React.useCallback(async () => {
    const tokens = tokenStore.get();
    if (!tokens) {
      setStage('signedOut');
      return;
    }
    if (readClaims(tokens.access).scope === 'change_password_only') {
      setStage('changePassword');
      return;
    }
    setStage((s) => (s === 'ready' ? s : 'loading'));
    try {
      const me = await authApi.fetchMe();
      if (!ADMIN_ROLES.has(me.role)) {
        await signOut();
        setNotice("This account doesn't have access to the admin dashboard.");
        return;
      }
      const status = await authApi.fetchMfaStatus();
      setUser(me);
      setMfa(status);
      setStage(!status.enrolled ? 'enroll' : !status.verified ? 'verify' : 'ready');
    } catch (e) {
      if (!tokenStore.get()) return; // the session ended; the listener above handled it
      await signOut();
      setNotice(errorMessage(e));
    }
  }, [signOut]);

  // Tokens already present at mount (not after a reload: they live in memory): check them.
  React.useEffect(() => {
    // An async check against the server (external state), run once.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (tokenStore.get()) void resolve();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, on mount
  }, []);

  // A request answered MFA_REQUIRED (e.g. the 12-hour 2FA session ran out): check again.
  React.useEffect(() => mfaEvents.subscribe(() => void resolve()), [resolve]);

  const signIn = React.useCallback(
    async (email: string, password: string) => {
      setNotice(null);
      const tokens = await authApi.login({ email, password });
      tokenStore.set({ access: tokens.access_token, refresh: tokens.refresh_token });
      await resolve();
    },
    [resolve],
  );

  const acceptTokens = React.useCallback(
    async (tokens: AuthToken, opts?: { holdStage?: boolean }) => {
      tokenStore.set({ access: tokens.access_token, refresh: tokens.refresh_token });
      if (!opts?.holdStage) await resolve();
    },
    [resolve],
  );

  const signedIn = stage !== 'signedOut';
  const { warning: idleWarning, stayActive } = useIdleTimer(signedIn, () => void signOut('idle'));

  const value = React.useMemo<AuthValue>(
    () => ({
      stage,
      user,
      mfa,
      notice,
      isSiteAdmin: user?.role === 'ultimate_admin',
      signIn,
      acceptTokens,
      resolve,
      signOut,
      idleWarning,
      stayActive,
    }),
    [stage, user, mfa, notice, signIn, acceptTokens, resolve, signOut, idleWarning, stayActive],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
