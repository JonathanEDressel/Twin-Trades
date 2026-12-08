import { useEffect } from 'react';
import { Stack, router } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useAuthStore } from '@/stores/authStore';
import { getAccessToken, clearTokens } from '@/services/keychain';
import { fetchMe } from '@/services/user';
import { requestPushPermission, registerDeviceToken } from '@/services/push';
import { colors } from '@/helpers/designTokens';
import { StepUpModal } from '@/components/ui/StepUpModal';

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, staleTime: 30_000 } },
});

export default function RootLayout() {
  const { isAuthenticated, isForceChangePassword, setUser, clearAuth } = useAuthStore();

  useEffect(() => {
    resolveInitialRoot();
  }, []);

  // Deep links are routes (app/oauth/callback.tsx, app/rebalance/[id].tsx); no extra handler.

  async function resolveInitialRoot() {
    try {
      const token = await getAccessToken();
      if (!token) {
        router.replace('/(auth)/login');
        return;
      }
      const user = await fetchMe();
      setUser(user);
      await requestPushPermission();
      await registerDeviceToken();
      router.replace('/(app)/(tabs)/');
    } catch {
      await clearTokens();
      clearAuth();
      router.replace('/(auth)/login');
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
      <StepUpModal />
      <StatusBar style="light" />
    </QueryClientProvider>
  );
}
