import React, { useState } from 'react';
import { deleteMe } from '@/services/user';
import { endSession } from '@/services/api/client';
import { ApiError } from '@/services/api/errors';
import { confirmDeviceOwner } from '@/services/biometrics';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { LoadingOverlay } from '@/components/ui/LoadingOverlay';
import { Screen } from '@/components/ui/Screen';
import { Callout } from '@/components/ui/Card';
import { Reveal } from '@/components/ui/Reveal';
import { spacing } from '@/helpers/designTokens';
import { confirmAction } from '@/helpers/confirm';

export default function AccountScreen() {
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);

  async function handleDeleteAccount() {
    const confirmed = await confirmAction({
      title: 'Delete account',
      message: 'Are you sure? This is permanent and cannot be undone.',
      confirmText: 'Delete',
      destructive: true,
    });
    if (!confirmed) return;
    // Face ID / passcode where the device has one; the server's password step-up applies either way.
    const owner = await confirmDeviceOwner('Confirm account deletion');
    if (owner === 'failed') {
      setToast({ message: "Couldn't confirm it's you. Try again.", variant: 'error' });
      return;
    }
    setLoading(true);
    try {
      await deleteMe();
      await endSession();   // forget the tokens on this device and go to sign-in
    } catch (e) {
      if (e instanceof ApiError && e.code === 'STEP_UP_CANCELLED') return;
      setToast({ message: e instanceof ApiError ? e.userMessage : 'Failed to delete account.', variant: 'error' });
    } finally {
      setLoading(false);
    }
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
