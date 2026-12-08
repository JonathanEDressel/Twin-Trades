import React, { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { forgotPassword } from '@/services/auth';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { TextField } from '@/components/ui/TextField';
import { Toast } from '@/components/ui/Toast';
import { Reveal } from '@/components/ui/Reveal';
import { AuthScaffold, Step, authStyles } from '@/components/auth/AuthScaffold';
import { colors, spacing } from '@/helpers/designTokens';
import { validateEmail } from '@/helpers/validators';
import { ApiError } from '@/services/api/errors';

export default function ForgotPasswordScreen() {
  const [email, setEmail] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [sent, setSent] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);

  async function handleSubmit() {
    if (!validateEmail(email)) {
      setError('Enter a valid email address.');
      return;
    }
    setLoading(true);
    try {
      await forgotPassword({ email });
      setSent(true);
    } catch (err) {
      const message = err instanceof ApiError ? err.userMessage : 'Request failed.';
      setToast({ message, variant: 'error' });
    } finally {
      setLoading(false);
    }
  }

  const overlay = toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />;

  if (sent) {
    return (
      <AuthScaffold
        key="sent"
        title="Check your email"
        subtitle={
          <Text style={[authStyles.body, { marginTop: spacing.sm }]}>
            If an account exists for <Text style={authStyles.strong}>{email}</Text>, a reset code is on its way.
          </Text>
        }
        overlay={overlay}
      >
        <Reveal delay={120} style={styles.iconWrap}>
          <View style={styles.icon}>
            <Ionicons name="mail-open-outline" size={30} color={colors.accentTeal} />
          </View>
        </Reveal>
        <Step index={1}>
          <View style={authStyles.actions}>
            <PrimaryButton
              title="Enter reset code"
              onPress={() => router.push({ pathname: '/(auth)/reset-password', params: { email } })}
            />
            <PrimaryButton title="Use a different email" variant="ghost" onPress={() => setSent(false)} />
          </View>
        </Step>
      </AuthScaffold>
    );
  }

  return (
    <AuthScaffold
      key="form"
      title="Reset your password"
      subtitle="Enter your account's email and we'll send you a code."
      overlay={overlay}
    >
      <Step index={0}>
        <TextField
          label="Email"
          value={email}
          onChangeText={(v) => {
            setEmail(v);
            if (error) setError(null);
          }}
          error={error}
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType="email-address"
          textContentType="emailAddress"
          autoComplete="email"
          autoFocus
          returnKeyType="send"
          onSubmitEditing={handleSubmit}
        />
      </Step>
      <Step index={1}>
        <View style={authStyles.actions}>
          <PrimaryButton title="Send code" loading={loading} onPress={handleSubmit} />
        </View>
      </Step>
    </AuthScaffold>
  );
}

const styles = StyleSheet.create({
  iconWrap: { alignItems: 'center', marginBottom: spacing.lg },
  icon: {
    width: 72,
    height: 72,
    borderRadius: 36,
    backgroundColor: colors.tealSoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
