/**
 * Link a Robinhood account.
 *
 * Robinhood has no official trading API for apps like this, so Twin Trades signs in the
 * way Robinhood's own web sign-in does, one step at a time: password, then (when
 * Robinhood asks) a code by text, email or authenticator app, or an approval in the
 * Robinhood app. The server keeps only the session Robinhood issues, sealed with a key
 * that stays on this phone (services/deviceKey.ts); never the password.
 *
 * The step in progress comes back sealed (`pending`) and is sent back as is; it expires
 * after 10 minutes.
 */
import React, { useRef, useState } from 'react';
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

const BROKER = 'robinhood';
const CODE = /^[0-9]{6,8}$/;

type Step =
  | { kind: 'password' }
  | { kind: 'code'; pending: string; via: string; message: string }
  | { kind: 'approve'; pending: string; message: string };

function codeLabel(via: string): string {
  if (via === 'sms') return 'Code from the text message';
  if (via === 'email') return 'Code from the email';
  return 'Code from your authenticator app';
}

export default function RobinhoodLinkScreen() {
  const qc = useQueryClient();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [agreed, setAgreed] = useState(false);
  const [step, setStep] = useState<Step>({ kind: 'password' });
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);
  // Read once per visit, so each step doesn't ask for Face ID again.
  const deviceKey = useRef<string | null>(null);

  const { data: consent, isLoading, isError, refetch } = useQuery({
    queryKey: ['direct-consent', BROKER],
    queryFn: () => fetchDirectConsent(BROKER),
  });

  const codeOk = step.kind !== 'code' || CODE.test(code.trim());
  const canSubmit = !!consent?.enabled && agreed && !!username.trim() && !!password && codeOk && !busy;

  function restart(message: string) {
    setStep({ kind: 'password' });
    setCode('');
    setToast({ message, variant: 'error' });
  }

  async function submit() {
    if (!consent || !canSubmit) return;
    setBusy(true);
    try {
      if (!deviceKey.current) {
        deviceKey.current = await getOrCreateDeviceKey('Confirm to link your Robinhood account');
      }
      const linked = await linkDirectLogin(
        BROKER,
        {
          username: username.trim(),
          password,
          code: step.kind === 'code' ? code.trim() : null,
          pending: step.kind === 'password' ? null : step.pending,
          consent: true,
          consent_version: consent.version,
        },
        deviceKey.current,
      );
      setPassword('');
      setCode('');
      deviceKey.current = null;
      haptic.success();
      await qc.invalidateQueries({ queryKey: ['brokerage-connections'] });
      setToast({
        message: `Linked ${linked.length} Robinhood ${linked.length === 1 ? 'account' : 'accounts'}.`,
        variant: 'success',
      });
      setTimeout(() => router.back(), 900);
    } catch (e) {
      if (e instanceof ApiError) {
        const pending = typeof e.data?.pending === 'string' ? e.data.pending : null;
        if (e.serverCode === 'DIRECT_CODE_REQUIRED' && pending) {
          const via = typeof e.data?.step === 'string' ? e.data.step : 'app';
          const again = step.kind === 'code';
          setStep({ kind: 'code', pending, via, message: e.userMessage });
          setCode('');
          if (again) setToast({ message: e.userMessage, variant: 'error' });
          return;
        }
        if (e.serverCode === 'DIRECT_APPROVAL_REQUIRED' && pending) {
          if (step.kind === 'approve') {
            setToast({ message: "Robinhood hasn't seen the approval yet. Approve it, then try again.", variant: 'error' });
          }
          setStep({ kind: 'approve', pending, message: e.userMessage });
          return;
        }
        if (e.serverCode === 'DIRECT_PENDING_INVALID') {
          restart('That sign-in took too long. Start again.');
          return;
        }
        if (e.serverCode === 'DIRECT_SIGN_IN_FAILED') {
          restart("Robinhood didn't accept that username and password.");
          return;
        }
      }
      const message =
        e instanceof DeviceKeyError ? e.message : e instanceof ApiError ? e.userMessage : 'Could not link Robinhood.';
      setToast({ message, variant: 'error' });
    } finally {
      setBusy(false);
    }
  }

  const ready = consent?.enabled;
  const title =
    step.kind === 'code' ? 'Verify with code' : step.kind === 'approve' ? "I've approved it, continue" : `Confirm with ${biometricName} and link`;

  return (
    <>
      <Screen
        title="Link Robinhood"
        subtitle={ready ? 'Trade in your Robinhood account, only while you approve each batch.' : undefined}
        keyboard
        footer={
          ready ? (
            <View>
              <PrimaryButton title={title} onPress={submit} loading={busy} disabled={!canSubmit} />
              <Text style={styles.footnote}>Your password is never stored. The sign-in stays locked to {thisDevice}.</Text>
            </View>
          ) : undefined
        }
      >
        <BrokerLogo slug="robinhood" size={56} style={{ marginBottom: spacing.md }} />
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
          <EmptyState icon="pause-circle-outline" title="Robinhood connections are turned off right now" />
        )}

        {ready && step.kind === 'password' && (
          <>
            <Reveal delay={40}>
              <Callout tone="warning" icon="warning-outline" title="Read before linking">
                {consent.text}
              </Callout>
            </Reveal>

            <Reveal delay={90}>
              <SectionLabel>Robinhood sign-in</SectionLabel>
              <TextField
                label="Email or username"
                value={username}
                onChangeText={setUsername}
                autoCapitalize="none"
                autoCorrect={false}
                keyboardType="email-address"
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
                  I've read the notice above and want to link my Robinhood account this way.
                </Text>
              </PressableScale>
              <Text style={styles.note}>On a new phone, or if Robinhood ends the session, link the account again.</Text>
            </Reveal>
          </>
        )}

        {ready && step.kind === 'code' && (
          <Reveal key="code">
            <View style={styles.stepCard}>
              <Ionicons name="chatbubble-ellipses-outline" size={28} color={colors.accent} />
              <Text style={styles.stepText}>{step.message}</Text>
            </View>
            <TextField
              label={codeLabel(step.via)}
              value={code}
              onChangeText={setCode}
              keyboardType="number-pad"
              textContentType="oneTimeCode"
              maxLength={8}
              autoFocus
              error={code.length > 0 && !codeOk ? 'Enter the 6 to 8 digit code.' : null}
            />
            <PrimaryButton title="Start over" variant="ghost" onPress={() => setStep({ kind: 'password' })} />
          </Reveal>
        )}

        {ready && step.kind === 'approve' && (
          <Reveal key="approve">
            <View style={styles.stepCard}>
              <Ionicons name="phone-portrait-outline" size={28} color={colors.accent} />
              <Text style={styles.stepTitle}>Approve in the Robinhood app</Text>
              <Text style={styles.stepText}>{step.message}</Text>
            </View>
            <PrimaryButton title="Start over" variant="ghost" onPress={() => setStep({ kind: 'password' })} />
          </Reveal>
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
  stepCard: {
    alignItems: 'center',
    gap: spacing.sm,
    padding: spacing.lg,
    borderRadius: radius.lg,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    marginBottom: spacing.md,
  },
  stepTitle: { ...typography.headline, color: colors.textPrimary, textAlign: 'center' },
  stepText: { ...typography.callout, color: colors.textSecondary, textAlign: 'center', lineHeight: 21 },
});
