import { Platform } from 'react-native';
import * as LocalAuthentication from 'expo-local-authentication';

export async function canUseBiometrics(): Promise<boolean> {
  const compatible = await LocalAuthentication.hasHardwareAsync();
  if (!compatible) return false;
  const enrolled = await LocalAuthentication.isEnrolledAsync();
  return enrolled;
}

export async function authenticateWithBiometrics(reason: string): Promise<boolean> {
  const result = await LocalAuthentication.authenticateAsync({
    promptMessage: reason,
    cancelLabel: 'Use Password',
    disableDeviceFallback: false,
  });
  return result.success;
}

export type OwnerCheck = 'passed' | 'failed' | 'unavailable';

/**
 * Face ID / Touch ID, falling back to the device passcode. Used before a
 * swipe-to-commit. 'unavailable' means the device has no lock at all (or this
 * is the web build); the server's password step-up still applies either way.
 */
export async function confirmDeviceOwner(reason: string): Promise<OwnerCheck> {
  if (Platform.OS === 'web') return 'unavailable';
  try {
    const level = await LocalAuthentication.getEnrolledLevelAsync();
    if (level === LocalAuthentication.SecurityLevel.NONE) return 'unavailable';
    const result = await LocalAuthentication.authenticateAsync({
      promptMessage: reason,
      cancelLabel: 'Cancel',
      disableDeviceFallback: false,
    });
    return result.success ? 'passed' : 'failed';
  } catch {
    return 'failed';
  }
}
