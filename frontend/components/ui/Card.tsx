import React from 'react';
import { StyleProp, StyleSheet, Text, View, ViewStyle } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { PressableScale } from '@/components/ui/PressableScale';

interface CardProps {
  children: React.ReactNode;
  onPress?: () => void;
  style?: StyleProp<ViewStyle>;
  /** Tighter padding for dense content. */
  compact?: boolean;
  accessibilityLabel?: string;
}

/** A quiet surface. Pressable when given onPress. */
export function Card({ children, onPress, style, compact, accessibilityLabel }: CardProps) {
  const look = [styles.card, compact && styles.compact, style];
  if (onPress) {
    return (
      <PressableScale onPress={onPress} style={look} scaleTo={0.985} accessibilityRole="button" accessibilityLabel={accessibilityLabel}>
        {children}
      </PressableScale>
    );
  }
  return <View style={look}>{children}</View>;
}

type Tone = 'neutral' | 'accent' | 'success' | 'danger' | 'warning';

const TONES: Record<Tone, { bg: string; fg: string }> = {
  neutral: { bg: colors.surfaceRaised, fg: colors.textSecondary },
  accent: { bg: colors.accentSoft, fg: colors.accent },
  success: { bg: colors.tealSoft, fg: colors.success },
  danger: { bg: colors.dangerSoft, fg: colors.danger },
  warning: { bg: colors.warningSoft, fg: colors.warning },
};

/** A small rounded label (status, role, tag). */
export function Badge({ label, tone = 'neutral', style }: { label: string; tone?: Tone; style?: StyleProp<ViewStyle> }) {
  const t = TONES[tone];
  return (
    <View style={[styles.badge, { backgroundColor: t.bg }, style]}>
      <Text style={[styles.badgeText, { color: t.fg }]} numberOfLines={1}>
        {label}
      </Text>
    </View>
  );
}

/** A tinted note inside a screen: something to know or act on. One per screen at most. */
export function Callout({
  tone = 'accent',
  icon,
  title,
  children,
  action,
  style,
}: {
  tone?: Tone;
  icon?: keyof typeof Ionicons.glyphMap;
  title?: string;
  children?: React.ReactNode;
  action?: React.ReactNode;
  style?: StyleProp<ViewStyle>;
}) {
  const t = TONES[tone];
  return (
    <View style={[styles.callout, { backgroundColor: t.bg }, style]}>
      {icon ? <Ionicons name={icon} size={20} color={t.fg} style={{ marginTop: 1 }} /> : null}
      <View style={{ flex: 1, gap: 4 }}>
        {title ? <Text style={[styles.calloutTitle, { color: colors.textPrimary }]}>{title}</Text> : null}
        {typeof children === 'string' ? <Text style={styles.calloutText}>{children}</Text> : children}
        {action}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md + 4,
  },
  compact: { padding: spacing.md, borderRadius: radius.md },
  badge: {
    alignSelf: 'flex-start',
    borderRadius: radius.pill,
    paddingHorizontal: 10,
    paddingVertical: 3,
  },
  badgeText: { fontSize: 12, fontWeight: '600', letterSpacing: 0.2 },
  callout: {
    flexDirection: 'row',
    gap: spacing.sm + 4,
    borderRadius: radius.md,
    padding: spacing.md,
  },
  calloutTitle: { ...typography.callout, fontWeight: '600' },
  calloutText: { ...typography.caption, color: colors.textSecondary, lineHeight: 19 },
});
