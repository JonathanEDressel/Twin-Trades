/**
 * Link a Fidelity account (plan 4.2).
 *
 * Fidelity has no official trading API, so the login is kept sealed on the server with
 * a key that only this phone holds (services/deviceKey.ts). The user reads and accepts
 * the notice, enters their login, and confirms with Face ID; the server signs in once to
 * list the accounts and never keeps the session.
 */
import React, { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { fetchDirectConsent, linkDirectLogin } from '@/services/brokerage';
import { DeviceKeyError, getOrCreateDeviceKey } from '@/services/deviceKey';
import { ApiError } from '@/services/api/errors';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { Callout } from '@/components/ui/Card';
import { TextField } from '@/components/ui/TextField';
import { PressableScale } from '@/components/ui/PressableScale';
import { EmptyState, Skeleton } from '@/components/ui/Skeleton';
import { Reveal } from '@/components/ui/Reveal';
import { BrokerLogo } from '@/components/ui/BrokerLogo';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { haptic } from '@/helpers/motion';
import { biometricName, thisDevice } from '@/helpers/platformCopy';

const BROKER = 'fidelity';
const CODE = /^[0-9]{6,8}$/;
const SETUP_KEY = /^[A-Za-z2-7 =]{16,64}$/;

export default function FidelityLinkScreen() {
  const qc = useQueryClient();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [setupKey, setSetupKey] = useState('');
  const [code, setCode] = useState('');
  const [needsCode, setNeedsCode] = useState(false);
  const [agreed, setAgreed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);

  const { data: consent, isLoading, isError, refetch } = useQuery({
    queryKey: ['direct-consent', BROKER],
    queryFn: () => fetchDirectConsent(BROKER),
  });

  const keyOk = !setupKey.trim() || SETUP_KEY.test(setupKey.trim());
  const codeOk = !needsCode || CODE.test(code.trim());
  const canSubmit = !!consent?.enabled && agreed && username.trim() && password && keyOk && codeOk && !busy;

  async function submit() {
    if (!consent || !canSubmit) return;
    setBusy(true);
    try {
      const deviceKey = await getOrCreateDeviceKey('Confirm to link your Fidelity account');
      const linked = await linkDirectLogin(
        BROKER,
        {
          username: username.trim(),
          password,
          totp_secret: setupKey.trim() || null,
          code: needsCode ? code.trim() : null,
          consent: true,
          consent_version: consent.version,
        },
        deviceKey,
      );
      setPassword('');
      setCode('');
      await qc.invalidateQueries({ queryKey: ['brokerage-connections'] });
      setToast({
        message: `Linked ${linked.length} Fidelity ${linked.length === 1 ? 'account' : 'accounts'}.`,
        variant: 'success',
      });
      setTimeout(() => router.back(), 900);
    } catch (e) {
      if (e instanceof ApiError && e.serverCode === 'DIRECT_CODE_REQUIRED') {
        setNeedsCode(true);
        setToast({ message: 'Enter the code Fidelity just sent you, then link again.', variant: 'error' });
        return;
      }
      const message =
        e instanceof DeviceKeyError ? e.message : e instanceof ApiError ? e.userMessage : 'Could not link Fidelity.';
      setToast({ message, variant: 'error' });
    } finally {
      setBusy(false);
    }
  }

  const ready = consent?.enabled;

  return (
    <>
      <Screen
        title="Link Fidelity"
        subtitle={ready ? 'Trade in your Fidelity account, only while you approve each batch.' : undefined}
        keyboard
        footer={
          ready ? (
            <View>
              <PrimaryButton
                title={`Confirm with ${biometricName} and link`}
                onPress={submit}
                loading={busy}
                disabled={!canSubmit}
              />
              <Text style={styles.footnote}>The key that unlocks your login stays on {thisDevice}.</Text>
            </View>
          ) : undefined
        }
      >
        <BrokerLogo slug="fidelity" size={56} style={{ marginBottom: spacing.md }} />
        {isLoading && (
          <View style={{ gap: spacing.md }}>
            <Skeleton height={140} rounded={radius.lg} />
            <Skeleton height={52} rounded={radius.md} />
            <Skeleton height={52} rounded={radius.md} />
          </View>
        )}

        {isError && (
          <EmptyState
            icon="cloud-offline-outline"
            title="Couldn't load this page"
            action={<PrimaryButton title="Try again" variant="secondary" onPress={() => refetch()} />}
          />
        )}

        {consent && !consent.enabled && (
          <EmptyState icon="pause-circle-outline" title="Fidelity connections are turned off right now" />
        )}

        {ready && (
          <>
            <Reveal delay={40}>
              <Callout tone="warning" icon="warning-outline" title="Read before linking">
                {consent.text}
              </Callout>
            </Reveal>

            <Reveal delay={90}>
              <SectionLabel>Fidelity login</SectionLabel>
              <TextField
                label="Username"
                value={username}
                onChangeText={setUsername}
                autoCapitalize="none"
                autoCorrect={false}
                textContentType="username"
                maxLength={100}
              />
              <TextField
                label="Password"
                value={password}
                onChangeText={setPassword}
                secure
                autoCapitalize="none"
                textContentType="password"
                maxLength={200}
              />
              <TextField
                label="Authenticator setup key (optional)"
                value={setupKey}
                onChangeText={setSetupKey}
                autoCapitalize="characters"
                autoCorrect={false}
                maxLength={64}
                error={keyOk ? null : "That doesn't look like a setup key (letters A–Z and digits 2–7)."}
                hint="With it, approving trades won't ask for a code each time. Without it, you'll enter the code Fidelity sends whenever you approve."
              />
              {needsCode && (
                <TextField
                  label="Code from Fidelity"
                  value={code}
                  onChangeText={setCode}
                  keyboardType="number-pad"
                  textContentType="oneTimeCode"
                  maxLength={8}
                  autoFocus
                  error={code.length > 0 && !codeOk ? 'Enter the 6 to 8 digit code.' : null}
                />
              )}
            </Reveal>

            <Reveal delay={140}>
              <PressableScale
                onPress={() => {
                  haptic.select();
                  setAgreed((a) => !a);
                }}
                scaleTo={0.99}
                style={styles.ackRow}
                accessibilityRole="checkbox"
                accessibilityState={{ checked: agreed }}
              >
                <View style={[styles.box, agreed && styles.boxOn]}>
                  {agreed && <Ionicons name="checkmark" size={14} color="#FFFFFF" />}
                </View>
                <Text style={styles.ackText}>
                  I've read the notice above and want to link my Fidelity account this way.
                </Text>
              </PressableScale>
              <Text style={styles.note}>On a new phone, link the account again.</Text>
            </Reveal>
          </>
        )}
      </Screen>

      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </>
  );
}

const styles = StyleSheet.create({
  ackRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.sm + 4,
    padding: spacing.md,
    borderRadius: radius.md,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    marginTop: spacing.sm,
  },
  box: {
    width: 22,
    height: 22,
    borderRadius: 6,
    borderWidth: 1.5,
    borderColor: colors.borderStrong,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 1,
  },
  boxOn: { backgroundColor: colors.accent, borderColor: colors.accent },
  ackText: { ...typography.callout, color: colors.textPrimary, flex: 1, lineHeight: 21 },
  note: { ...typography.caption, color: colors.textMuted, marginTop: spacing.sm, paddingHorizontal: spacing.xs },
  footnote: { ...typography.caption, color: colors.textMuted, textAlign: 'center', marginTop: spacing.sm },
});
