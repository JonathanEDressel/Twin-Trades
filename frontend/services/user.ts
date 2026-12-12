import apiClient from '@/services/api/client';
import { endpoints } from '@/services/api/endpoints';
import { User, UserUpdatePayload } from '@/models/User';

export async function fetchMe(): Promise<User> {
  const { data } = await apiClient.get<User>(endpoints.me());
  return data;
}

export async function updateMe(payload: UserUpdatePayload): Promise<User> {
  const { data } = await apiClient.patch<User>(endpoints.me(), payload);
  return data;
}

/** Closing the account needs the current password, so a stolen token alone can't. */
export async function deleteMe(currentPassword: string): Promise<void> {
  await apiClient.delete(endpoints.me(), { data: { current_password: currentPassword } });
}
