/** Public build-time settings (VITE_*). Nothing here is secret. */
export const APP_ENV = import.meta.env.VITE_APP_ENV ?? (import.meta.env.DEV ? 'development' : 'production');

const raw = (import.meta.env.VITE_API_URL ?? (import.meta.env.DEV ? 'http://localhost:8000' : '')).replace(/\/+$/, '');

/** The API origin. Outside development it must be https, or nothing is sent. */
export const API_URL = raw;
export const API_MISCONFIGURED = APP_ENV !== 'development' && !raw.startsWith('https://');

/** Sign out after this long without input. */
export const IDLE_TIMEOUT_MS = 15 * 60 * 1000;
/** Warn this long before the idle sign-out. */
export const IDLE_WARNING_MS = 60 * 1000;
