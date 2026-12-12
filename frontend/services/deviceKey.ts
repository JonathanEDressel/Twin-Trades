/**
 * The device key for direct brokerage logins (Robinhood, Fidelity).
 *
 * 32 random bytes made on this phone and kept behind the phone's biometric unlock,
 * this device only: in the iOS Keychain (Face ID / passcode) or, on Android, encrypted
 * with an Android Keystore key that needs a strong biometric (fingerprint or face) to
 * use. The server seals the brokerage login with a key derived from its own data key
 * AND this one, and never stores this one, so the login can only be used while the
 * user is here approving. Losing the phone (or reinstalling, or on Android enrolling a
 * new fingerprint or face, which invalidates the Keystore key) means linking again.
 *
 * Development only: the web build keeps a key in this tab's sessionStorage so the
 * linking screens can be tried in a browser. Release builds never do this.
 */
import { Platform } from 'react-native';
import * as Crypto from 'expo-crypto';
import * as SecureStore from 'expo-secure-store';
import * as LocalAuthentication from 'expo-local-authentication';
import { thisDevice } from '@/helpers/platformCopy';

const KEY_NAME = 'twintrades.direct_device_key.v1';

const OPTIONS: SecureStore.SecureStoreOptions = {
  keychainAccessible: SecureStore.WHEN_PASSCODE_SET_THIS_DEVICE_ONLY,
  requireAuthentication: true,
};

export class DeviceKeyError extends Error {}

function toBase64Url(bytes: Uint8Array): string {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';
  let out = '';
  let i = 0;
  for (; i + 2 < bytes.length; i += 3) {
    const n = (bytes[i] << 16) | (bytes[i + 1] << 8) | bytes[i + 2];
    out += alphabet[(n >> 18) & 63] + alphabet[(n >> 12) & 63] + alphabet[(n >> 6) & 63] + alphabet[n & 63];
  }
  const rest = bytes.length - i;
  if (rest === 1) {
    const n = bytes[i] << 16;
    out += alphabet[(n >> 18) & 63] + alphabet[(n >> 12) & 63];
  } else if (rest === 2) {
    const n = (bytes[i] << 16) | (bytes[i + 1] << 8);
    out += alphabet[(n >> 18) & 63] + alphabet[(n >> 12) & 63] + alphabet[(n >> 6) & 63];
  }
  return out; // no padding: 32 bytes -> 43 characters
}

const DEV_WEB = __DEV__ && Platform.OS === 'web';

function supported(): void {
  if (Platform.OS !== 'ios' && Platform.OS !== 'android') {
    throw new DeviceKeyError('Robinhood and Fidelity accounts can only be used from the phone app.');
  }
}

/** Android keeps the key behind a strong biometric; a phone with only a PIN or
 * pattern can't hold it, so say so before trying. */
async function assertStrongBiometric(): Promise<void> {
  if (Platform.OS !== 'android') return;
  let level = LocalAuthentication.SecurityLevel.NONE;
  try {
    level = await LocalAuthentication.getEnrolledLevelAsync();
  } catch {
    // Treated as none below.
  }
  if (level < LocalAuthentication.SecurityLevel.BIOMETRIC_STRONG) {
    throw new DeviceKeyError(
      'Robinhood and Fidelity need fingerprint or face unlock on this phone. Set one up in your ' +
        "phone's security settings, then try again.",
    );
  }
}

function devWebKey(create: boolean): string | null {
  const store = globalThis.sessionStorage;
  let key = store?.getItem(KEY_NAME) ?? null;
  if (!key && create) {
    key = toBase64Url(Crypto.getRandomBytes(32));
    store?.setItem(KEY_NAME, key);
  }
  return key;
}

/** Read the key (asks for Face ID / fingerprint / face). Null when this phone has none
 * (never linked here, reinstalled, or on Android a new fingerprint or face was added). */
export async function readDeviceKey(prompt: string): Promise<string | null> {
  if (DEV_WEB) return devWebKey(false);
  supported();
  try {
    return await SecureStore.getItemAsync(KEY_NAME, { ...OPTIONS, authenticationPrompt: prompt });
  } catch {
    throw new DeviceKeyError("Couldn't confirm it's you. Nothing was sent.");
  }
}

/** The key for linking an account: the existing one, or a new one made now. */
export async function getOrCreateDeviceKey(prompt: string): Promise<string> {
  if (DEV_WEB) return devWebKey(true) as string;
  await assertStrongBiometric();
  const existing = await readDeviceKey(prompt);
  if (existing) return existing;
  const key = toBase64Url(Crypto.getRandomBytes(32));
  try {
    await SecureStore.setItemAsync(KEY_NAME, key, { ...OPTIONS, authenticationPrompt: prompt });
  } catch {
    throw new DeviceKeyError(
      Platform.OS === 'android'
        ? `Couldn't save the key on ${thisDevice}. Check that fingerprint or face unlock is set up, then try again.`
        : 'This phone needs a passcode and Face ID or Touch ID to link this account.',
    );
  }
  return key;
}
