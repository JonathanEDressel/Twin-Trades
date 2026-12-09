import { Redirect, Stack } from 'expo-router';
import { colors } from '@/helpers/designTokens';
import { useAuthStore } from '@/stores/authStore';

export default function AdminLayout() {
  const role = useAuthStore((s) => s.user?.role);
  // The server refuses every admin call anyway; this keeps others from seeing empty admin screens.
  if (role !== 'admin' && role !== 'ultimate_admin') return <Redirect href="/(app)/(tabs)" />;
  return (
    <Stack
      screenOptions={{
        headerShown: false,
        contentStyle: { backgroundColor: colors.background },
      }}
    />
  );
}
