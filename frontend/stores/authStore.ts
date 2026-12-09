import { create } from 'zustand';
import { User } from '@/models/User';
import { queryClient } from '@/services/queryClient';

const HOME = '/(app)/(tabs)/';

interface AuthState {
  user: User | null;
  isAuthenticated: boolean;
  isForceChangePassword: boolean;
  /** True once the launch check (stored token → /users/me) has finished. */
  hydrated: boolean;
  /** The screen someone opened before they had to sign in (a deep link). */
  returnTo: string | null;
  setUser: (user: User) => void;
  setForceChangePassword: (value: boolean) => void;
  setHydrated: () => void;
  setReturnTo: (path: string | null) => void;
  /** Where to go after signing in: the saved deep link once, else Home. */
  takeReturnTo: () => string;
  clearAuth: () => void;
}

export const useAuthStore = create<AuthState>((set, get) => ({
  user: null,
  isAuthenticated: false,
  isForceChangePassword: false,
  hydrated: false,
  returnTo: null,

  setUser: (user) => {
    const previous = get().user;
    if (previous && previous.id !== user.id) queryClient.clear();
    set({ user, isAuthenticated: true, isForceChangePassword: false });
  },

  setForceChangePassword: (value) => set({ isForceChangePassword: value }),

  setHydrated: () => set({ hydrated: true }),

  setReturnTo: (path) => set({ returnTo: path }),

  takeReturnTo: () => {
    const path = get().returnTo;
    set({ returnTo: null });
    return path ?? HOME;
  },

  clearAuth: () => {
    queryClient.clear();
    set({ user: null, isAuthenticated: false, isForceChangePassword: false });
  },
}));
