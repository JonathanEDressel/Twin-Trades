// The web build (development and admin use) has no push notifications. Kept separate so
// expo-notifications isn't loaded on the web, where it only logs that it is unsupported.

export async function requestPushPermission(): Promise<boolean> {
  return false;
}

export async function registerDeviceToken(): Promise<void> {}

export function routeForNotification(): string | null {
  return null;
}

export function listenForNotificationTaps(): () => void {
  return () => undefined;
}
