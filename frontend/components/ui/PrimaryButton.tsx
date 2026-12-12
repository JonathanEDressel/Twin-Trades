import React from 'react';
import { ActivityIndicator, StyleSheet, Text, TouchableOpacityProps, View, ViewStyle } from 'react-native';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { PressableScale } from '@/components/ui/PressableScale';

interface PrimaryButtonProps extends Omit<TouchableOpacityProps, 'style'> {
  title: string;
  loading?: boolean;
  /**
   * primary: the one main action on a screen (light, high contrast).
   * secondary: other actions. ghost: low-emphasis text action. danger: destructive (soft).
   * destructive: the final, solid confirm of something destructive (e.g. in a delete sheet).
   */
  variant?: 'primary' | 'secondary' | 'danger' | 'destructive' | 'ghost';
  icon?: React.ReactNode;
  style?: ViewStyle;
}

const LOOK = {
  primary: { bg: colors.textPrimary, fg: colors.onLight, border: 'transparent' },
  secondary: { bg: colors.surfaceRaised, fg: colors.textPrimary, border: colors.border },
  danger: { bg: colors.dangerSoft, fg: colors.danger, border: 'transparent' },
  destructive: { bg: colors.danger, fg: '#FFFFFF', border: 'transparent' },
  ghost: { bg: 'transparent', fg: colors.accent, border: 'transparent' },
} as const;

export function PrimaryButton({
  title,
  loading = false,
  variant = 'primary',
  icon,
  style,
  disabled,
  onPress,
  accessibilityLabel,
  testID,
}: PrimaryButtonProps) {
  const look = LOOK[variant];
  const inactive = disabled || loading;
  return (
    <PressableScale
      onPress={onPress as never}
      disabled={inactive}
      haptics={variant === 'primary'}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? title}
      accessibilityState={{ disabled: !!inactive, busy: loading }}
      testID={testID}
      style={[
        styles.button,
        { backgroundColor: look.bg, borderColor: look.border },
        variant === 'ghost' && styles.ghost,
        style,
      ]}
    >
      {loading ? (
        <ActivityIndicator color={look.fg} size="small" />
      ) : (
        <View style={styles.row}>
          {icon}
          <Text style={[styles.label, { color: look.fg }]} numberOfLines={1}>
            {title}
          </Text>
        </View>
      )}
    </PressableScale>
  );
}

const styles = StyleSheet.create({
  button: {
    minHeight: 52,
    borderRadius: radius.pill,
    borderWidth: 1,
    paddingHorizontal: spacing.lg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  ghost: { minHeight: 44 },
  row: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  label: { ...typography.headline },
});
