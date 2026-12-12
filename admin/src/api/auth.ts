import type { AuthToken, ChangePasswordPayload, LoginPayload } from '@shared/models/AuthToken';
import type { User } from '@shared/models/User';
import type { MfaSetup, MfaStatus, StepUpResult } from '@/models/Auth';
import { api } from './client';

export const login = (payload: LoginPayload) => api.post<AuthToken>('/auth/login', payload, { anonymous: true });
export const changePassword = (payload: ChangePasswordPayload) => api.post<AuthToken>('/auth/change-password', payload);
export const fetchMe = () => api.get<User>('/users/me');
export const fetchMfaStatus = () => api.get<MfaStatus>('/auth/mfa/status');
export const startTotpSetup = () => api.post<MfaSetup>('/auth/mfa/totp/setup');
export const confirmTotp = (code: string) =>
  api.post<AuthToken & { recovery_codes: string[] }>('/auth/mfa/totp/confirm', { code });
export const verifyMfa = (body: { code: string } | { recovery_code: string }) =>
  api.post<AuthToken>('/auth/mfa/verify', body);
export const requestStepUp = (code: string) => api.post<StepUpResult>('/auth/step-up', { code });
/** Revokes this session (its refresh-token family) on the server. */
export const logout = (refreshToken: string) => api.post<void>('/auth/logout', { refresh_token: refreshToken });
