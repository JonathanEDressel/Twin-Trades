import { Platform } from 'react-native';

// Wording that depends on the phone: Face ID and the App Store on iPhone, fingerprint
// or face unlock and Google Play on Android. Screens use these instead of naming one.

const isAndroid = Platform.OS === 'android';

/** "this iPhone" / "this phone" */
export const thisDevice = Platform.OS === 'ios' ? 'this iPhone' : 'this phone';

/** How the phone is unlocked: "Face ID or your passcode" / "your fingerprint, face or screen lock". */
export const unlockMethod = isAndroid ? 'your fingerprint, face or screen lock' : 'Face ID or your passcode';

/** The biometric alone: "Face ID" / "fingerprint or face unlock". */
export const biometricName = isAndroid ? 'fingerprint or face unlock' : 'Face ID';

export type Store = 'apple' | 'google';

export function storeName(store: Store): string {
  return store === 'google' ? 'Google Play' : 'the App Store';
}

/** The device a store's purchases are managed from. */
export function storeDevice(store: Store): string {
  return store === 'google' ? 'an Android phone' : 'an iPhone';
}
