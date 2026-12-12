import axios, { AxiosInstance, AxiosRequestConfig, InternalAxiosRequestConfig } from 'axios';
import { router } from 'expo-router';
import { ApiError } from './errors';
import { getAccessToken, getRefreshToken, saveTokens, clearTokens } from '@/services/keychain';
import { AuthToken } from '@/models/AuthToken';
import { useAuthStore } from '@/stores/authStore';

// Set per build (eas.json environments / EAS env vars). Only development builds fall
// back to a local server; a release build without an https address sends nothing.
export const BASE_URL = process.env.EXPO_PUBLIC_API_URL ?? (__DEV__ ? 'http://localhost:8000' : '');
const API_MISCONFIGURED = !__DEV__ && !BASE_URL.startsWith('https://');

/** A full URL for a path the API itself serves (e.g. /congress/photos/X000000). */
export function apiAssetUrl(path: string | null | undefined): string | null {
  if (!path || !path.startsWith('/') || path.startsWith('//')) return null;
  return `${BASE_URL}${path}`;
}

// A 401 from these means "wrong credentials", not "session expired", so they
// must never trigger a token refresh or a forced sign-out.
const NO_REFRESH_PATHS = [
  '/auth/login',
  '/auth/register',
  '/auth/refresh',
  '/auth/forgot-password',
  '/auth/reset-password',
];

type RetriableConfig = AxiosRequestConfig & { _retry?: boolean };

let refreshInFlight: Promise<string> | null = null;

const apiClient: AxiosInstance = axios.create({
  baseURL: BASE_URL,
  headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
  timeout: 15000,
});

apiClient.interceptors.request.use(async (config: InternalAxiosRequestConfig) => {
  if (API_MISCONFIGURED) {
    throw new ApiError('INVALID_URL', 'This build of the app has no server address. Please update the app.');
  }
  const token = await getAccessToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

/** Sign the user out locally and send them to the login screen. */
export async function endSession(): Promise<void> {
  await clearTokens();
  useAuthStore.getState().clearAuth();
  router.replace('/(auth)/login');
}

/** One refresh at a time; concurrent 401s wait for the same result (or failure). */
function refreshAccessToken(): Promise<string> {
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      const refreshToken = await getRefreshToken();
      if (!refreshToken) {
        throw new ApiError('TOKEN_MISSING', 'Session expired. Please log in again.');
      }
      const { data } = await axios.post<AuthToken>(`${BASE_URL}/auth/refresh`, {
        refresh_token: refreshToken,
      });
      await saveTokens(data.access_token, data.refresh_token);
      return data.access_token;
    })().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

function isNoRefreshPath(url: string | undefined): boolean {
  return !!url && NO_REFRESH_PATHS.some((p) => url.endsWith(p));
}

// The server stores times in UTC, but MySQL hands them back without a zone, so they
// arrive as "2026-12-08T23:17:41". JavaScript would read that as local time; mark
// zone-less timestamps as UTC once, here, so every screen shows the right time.
const NAIVE_TIMESTAMP = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$/;

export function markTimestampsUtc<T>(value: T): T {
  if (typeof value === 'string') {
    return (NAIVE_TIMESTAMP.test(value) ? `${value}Z` : value) as T;
  }
  if (Array.isArray(value)) {
    for (let i = 0; i < value.length; i++) value[i] = markTimestampsUtc(value[i]);
    return value;
  }
  if (value && typeof value === 'object') {
    const obj = value as Record<string, unknown>;
    for (const key of Object.keys(obj)) obj[key] = markTimestampsUtc(obj[key]);
  }
  return value;
}

apiClient.interceptors.response.use(
  (response) => {
    if (response.data && typeof response.data === 'object') markTimestampsUtc(response.data);
    return response;
  },
  async (error) => {
    const originalRequest: RetriableConfig = error.config ?? {};
    const status: number | undefined = error.response?.status;

    // Expired access token: refresh once, then replay the request.
    if (status === 401 && !originalRequest._retry && !isNoRefreshPath(originalRequest.url)) {
      originalRequest._retry = true;
      let newToken: string;
      try {
        newToken = await refreshAccessToken();
      } catch {
        await endSession();
        throw new ApiError('UNAUTHORIZED', 'Your session has ended. Please log in again.', 401);
      }
      originalRequest.headers = { ...originalRequest.headers, Authorization: `Bearer ${newToken}` };
      return apiClient(originalRequest);
    }

    if (error.response) {
      throw ApiError.fromResponse(error.response.status, error.response.data);
    }
    if (error.request) {
      throw new ApiError('NETWORK_ERROR', 'Network error. Check your connection.');
    }
    throw new ApiError('SERVER_ERROR', error.message ?? 'An unexpected error occurred.');
  }
);

export default apiClient;
