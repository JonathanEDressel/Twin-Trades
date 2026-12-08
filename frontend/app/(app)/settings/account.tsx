import React, { useState } from 'react';
import { Alert } from 'react-native';
import { router } from 'expo-router';
import { deleteMe } from '@/services/user';
import { useAuthStore } from '@/stores/authStore';
import { authenticateWithBiometrics } from '@/services/biometrics';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { LoadingOverlay } from '@/components/ui/LoadingOverlay';
import { Screen } from '@/components/ui/Screen';
import { Callout } from '@/components/ui/Card';
import { Reveal } from '@/components/ui/Reveal';
import { spacing } from '@/helpers/designTokens';

export default function AccountScreen() {
  const { clearAuth } = useAuthStore();
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);

  async function handleDeleteAccount() {
    Alert.alert('Delete account', 'Are you sure? This is permanent and cannot be undone.', [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Delete',
        style: 'destructive',
        onPress: async () => {
          const ok = await authenticateWithBiometrics('Confirm account deletion');
          if (!ok) return;
          setLoading(true);
          try {
            await deleteMe();
            clearAuth();
            router.replace('/(auth)/login');
          } catch {
            setToast({ message: 'Failed to delete account.', variant: 'error' });
          } finally {
            setLoading(false);
          }
        },
      },
    ]);
  }

  return (
    <>
      <Screen
        title="Delete account"
        subtitle="Close your Twin Trades account for good."
        footer={<PrimaryButton title="Delete account" variant="danger" onPress={handleDeleteAccount} />}
      >
        <Reveal delay={60}>
          <Callout tone="danger" icon="warning-outline" title="This can't be undone">
            Your data, followed portfolios and trade history will be removed and can't be recovered. Shares already
            in your brokerage accounts stay there.
          </Callout>
        </Reveal>
        <Reveal delay={110} style={{ marginTop: spacing.md }}>
          <Callout tone="neutral" icon="card-outline">
            An App Store subscription keeps billing until you cancel it in your Apple subscription settings.
          </Callout>
        </Reveal>
      </Screen>
      {loading && <LoadingOverlay />}
      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </>
  );
}
