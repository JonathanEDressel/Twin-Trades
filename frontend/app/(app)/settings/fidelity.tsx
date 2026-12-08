/**
 * Link a Fidelity account (plan 4.2).
 *
 * Fidelity has no official trading API, so the login is kept sealed on the server with
 * a key that only this phone holds (services/deviceKey.ts). The user reads and accepts
 * the notice, enters their login, and confirms with Face ID; the server signs in once to
 * list the accounts and never keeps the session.
 */
import React, { useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { fetchDirectConsent, linkDirectLogin } from '@/services/brokerage';
import { DeviceKeyError, getOrCreateDeviceKey } from '@/services/deviceKey';
import { ApiError } from '@/services/api/errors';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { colors, radius, shadow, spacing, typography } from '@/helpers/designTokens';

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
      if (e instanceof ApiError && e.code === 'STEP_UP_CANCELLED') return;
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

  return (
    <SafeAreaView style={styles.safe}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView contentContainerStyle={styles.scroll} keyboardShouldPersistTaps="handled">
          <View style={styles.header}>
            <TouchableOpacity onPress={() => router.back()} hitSlop={12} accessibilityLabel="Back">
              <Ionicons name="chevron-back" size={24} color={colors.textPrimary} />
            </TouchableOpacity>
            <Text style={styles.title}>Link Fidelity</Text>
            <View style={{ width: 24 }} />
          </View>

          {isLoading && <ActivityIndicator color={colors.accent} style={{ marginTop: spacing.xl }} />}

          {isError && (
            <View style={styles.center}>
              <Text style={styles.muted}>Couldn't load this page.</Text>
              <PrimaryButton title="Try again" onPress={() => refetch()} style={{ marginTop: spacing.md }} />
            </View>
          )}

          {consent && !consent.enabled && (
            <View style={styles.card}>
              <Text style={styles.body}>Fidelity connections are turned off right now.</Text>
            </View>
          )}

          {consent?.enabled && (
            <>
              <View style={styles.card}>
                <View style={styles.noticeHead}>
                  <Ionicons name="warning-outline" size={18} color={colors.warning} />
                  <Text style={styles.noticeTitle}>Read before linking</Text>
                </View>
                <Text style={styles.notice}>{consent.text}</Text>
              </View>

              <View style={styles.card}>
                <Text style={styles.label}>Fidelity username</Text>
                <TextInput
                  style={styles.input}
                  value={username}
                  onChangeText={setUsername}
                  autoCapitalize="none"
                  autoCorrect={false}
                  textContentType="username"
                  maxLength={100}
                />
                <Text style={styles.label}>Password</Text>
                <TextInput
                  style={styles.input}
                  value={password}
                  onChangeText={setPassword}
                  secureTextEntry
                  autoCapitalize="none"
                  textContentType="password"
                  maxLength={200}
                />
                <Text style={styles.label}>Authenticator setup key (optional)</Text>
                <TextInput
                  style={[styles.input, !keyOk && styles.inputBad]}
                  value={setupKey}
                  onChangeText={setSetupKey}
                  autoCapitalize="characters"
                  autoCorrect={false}
                  maxLength={64}
                />
                <Text style={styles.hint}>
                  With your authenticator app's setup key, approving trades won't ask for a code each time.
                  Without it, you'll enter the code Fidelity sends whenever you approve.
                </Text>
                {needsCode && (
                  <>
                    <Text style={styles.label}>Code from Fidelity</Text>
                    <TextInput
                      style={[styles.input, code.length > 0 && !codeOk && styles.inputBad]}
                      value={code}
                      onChangeText={setCode}
                      keyboardType="number-pad"
                      textContentType="oneTimeCode"
                      maxLength={8}
                      autoFocus
                    />
                  </>
                )}
              </View>

              <TouchableOpacity
                style={styles.ackRow}
                onPress={() => setAgreed((a) => !a)}
                accessibilityRole="checkbox"
                accessibilityState={{ checked: agreed }}
              >
                <View style={[styles.box, agreed && styles.boxOn]}>
                  {agreed && <Ionicons name="checkmark" size={14} color="#fff" />}
                </View>
                <Text style={styles.ackText}>
                  I've read the notice above and want to link my Fidelity account this way.
                </Text>
              </TouchableOpacity>

              <PrimaryButton
                title="Confirm with Face ID and link"
                onPress={submit}
                loading={busy}
                disabled={!canSubmit}
                style={{ marginTop: spacing.md }}
              />
              <Text style={styles.footnote}>
                The key that unlocks your login stays on this iPhone. On a new phone, link the account again.
              </Text>
            </>
          )}
        </ScrollView>
      </KeyboardAvoidingView>

      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  scroll: { padding: spacing.md, paddingBottom: spacing.xl },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: spacing.lg },
  title: { ...typography.headline, color: colors.textPrimary },
  center: { alignItems: 'center', marginTop: spacing.xl },
  muted: { ...typography.body, color: colors.textMuted },
  body: { ...typography.body, color: colors.textPrimary },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.md,
    ...shadow.card,
  },
  noticeHead: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs, marginBottom: spacing.sm },
  noticeTitle: { ...typography.body, fontWeight: '600', color: colors.textPrimary },
  notice: { ...typography.caption, color: colors.textMuted, lineHeight: 19 },
  label: { ...typography.caption, color: colors.textMuted, marginTop: spacing.sm, marginBottom: spacing.xs },
  input: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.sm,
    paddingHorizontal: spacing.sm,
    paddingVertical: 10,
    ...typography.body,
    color: colors.textPrimary,
  },
  inputBad: { borderColor: colors.danger },
  hint: { ...typography.caption, color: colors.textMuted, marginTop: spacing.xs },
  ackRow: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.sm, paddingVertical: spacing.sm },
  box: {
    width: 22,
    height: 22,
    borderRadius: 6,
    borderWidth: 2,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 1,
  },
  boxOn: { backgroundColor: colors.accent, borderColor: colors.accent },
  ackText: { ...typography.caption, color: colors.textPrimary, flex: 1, lineHeight: 19 },
  footnote: { ...typography.caption, color: colors.textMuted, textAlign: 'center', marginTop: spacing.md },
});
