import { QueryClient } from '@tanstack/react-query';

/** The app's one query cache. Cleared whenever someone signs out (see authStore.clearAuth),
 * so the next person on this device never sees the last one's data. */
export const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, staleTime: 30_000 } },
});
