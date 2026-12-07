import React, { useEffect, useState } from 'react';
import {
  Modal,
  View,
  Text,
  TextInput,
  StyleSheet,
  KeyboardAvoidingView,
  Platform,
  TouchableOpacity,
} from 'react-native';
import { useStepUpStore } from '@/stores/stepUpStore';
import { stepUpWithPassword } from '@/services/auth';
import { ApiError } from '@/services/api/errors';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';

/**
 * Asks the user to re-enter their password before a sensitive action
 * (connecting or removing a brokerage, deleting the account, admin deletions).
 * The password goes straight to /auth/step-up and is cleared from state after.
 */
export function StepUpModal() {
  const { visible, complete, cancel } = useStepUpStore();
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!visible) {
      setPassword('');
      setError(null);
      setLoading(false);
    }
  }, [visible]);

  async function onConfirm() {
    if (!password || loading) return;
    setLoading(true);
    setError(null);
    try {
      const result = await stepUpWithPassword(password);
      setPassword('');
      complete(result.step_up_token, result.expires_in);
    } catch (e) {
      setPassword('');
      if (e instanceof ApiError && e.code === 'RATE_LIMITED') {
        setError('Too many attempts. Please wait a few minutes and try again.');
      } else {
        setError('That password is not correct.');
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={cancel}>
      <KeyboardAvoidingView
        style={styles.backdrop}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <View style={styles.card}>
          <Text style={styles.title}>Confirm it's you</Text>
          <Text style={styles.body}>
            Enter your password to continue. This protects sensitive actions on your account.
          </Text>
          <TextInput
            style={styles.input}
            value={password}
            onChangeText={setPassword}
            placeholder="Password"
            placeholderTextColor={colors.textMuted}
            secureTextEntry
            autoCapitalize="none"
            autoCorrect={false}
            autoComplete="current-password"
            textContentType="password"
            autoFocus
            onSubmitEditing={onConfirm}
            returnKeyType="done"
          />
          {error ? <Text style={styles.error}>{error}</Text> : null}
          <PrimaryButton title="Confirm" onPress={onConfirm} loading={loading} disabled={!password} />
          <TouchableOpacity onPress={cancel} style={styles.cancel} disabled={loading}>
            <Text style={styles.cancelText}>Cancel</Text>
          </TouchableOpacity>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    backgroundColor: 'rgba(26, 26, 46, 0.45)',
    justifyContent: 'center',
    padding: spacing.lg,
  },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    padding: spacing.lg,
    gap: spacing.md,
  },
  title: { ...typography.headline, color: colors.textPrimary },
  body: { ...typography.body, color: colors.textMuted },
  input: {
    ...typography.body,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.md,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 4,
    color: colors.textPrimary,
  },
  error: { ...typography.caption, color: colors.danger },
  cancel: { alignItems: 'center', paddingVertical: spacing.sm },
  cancelText: { ...typography.body, color: colors.textMuted },
});
