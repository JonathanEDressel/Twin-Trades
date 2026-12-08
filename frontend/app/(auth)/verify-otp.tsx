import React, { useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { router, useLocalSearchParams } from 'expo-router';
import { requestOtp, verifyOtp } from '@/services/auth';
import { useAuthStore } from '@/stores/authStore';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { AuthScaffold, Step, authStyles } from '@/components/auth/AuthScaffold';
import { CodeInput } from '@/components/auth/CodeInput';
import { RequestOtpPayload } from '@/models/AuthToken';
import { colors, spacing } from '@/helpers/designTokens';
import { ApiError } from '@/services/api/errors';

type OtpPurpose = 'login_2fa' | 'password_reset';
const CODE_LENGTH = 6;
const RESEND_SECONDS = 30;

export default function VerifyOtpScreen() {
  const params = useLocalSearchParams<{ purpose?: string }>();
  // Only the two purposes the API knows; anything else is treated as sign-in 2FA.
  const purpose: OtpPurpose = params.purpose === 'password_reset' ? 'password_reset' : 'login_2fa';
  const user = useAuthStore((s) => s.user);

  const [otp, setOtp] = useState('');
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(false);
  const [resending, setResending] = useState(false);
  const [wait, setWait] = useState(RESEND_SECONDS);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);

  useEffect(() => {
    sendCode();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (wait <= 0) return;
    const t = setTimeout(() => setWait((w) => w - 1), 1000);
    return () => clearTimeout(t);
  }, [wait]);

  // The API's request-otp accepts login_2fa and step_up only; password-reset codes come from /auth/forgot-password.
  const requestPayload = { purpose } as RequestOtpPayload;

  async function sendCode() {
    try {
      await requestOtp(requestPayload);
    } catch {
      setToast({ message: 'Failed to send verification code.', variant: 'error' });
    }
  }

  async function handleResend() {
    setResending(true);
    try {
      await requestOtp(requestPayload);
      setOtp('');
      setError(false);
      setWait(RESEND_SECONDS);
      setToast({ message: 'A new code has been sent.', variant: 'success' });
    } catch (err) {
      const message = err instanceof ApiError ? err.userMessage : 'Failed to resend code.';
      setToast({ message, variant: 'error' });
    } finally {
      setResending(false);
    }
  }

  async function handleVerify(code: string = otp) {
    if (loading) return;
    if (!code.trim()) {
      setError(true);
      setToast({ message: 'Please enter the verification code.', variant: 'error' });
      return;
    }

    setLoading(true);
    setError(false);
    try {
      await verifyOtp({ otp: code.trim(), purpose });
      setToast({ message: 'Verified successfully.', variant: 'success' });
      setTimeout(() => router.replace('/(app)/(tabs)/'), 1000);
    } catch (err) {
      setError(true);
      setOtp('');
      const message = err instanceof ApiError ? err.userMessage : 'Verification failed.';
      setToast({ message, variant: 'error' });
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthScaffold
      title="Enter your code"
      subtitle={
        <Text style={[authStyles.body, { marginTop: spacing.sm }]}>
          We sent a 6-digit code to <Text style={authStyles.strong}>{user?.email ?? 'your email'}</Text>.
        </Text>
      }
      overlay={toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    >
      <Step index={0}>
        <CodeInput
          value={otp}
          length={CODE_LENGTH}
          onChange={(v) => {
            setOtp(v);
            if (error) setError(false);
          }}
          onComplete={(code) => handleVerify(code)}
          error={error}
        />
      </Step>
      <Step index={1}>
        <View style={authStyles.actions}>
          <PrimaryButton
            title="Verify"
            loading={loading}
            disabled={otp.length < CODE_LENGTH}
            onPress={() => handleVerify()}
          />
        </View>
        <View style={styles.resend}>
          {wait > 0 ? (
            <Text style={authStyles.muted}>You can resend a code in {wait}s</Text>
          ) : (
            <Pressable onPress={handleResend} disabled={resending} hitSlop={8} accessibilityRole="button">
              <Text style={[authStyles.link, resending && { color: colors.textMuted }]}>
                {resending ? 'Sending…' : 'Resend code'}
              </Text>
            </Pressable>
          )}
        </View>
      </Step>
    </AuthScaffold>
  );
}

const styles = StyleSheet.create({
  resend: { alignItems: 'center', marginTop: spacing.lg, minHeight: 20 },
});
