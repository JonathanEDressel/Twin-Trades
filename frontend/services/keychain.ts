import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

const ACCESS_TOKEN_KEY = 'twintrades_access_token';
const REFRESH_TOKEN_KEY = 'twintrades_refresh_token';

// Readable only while the phone is unlocked, and never copied into backups or
// onto another device.
const NATIVE_OPTIONS: SecureStore.SecureStoreOptions = {
  keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
};

// The web build is for development only (admin tools live in admin/). Outside development, keep
// tokens only for the life of the tab.
function webStore(): Storage {
  return __DEV__ ? localStorage : sessionStorage;
}

async function getItem(key: string): Promise<string | null> {
  if (Platform.OS === 'web') return webStore().getItem(key);
  return SecureStore.getItemAsync(key, NATIVE_OPTIONS);
}

async function setItem(key: string, value: string): Promise<void> {
  if (Platform.OS === 'web') {
    webStore().setItem(key, value);
    return;
  }
  // Delete first: an existing item keeps its old accessibility class on update.
  await SecureStore.deleteItemAsync(key, NATIVE_OPTIONS);
  await SecureStore.setItemAsync(key, value, NATIVE_OPTIONS);
}

async function deleteItem(key: string): Promise<void> {
  if (Platform.OS === 'web') {
    localStorage.removeItem(key);
    sessionStorage.removeItem(key);
    return;
  }
  await SecureStore.deleteItemAsync(key, NATIVE_OPTIONS);
}

export async function getAccessToken(): Promise<string | null> {
  return getItem(ACCESS_TOKEN_KEY);
}

export async function getRefreshToken(): Promise<string | null> {
  return getItem(REFRESH_TOKEN_KEY);
}

export async function saveTokens(accessToken: string, refreshToken: string): Promise<void> {
  await Promise.all([
    setItem(ACCESS_TOKEN_KEY, accessToken),
    setItem(REFRESH_TOKEN_KEY, refreshToken),
  ]);
}

export async function clearTokens(): Promise<void> {
  await Promise.all([
    deleteItem(ACCESS_TOKEN_KEY),
    deleteItem(REFRESH_TOKEN_KEY),
  ]);
}
