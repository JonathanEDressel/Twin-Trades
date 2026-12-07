import { create } from 'zustand';

/**
 * Step-up re-authentication. When the API answers STEP_UP_REQUIRED, the API
 * client calls `requestStepUp()`, which shows <StepUpModal /> and waits for the
 * user to re-enter their password. The resulting token is kept in memory only
 * (never persisted) until it expires.
 */
interface StepUpState {
  visible: boolean;
  token: string | null;
  expiresAt: number;
  pending: Array<(token: string | null) => void>;
  open: () => Promise<string | null>;
  complete: (token: string, expiresInSeconds: number) => void;
  cancel: () => void;
  clear: () => void;
}

export const useStepUpStore = create<StepUpState>((set, get) => ({
  visible: false,
  token: null,
  expiresAt: 0,
  pending: [],

  open: () =>
    new Promise((resolve) => {
      set((s) => ({ visible: true, pending: [...s.pending, resolve] }));
    }),

  complete: (token, expiresInSeconds) => {
    // Renew a few seconds early so a request never goes out with a token about to lapse.
    const expiresAt = Date.now() + Math.max(0, expiresInSeconds - 10) * 1000;
    get().pending.forEach((resolve) => resolve(token));
    set({ visible: false, token, expiresAt, pending: [] });
  },

  cancel: () => {
    get().pending.forEach((resolve) => resolve(null));
    set({ visible: false, pending: [] });
  },

  clear: () => {
    get().pending.forEach((resolve) => resolve(null));
    set({ visible: false, token: null, expiresAt: 0, pending: [] });
  },
}));

/** A still-valid step-up token, or one obtained by prompting the user (null if cancelled). */
export async function requestStepUp(): Promise<string | null> {
  const { token, expiresAt, open } = useStepUpStore.getState();
  if (token && Date.now() < expiresAt) return token;
  return open();
}
