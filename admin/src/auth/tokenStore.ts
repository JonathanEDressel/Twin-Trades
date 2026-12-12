/**
 * The session's tokens, in memory only: never Web Storage, IndexedDB or cookies.
 * A reload or a closed tab ends the session (the server's refresh token is then
 * unused and expires; signing out revokes it).
 */
export interface Tokens {
  access: string;
  refresh: string;
}

type Listener = (tokens: Tokens | null, reason?: SessionEndReason) => void;
export type SessionEndReason = 'signed_out' | 'expired' | 'idle';

let current: Tokens | null = null;
const listeners = new Set<Listener>();

export const tokenStore = {
  get(): Tokens | null {
    return current;
  },
  set(tokens: Tokens): void {
    current = { access: tokens.access, refresh: tokens.refresh };
    listeners.forEach((l) => l(current));
  },
  clear(reason: SessionEndReason = 'signed_out'): void {
    const had = current !== null;
    current = null;
    if (had) listeners.forEach((l) => l(null, reason));
  },
  subscribe(listener: Listener): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
};

/**
 * Read (not verify) the access token's claims, to route the UI: the
 * change-password-only scope and the role. The server checks every request;
 * nothing here grants access.
 */
export function readClaims(access: string): { role?: string; scope?: string; exp?: number } {
  try {
    const part = access.split('.')[1];
    const json = atob(part.replace(/-/g, '+').replace(/_/g, '/').padEnd(Math.ceil(part.length / 4) * 4, '='));
    const claims = JSON.parse(json);
    return typeof claims === 'object' && claims ? claims : {};
  } catch {
    return {};
  }
}

/** The server said this session lost (or never had) its two-factor check. */
const mfaListeners = new Set<() => void>();
export const mfaEvents = {
  emit(): void {
    mfaListeners.forEach((l) => l());
  },
  subscribe(listener: () => void): () => void {
    mfaListeners.add(listener);
    return () => mfaListeners.delete(listener);
  },
};
