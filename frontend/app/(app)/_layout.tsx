import { View } from 'react-native';
import { Stack } from 'expo-router';
import { useAuthStore } from '@/stores/authStore';
import { colors } from '@/helpers/designTokens';

/**
 * Signed-in screens. Nothing here renders (or loads data) until the launch check in the
 * root layout has finished and found a signed-in user; the root layout sends everyone
 * else to sign-in.
 */
export default function AppLayout() {
  const { hydrated, isAuthenticated } = useAuthStore();
  if (!hydrated || !isAuthenticated) {
    return <View style={{ flex: 1, backgroundColor: colors.background }} />;
  }
  return (
    <Stack
      screenOptions={{
        headerShown: false,
        contentStyle: { backgroundColor: colors.background },
      }}
    />
  );
}
