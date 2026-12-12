import { ApiError } from '@shared/services/api/errors';
import { markTimestampsUtc } from '@shared/services/api/timestamps';
import type { AuthToken } from '@shared/models/AuthToken';
import { API_MISCONFIGURED, API_URL } from '@/config';
import { mfaEvents, tokenStore } from '@/auth/tokenStore';

// A 401 from these means "wrong credentials", not "session expired": never refresh.
const NO_REFRESH_PATHS = ['/auth/login', '/auth/refresh', '/auth/forgot-password', '/auth/reset-password'];
const TIMEOUT_MS = 20_000;

type Params = Record<string, string | number | boolean | null | undefined>;

export interface RequestOptions {
  params?: Params;
  body?: unknown;
  /** X-Step-Up-Token for destructive admin actions (single use, from /auth/step-up). */
  stepUpToken?: string;
  /** Send without the access token (login, refresh). */
  anonymous?: boolean;
  signal?: AbortSignal;
}

let refreshInFlight: Promise<void> | null = null;

function buildUrl(path: string, params?: Params): string {
  const url = new URL(API_URL + path);
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value === undefined || value === null || value === '') continue;
    url.searchParams.set(key, String(value));
  }
  return url.toString();
}

async function send(method: string, path: string, opts: RequestOptions, accessToken: string | null): Promise<Response> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json';
  if (accessToken && !opts.anonymous) headers.Authorization = `Bearer ${accessToken}`;
  if (opts.stepUpToken) headers['X-Step-Up-Token'] = opts.stepUpToken;

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  opts.signal?.addEventListener('abort', () => controller.abort(), { once: true });
  try {
    return await fetch(buildUrl(path, opts.params), {
      method,
      headers,
      body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
      credentials: 'omit', // no cookies, ever
      cache: 'no-store',
      referrerPolicy: 'no-referrer',
      redirect: 'error',
      signal: controller.signal,
    });
  } catch {
    if (opts.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
    throw new ApiError('NETWORK_ERROR', "Can't reach the server. Check your connection and try again.");
  } finally {
    clearTimeout(timer);
  }
}

async function readBody(res: Response): Promise<unknown> {
  if (res.status === 204) return null;
  const type = res.headers.get('content-type') ?? '';
  if (!type.includes('application/json')) return null;
  try {
    return markTimestampsUtc(await res.json());
  } catch {
    return null;
  }
}

/** One refresh at a time; concurrent 401s wait for the same result. */
function refreshTokens(): Promise<void> {
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      const tokens = tokenStore.get();
      if (!tokens) throw new ApiError('TOKEN_MISSING', 'Your session has ended. Please sign in again.');
      const res = await send('POST', '/auth/refresh', { body: { refresh_token: tokens.refresh }, anonymous: true }, null);
      if (!res.ok) throw ApiError.fromResponse(res.status, await readBody(res));
      const data = (await readBody(res)) as AuthToken;
      tokenStore.set({ access: data.access_token, refresh: data.refresh_token });
    })().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

export async function request<T>(method: string, path: string, opts: RequestOptions = {}): Promise<T> {
  if (API_MISCONFIGURED) {
    throw new ApiError('INVALID_URL', 'This build has no https API address configured.');
  }
  let res = await send(method, path, opts, tokenStore.get()?.access ?? null);

  // Expired access token: refresh once, then replay. A failed refresh ends the session.
  if (res.status === 401 && !opts.anonymous && tokenStore.get() && !NO_REFRESH_PATHS.includes(path)) {
    try {
      await refreshTokens();
    } catch {
      tokenStore.clear('expired');
      throw new ApiError('UNAUTHORIZED', 'Your session has ended. Please sign in again.', 401);
    }
    res = await send(method, path, opts, tokenStore.get()?.access ?? null);
  }

  const body = await readBody(res);
  if (!res.ok) {
    const error = ApiError.fromResponse(res.status, body);
    const requestId = res.headers.get('x-request-id');
    if (requestId) error.data = { request_id: requestId, ...(error.data ?? {}) };
    if (error.serverCode === 'MFA_REQUIRED' || error.serverCode === 'MFA_ENROLL_REQUIRED') mfaEvents.emit();
    throw error;
  }
  return body as T;
}

export const api = {
  get: <T>(path: string, opts?: RequestOptions) => request<T>('GET', path, opts),
  post: <T>(path: string, body?: unknown, opts?: RequestOptions) => request<T>('POST', path, { ...opts, body }),
  put: <T>(path: string, body?: unknown, opts?: RequestOptions) => request<T>('PUT', path, { ...opts, body }),
  patch: <T>(path: string, body?: unknown, opts?: RequestOptions) => request<T>('PATCH', path, { ...opts, body }),
  delete: <T>(path: string, opts?: RequestOptions) => request<T>('DELETE', path, opts),
};

/** The API's own code (STEP_UP_REQUIRED, MFA_REQUIRED, ...) if it sent one. */
export function serverCode(error: unknown): string | undefined {
  return error instanceof ApiError ? error.serverCode : undefined;
}

/**
 * What to show for an error. Server messages for 4xx are written for people;
 * anything else is generic, with the request ID to quote. Stack traces never
 * leave the server.
 */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    const requestId = typeof error.data?.request_id === 'string' ? error.data.request_id : undefined;
    const ref = requestId ? ` (reference ${requestId})` : '';
    if (error.code === 'NETWORK_ERROR' || error.code === 'INVALID_URL') return error.message;
    if (error.code === 'RATE_LIMITED') return 'Too many requests. Please wait a minute and try again.';
    if (error.statusCode && error.statusCode >= 400 && error.statusCode < 500) {
      return error.userMessage;
    }
    return `Something went wrong. Please try again${ref}.`;
  }
  return 'Something went wrong. Please try again.';
}
