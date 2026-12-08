import React, { useRef, useState } from 'react';
import { Text, TextInput, View } from 'react-native';
import { router, useLocalSearchParams } from 'expo-router';
import { resetPassword } from '@/services/auth';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { TextField } from '@/components/ui/TextField';
import { Toast } from '@/components/ui/Toast';
import { AuthScaffold, Step, authStyles } from '@/components/auth/AuthScaffold';
import { PasswordRules } from '@/components/auth/PasswordRules';
import { spacing } from '@/helpers/designTokens';
import { validatePassword } from '@/helpers/validators';
import { ApiError } from '@/services/api/errors';

type Errors = { token?: string; password?: string };

export default function ResetPasswordScreen() {
  const { email } = useLocalSearchParams<{ email: string }>();
  const [token, setToken] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [errors, setErrors] = useState<Errors>({});
  const [loading, setLoading] = useState(false);
  const [done, setDone] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);
  const passwordRef = useRef<TextInput>(null);

  async function handleReset() {
    const next: Errors = {};
    if (!token.trim()) next.token = 'Enter the code from your email.';
    if (!validatePassword(newPassword).isValid) next.password = 'Your new password needs everything below.';
    setErrors(next);
    if (next.token || next.password) return;

    setLoading(true);
    try {
      await resetPassword({ email: email ?? '', token: token.trim(), new_password: newPassword });
      setDone(true);
      setToast({ message: 'Password reset. Please sign in.', variant: 'success' });
      setTimeout(() => router.replace('/(auth)/login'), 1500);
    } catch (err) {
      const message = err instanceof ApiError ? err.userMessage : 'Reset failed.';
      setToast({ message, variant: 'error' });
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthScaffold
      title="Choose a new password"
      subtitle={
        email ? (
          <Text style={[authStyles.body, { marginTop: spacing.sm }]}>
            Enter the code we sent to <Text style={authStyles.strong}>{email}</Text>.
          </Text>
        ) : (
          'Enter the code from your email and a new password.'
        )
      }
      overlay={toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    >
      <Step index={0}>
        <TextField
          label="Reset code"
          value={token}
          onChangeText={(v) => {
            setToken(v);
            if (errors.token) setErrors((e) => ({ ...e, token: undefined }));
          }}
          error={errors.token}
          autoCapitalize="none"
          autoCorrect={false}
          textContentType="oneTimeCode"
          autoFocus
          returnKeyType="next"
          onSubmitEditing={() => passwordRef.current?.focus()}
        />
      </Step>
      <Step index={1}>
        <TextField
          ref={passwordRef}
          label="New password"
          value={newPassword}
          onChangeText={(v) => {
            setNewPassword(v);
            if (errors.password) setErrors((e) => ({ ...e, password: undefined }));
          }}
          error={errors.password}
          secure
          autoCapitalize="none"
          autoCorrect={false}
          textContentType="newPassword"
          autoComplete="password-new"
          returnKeyType="go"
          onSubmitEditing={handleReset}
        />
        <PasswordRules value={newPassword} showErrors={!!errors.password} />
      </Step>
      <Step index={2}>
        <View style={authStyles.actions}>
          <PrimaryButton title={done ? 'Done' : 'Reset password'} loading={loading} disabled={done} onPress={handleReset} />
        </View>
      </Step>
    </AuthScaffold>
  );
}
