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
import { TextField } from '@/components/ui/TextField';
import { spacing } from '@/helpers/designTokens';
import { confirmAction } from '@/helpers/confirm';

export default function AccountScreen() {
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);
  const [password, setPassword] = useState('');

  async function handleDeleteAccount() {
    if (!password) {
      setToast({ message: 'Enter your password to delete your account.', variant: 'error' });
      return;
    }
    const confirmed = await confirmAction({
      title: 'Delete account',
      message: 'Are you sure? This is permanent and cannot be undone.',
      confirmText: 'Delete',
      destructive: true,
    });
    if (!confirmed) return;
    // Face ID / passcode where the device has one.
    const owner = await confirmDeviceOwner('Confirm account deletion');
    if (owner === 'failed') {
      setToast({ message: "Couldn't confirm it's you. Try again.", variant: 'error' });
      return;
    }
    setLoading(true);
    try {
      await deleteMe(password);
      await endSession();   // forget the tokens on this device and go to sign-in
    } catch (e) {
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
        footer={<PrimaryButton title="Delete account" variant="danger" disabled={!password} onPress={handleDeleteAccount} />}
      >
        <Reveal delay={60}>
          <Callout tone="danger" icon="warning-outline" title="This can't be undone">
            Your account closes and every device is signed out. Your portfolios stop following and nothing is sold:
            shares already in your brokerage accounts stay there. We keep the records the law requires (orders,
            approvals, purchases); see Account → Privacy policy to have the rest erased.
          </Callout>
        </Reveal>
        <Reveal delay={110} style={{ marginTop: spacing.md }}>
          <Callout tone="neutral" icon="card-outline">
            A Google Play subscription is cancelled for you. An App Store subscription keeps billing until you
            cancel it in your Apple ID's subscription settings.
          </Callout>
        </Reveal>
        <Reveal delay={160} style={{ marginTop: spacing.md }}>
          <TextField
            label="Password"
            value={password}
            onChangeText={setPassword}
            secure
            autoCapitalize="none"
            textContentType="password"
            maxLength={128}
            hint="Enter your password to confirm."
          />
        </Reveal>
      </Screen>
      {loading && <LoadingOverlay />}
      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </>
  );
}
