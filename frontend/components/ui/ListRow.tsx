import React from 'react';
import { StyleProp, StyleSheet, Text, View, ViewStyle } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { PressableScale } from '@/components/ui/PressableScale';

/** Rows grouped on one surface with hairlines between them (iOS inset-grouped style). */
export function ListGroup({ children, style }: { children: React.ReactNode; style?: StyleProp<ViewStyle> }) {
  const items = React.Children.toArray(children).filter(Boolean);
  return (
    <View style={[styles.group, style]}>
      {items.map((child, i) => (
        <View key={i}>
          {child}
          {i < items.length - 1 && <View style={styles.hairline} />}
        </View>
      ))}
    </View>
  );
}

interface ListRowProps {
  title: string;
  subtitle?: string;
  icon?: keyof typeof Ionicons.glyphMap;
  iconColor?: string;
  /** A custom element in the icon's place (e.g. a logo). */
  leading?: React.ReactNode;
  /** Text on the right (a value or state). */
  value?: string;
  /** Anything on the right instead of value + chevron (a Switch, a Badge). */
  trailing?: React.ReactNode;
  onPress?: () => void;
  destructive?: boolean;
  /** Show the chevron (default: when pressable and no trailing). */
  chevron?: boolean;
}

export function ListRow({
  title,
  subtitle,
  icon,
  iconColor,
  leading,
  value,
  trailing,
  onPress,
  destructive,
  chevron,
}: ListRowProps) {
  const showChevron = chevron ?? (!!onPress && !trailing);
  const content = (
    <View style={styles.row}>
      {leading ?? null}
      {!leading && icon ? (
        <View style={[styles.iconWrap, destructive && { backgroundColor: colors.dangerSoft }]}>
          <Ionicons name={icon} size={18} color={destructive ? colors.danger : iconColor ?? colors.textSecondary} />
        </View>
      ) : null}
      <View style={styles.text}>
        <Text style={[styles.title, destructive && { color: colors.danger }]} numberOfLines={1}>
          {title}
        </Text>
        {subtitle ? (
          <Text style={styles.subtitle} numberOfLines={2}>
            {subtitle}
          </Text>
        ) : null}
      </View>
      {value ? (
        <Text style={styles.value} numberOfLines={1}>
          {value}
        </Text>
      ) : null}
      {trailing}
      {showChevron ? <Ionicons name="chevron-forward" size={16} color={colors.textFaint} /> : null}
    </View>
  );
  if (!onPress) return content;
  return (
    <PressableScale onPress={onPress} scaleTo={0.985} accessibilityRole="button" accessibilityLabel={title}>
      {content}
    </PressableScale>
  );
}

const styles = StyleSheet.create({
  group: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    overflow: 'hidden',
  },
  hairline: { height: StyleSheet.hairlineWidth, backgroundColor: colors.borderStrong, marginLeft: 60 },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    paddingHorizontal: spacing.md,
    paddingVertical: 14,
    minHeight: 56,
  },
  iconWrap: {
    width: 32,
    height: 32,
    borderRadius: 10,
    backgroundColor: colors.surfaceRaised,
    alignItems: 'center',
    justifyContent: 'center',
  },
  text: { flex: 1 },
  title: { ...typography.body, color: colors.textPrimary },
  subtitle: { ...typography.caption, color: colors.textMuted, marginTop: 2, lineHeight: 18 },
  value: { ...typography.callout, color: colors.textMuted, maxWidth: '45%' },
});
