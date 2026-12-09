import React, { useEffect, useRef, useState } from 'react';
import { Animated, KeyboardAvoidingView, Modal, Platform, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { useStepUpStore } from '@/stores/stepUpStore';
import { stepUpWithPassword } from '@/services/auth';
import { ApiError } from '@/services/api/errors';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { TextField } from '@/components/ui/TextField';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { duration, easing, haptic, prefersReducedMotion, NATIVE_DRIVER } from '@/helpers/motion';

/**
 * Asks the user to re-enter their password before a sensitive action
 * (connecting or removing a brokerage, deleting the account, admin deletions).
 * The password goes straight to /auth/step-up and is cleared from state after.
 *
 * Shown as a bottom sheet: the backdrop fades in and the sheet springs up; both
 * leave before the modal closes.
 */
export function StepUpModal() {
  const { visible, complete, cancel } = useStepUpStore();
  const insets = useSafeAreaInsets();
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [mounted, setMounted] = useState(visible);
  const progress = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    if (!visible) {
      setPassword('');
      setError(null);
      setLoading(false);
    }
  }, [visible]);

  useEffect(() => {
    const reduced = prefersReducedMotion();
    if (visible) {
      setMounted(true);
      progress.setValue(0);
      const anim = reduced
        ? Animated.timing(progress, { toValue: 1, duration: 1, useNativeDriver: NATIVE_DRIVER })
        : Animated.spring(progress, { toValue: 1, useNativeDriver: NATIVE_DRIVER, speed: 14, bounciness: 4 });
      anim.start();
      return () => anim.stop();
    }
    if (!mounted) return;
    const anim = Animated.timing(progress, {
      toValue: 0,
      duration: reduced ? 1 : duration.base,
      easing: easing.inOut,
      useNativeDriver: NATIVE_DRIVER,
    });
    anim.start(() => setMounted(false));
    return () => anim.stop();
    // eslint-disable-next-line react-hooks/exhaustive-deps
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
      haptic.error();
      if (e instanceof ApiError && e.code === 'RATE_LIMITED') {
        setError('Too many attempts. Please wait a few minutes and try again.');
      } else {
        setError('That password is not correct.');
      }
    } finally {
      setLoading(false);
    }
  }

  function onCancel() {
    if (!loading) cancel();
  }

  return (
    <Modal visible={mounted} transparent animationType="none" onRequestClose={onCancel} statusBarTranslucent>
      <Animated.View style={[styles.backdrop, { opacity: progress }]}>
        <Pressable style={StyleSheet.absoluteFill} onPress={onCancel} accessibilityLabel="Cancel" />
      </Animated.View>
      <KeyboardAvoidingView
        style={[styles.holder, { pointerEvents: 'box-none' }]}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <Animated.View
          style={[
            styles.sheet,
            { paddingBottom: Math.max(insets.bottom, spacing.md) + spacing.sm },
            {
              transform: [{ translateY: progress.interpolate({ inputRange: [0, 1], outputRange: [420, 0] }) }],
            },
          ]}
          accessibilityViewIsModal
        >
          <View style={styles.handle} />
          <View style={styles.icon}>
            <Ionicons name="lock-closed" size={22} color={colors.accent} />
          </View>
          <Text style={styles.title} accessibilityRole="header">
            Confirm it's you
          </Text>
          <Text style={styles.body}>Enter your password to continue. This protects sensitive actions on your account.</Text>
          <TextField
            label="Password"
            value={password}
            onChangeText={(v) => {
              setPassword(v);
              if (error) setError(null);
            }}
            error={error}
            secure
            autoCapitalize="none"
            autoCorrect={false}
            autoComplete="current-password"
            textContentType="password"
            autoFocus
            onSubmitEditing={onConfirm}
            returnKeyType="done"
          />
          <PrimaryButton title="Confirm" onPress={onConfirm} loading={loading} disabled={!password} />
          <PrimaryButton title="Cancel" variant="ghost" onPress={onCancel} disabled={loading} style={styles.cancel} />
        </Animated.View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: { ...StyleSheet.absoluteFillObject, backgroundColor: colors.overlay },
  holder: { flex: 1, justifyContent: 'flex-end' },
  sheet: {
    backgroundColor: colors.surface,
    borderTopLeftRadius: radius.lg + 6,
    borderTopRightRadius: radius.lg + 6,
    borderWidth: 1,
    borderBottomWidth: 0,
    borderColor: colors.borderStrong,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
  },
  handle: {
    alignSelf: 'center',
    width: 40,
    height: 4,
    borderRadius: 2,
    backgroundColor: colors.borderStrong,
    marginBottom: spacing.lg,
  },
  icon: {
    width: 48,
    height: 48,
    borderRadius: 24,
    backgroundColor: colors.accentSoft,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: spacing.md,
  },
  title: { ...typography.headline, fontSize: 20, color: colors.textPrimary },
  body: { ...typography.callout, color: colors.textMuted, marginTop: spacing.xs, marginBottom: spacing.lg, lineHeight: 21 },
  cancel: { marginTop: spacing.xs },
});
