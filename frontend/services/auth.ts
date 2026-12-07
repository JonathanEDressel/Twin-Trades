import apiClient from '@/services/api/client';
import { endpoints } from '@/services/api/endpoints';
import { saveTokens, clearTokens, getRefreshToken } from '@/services/keychain';
import { useStepUpStore } from '@/stores/stepUpStore';
import {
  AuthToken,
  LoginPayload,
  RegisterPayload,
  ChangePasswordPayload,
  ForgotPasswordPayload,
  ResetPasswordPayload,
  RequestOtpPayload,
  VerifyOtpPayload,
} from '@/models/AuthToken';

export async function login(payload: LoginPayload): Promise<AuthToken> {
  const { data } = await apiClient.post<AuthToken>(endpoints.login(), payload);
  await saveTokens(data.access_token, data.refresh_token);
  return data;
}

export async function register(payload: RegisterPayload): Promise<AuthToken> {
  const { data } = await apiClient.post<AuthToken>(endpoints.register(), payload);
  await saveTokens(data.access_token, data.refresh_token);
  return data;
}

export async function logout(): Promise<void> {
  // Always forget the tokens on this device, even if the server can't be reached.
  try {
    const refresh_token = await getRefreshToken();
    await apiClient.post(endpoints.logout(), { refresh_token: refresh_token ?? null });
  } finally {
    await clearTokens();
    useStepUpStore.getState().clear();
  }
}

export async function logoutEverywhere(): Promise<void> {
  try {
    await apiClient.post(endpoints.logoutAll());
  } finally {
    await clearTokens();
    useStepUpStore.getState().clear();
  }
}

export interface StepUpResult {
  step_up_token: string;
  expires_in: number;
}

export async function stepUpWithPassword(password: string): Promise<StepUpResult> {
  const { data } = await apiClient.post<StepUpResult>(endpoints.stepUp(), { password });
  return data;
}

export async function changePassword(payload: ChangePasswordPayload): Promise<AuthToken> {
  const { data } = await apiClient.post<AuthToken>(endpoints.changePassword(), payload);
  await saveTokens(data.access_token, data.refresh_token);
  return data;
}

export async function forgotPassword(payload: ForgotPasswordPayload): Promise<void> {
  await apiClient.post(endpoints.forgotPassword(), payload);
}

export async function resetPassword(payload: ResetPasswordPayload): Promise<void> {
  await apiClient.post(endpoints.resetPassword(), payload);
}

export async function requestOtp(payload: RequestOtpPayload): Promise<void> {
  await apiClient.post(endpoints.requestOtp(), payload);
}

export async function verifyOtp(payload: VerifyOtpPayload): Promise<void> {
  await apiClient.post(endpoints.verifyOtp(), payload);
}
