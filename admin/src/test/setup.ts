import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterAll, afterEach, beforeAll } from 'vitest';
import { resetState, server } from './server';
import { tokenStore } from '@/auth/tokenStore';

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
afterEach(() => {
  cleanup();
  server.resetHandlers();
  resetState();
  tokenStore.clear();
  window.history.replaceState(null, '', '/');
});
afterAll(() => server.close());
