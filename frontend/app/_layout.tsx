import { useEffect, useRef } from 'react';
import { Stack, router, usePathname } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { QueryClientProvider } from '@tanstack/react-query';
import { queryClient } from '@/services/queryClient';
import { useAuthStore } from '@/stores/authStore';
import { getAccessToken, clearTokens } from '@/services/keychain';
import { fetchMe } from '@/services/user';
import { ApiError } from '@/services/api/errors';
import { listenForNotificationTaps, requestPushPermission, registerDeviceToken } from '@/services/push';
import { startStore } from '@/services/iap';
import { colors } from '@/helpers/designTokens';

/** Screens that don't need a signed-in user. */
const PUBLIC = ['/login', '/register', '/forgot-password', '/verify-otp', '/reset-password', '/change-password'];
const isPublic = (path: string) => PUBLIC.some((p) => path === p || path.startsWith(`${p}/`));
const isHome = (path: string) => path === '/' || path === '';


export default function RootLayout() {
  const { setUser, clearAuth, setHydrated, setReturnTo } = useAuthStore();
  // The route the app was opened on (a deep link, or the page reloaded on the web).
  const pathname = usePathname();
  const openedOn = useRef(pathname);

  useEffect(() => {
    resolveInitialRoot();
  }, []);

  // Signed in (each launch and each sign-in): connect to the App Store / Google Play and
  // record any purchase that was paid for but not yet recorded (the app closed before the
  // server had it, or a pending payment completed). Never holds up a screen.
  const userId = useAuthStore((s) => s.user?.id);
  useEffect(() => {
    if (userId) startStore().catch(() => undefined);
  }, [userId]);

  // A tapped notification opens its screen; before sign-in it waits until after it.
  useEffect(
    () =>
      listenForNotificationTaps((path) => {
        const { hydrated, isAuthenticated } = useAuthStore.getState();
        if (hydrated && isAuthenticated) router.push(path as never);
        else setReturnTo(path);
      }),
    [],
  );

  // Deep links are routes (app/oauth/callback.tsx, app/rebalance/[id].tsx); no extra handler.
  // The screen that was opened is kept: signed in, it stays; signed out, it opens after sign-in.

  async function resolveInitialRoot() {
    const opened = openedOn.current ?? '/';
    const toLogin = () => {
      if (!isPublic(opened) && !isHome(opened) && !opened.startsWith('/oauth')) setReturnTo(opened);
      if (!isPublic(opened)) router.replace('/(auth)/login');
    };
    try {
      const token = await getAccessToken();
      if (!token) {
        setHydrated();
        toLogin();
        return;
      }
      const user = await fetchMe();
      setUser(user);
      setHydrated();
      if (useAuthStore.getState().returnTo) router.replace(useAuthStore.getState().takeReturnTo() as never);
      else if (isPublic(opened)) router.replace('/(app)/(tabs)/');
      // Push registration never holds up the first screen.
      requestPushPermission()
        .then(() => registerDeviceToken())
        .catch(() => undefined);
    } catch (e) {
      // Only a refused session ends it; offline or a server error keeps the tokens for next time.
      if (e instanceof ApiError && (e.statusCode === 401 || e.statusCode === 403)) await clearTokens();
      clearAuth();
      setHydrated();
      toLogin();
    }
  }

  return (
    <QueryClientProvider client={queryClient}>
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colors.background } }}>
        <Stack.Screen name="(auth)" options={{ animation: 'fade' }} />
        <Stack.Screen name="(app)" options={{ animation: 'fade' }} />
        <Stack.Screen name="change-password" />
        <Stack.Screen name="oauth/callback" />
        <Stack.Screen name="rebalance/[id]" />
      </Stack>
      <StatusBar style="light" />
    </QueryClientProvider>
  );
}
