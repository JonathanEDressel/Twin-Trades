import * as Notifications from 'expo-notifications';
import { Platform } from 'react-native';
import { updateMe } from '@/services/user';

if (Platform.OS !== 'web') {
  Notifications.setNotificationHandler({
    handleNotification: async () => ({
      shouldShowAlert: true,
      shouldPlaySound: true,
      shouldSetBadge: true,
      shouldShowBanner: true,
      shouldShowList: true,
    }),
  });
}

export async function requestPushPermission(): Promise<boolean> {
  if (Platform.OS === 'web') return false;
  if (Platform.OS === 'android') {
    // Android 13+ shows the permission prompt only once a channel exists.
    await Notifications.setNotificationChannelAsync('default', {
      name: 'Portfolio updates',
      importance: Notifications.AndroidImportance.HIGH,
      lightColor: '#4C93F7',
    });
  }
  const { status } = await Notifications.requestPermissionsAsync();
  return status === 'granted';
}

/** The server talks to APNs directly, so it needs the device's own APNs token
 * (not an Expo push token, which only Expo's push service understands). Android (FCM)
 * isn't registered yet: the server has no FCM sender, and an FCM token sent to APNs
 * would only fail. */
export async function registerDeviceToken(): Promise<void> {
  if (Platform.OS !== 'ios') return;
  const token = await Notifications.getDevicePushTokenAsync();
  if (typeof token?.data === 'string' && token.data) {
    await updateMe({ apns_device_token: token.data });
  }
}

const REBALANCE_LINK = /^twintrades:\/\/rebalance\/(\d{1,12})$/;

/**
 * The in-app route a notification points at. Only the link shapes the server sends are
 * accepted (today: twintrades://rebalance/{id}); anything else opens nothing.
 */
export function routeForNotification(data: Record<string, unknown> | undefined | null): string | null {
  const link = data?.['deep_link'];
  if (typeof link !== 'string') return null;
  const m = REBALANCE_LINK.exec(link);
  return m ? `/rebalance/${m[1]}` : null;
}

/** Calls onRoute for each notification the user taps (and the one that launched the app). */
export function listenForNotificationTaps(onRoute: (path: string) => void): () => void {
  if (Platform.OS === 'web') return () => undefined;
  const open = (response: Notifications.NotificationResponse | null) => {
    const path = routeForNotification(response?.notification.request.content.data as Record<string, unknown>);
    if (path) onRoute(path);
  };
  Notifications.getLastNotificationResponseAsync().then(open).catch(() => undefined);
  const sub = Notifications.addNotificationResponseReceivedListener(open);
  return () => sub.remove();
}
