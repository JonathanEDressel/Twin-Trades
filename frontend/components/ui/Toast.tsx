import React, { useEffect, useRef } from 'react';
import { Animated, Platform, StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { duration as motion, easing, haptic, prefersReducedMotion } from '@/helpers/motion';

type ToastVariant = 'success' | 'error' | 'info';

interface ToastProps {
  message: string;
  variant?: ToastVariant;
  visible: boolean;
  onHide: () => void;
  duration?: number;
}

const ICON: Record<ToastVariant, { name: keyof typeof Ionicons.glyphMap; color: string }> = {
  success: { name: 'checkmark-circle', color: colors.success },
  error: { name: 'alert-circle', color: colors.danger },
  info: { name: 'information-circle', color: colors.accent },
};

/** A quiet banner that drops in from the top, then leaves on its own. */
export function Toast({ message, variant = 'info', visible, onHide, duration = 3200 }: ToastProps) {
  const progress = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    if (!visible) return;
    if (variant === 'error') haptic.error();
    else if (variant === 'success') haptic.success();
    const reduced = prefersReducedMotion();
    const anim = Animated.sequence([
      reduced
        ? Animated.timing(progress, { toValue: 1, duration: 1, useNativeDriver: true })
        : Animated.spring(progress, { toValue: 1, useNativeDriver: true, speed: 16, bounciness: 5 }),
      Animated.delay(duration),
      Animated.timing(progress, { toValue: 0, duration: motion.base, easing: easing.inOut, useNativeDriver: true }),
    ]);
    anim.start(({ finished }) => finished && onHide());
    return () => anim.stop();
  }, [visible, message]);

  if (!visible) return null;
  const icon = ICON[variant];

  return (
    <Animated.View
      pointerEvents="none"
      accessibilityLiveRegion="polite"
      accessibilityRole="alert"
      style={[
        styles.container,
        {
          opacity: progress,
          transform: [{ translateY: progress.interpolate({ inputRange: [0, 1], outputRange: [-24, 0] }) }],
        },
      ]}
    >
      <View style={styles.inner}>
        <Ionicons name={icon.name} size={20} color={icon.color} />
        <Text style={styles.text}>{message}</Text>
      </View>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  container: {
    position: 'absolute',
    top: Platform.OS === 'ios' ? 58 : 28,
    left: spacing.md,
    right: spacing.md,
    zIndex: 999,
    elevation: 12,
  },
  inner: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 2,
    backgroundColor: colors.surfaceRaised,
    borderColor: colors.borderStrong,
    borderWidth: 1,
    borderRadius: radius.md,
    paddingVertical: spacing.sm + 6,
    paddingHorizontal: spacing.md,
    shadowColor: '#000',
    shadowOpacity: 0.45,
    shadowRadius: 20,
    shadowOffset: { width: 0, height: 10 },
  },
  text: { ...typography.callout, color: colors.textPrimary, flex: 1, lineHeight: 20 },
});
