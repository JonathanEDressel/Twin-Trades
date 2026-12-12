import React from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { haptic } from '@/helpers/motion';

const TAP = 44;

export interface ChipOption<T extends string> {
  value: T;
  label: string;
  /** Shown after the label (e.g. a sort arrow). */
  icon?: keyof typeof Ionicons.glyphMap;
}

/** A horizontally scrolling row of 44pt chips. Wrapped so it never stretches vertically. */
export function FilterChips<T extends string>({
  options,
  value,
  onChange,
  label,
}: {
  options: ChipOption<T>[];
  value: T;
  onChange: (v: T) => void;
  label?: string;
}) {
  return (
    <View style={styles.chipsWrap} accessibilityRole="tablist" accessibilityLabel={label}>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chips}>
        {options.map((o) => {
          const active = o.value === value;
          return (
            <Pressable
              key={o.value}
              onPress={() => {
                haptic.select();
                onChange(o.value);
              }}
              style={({ pressed }) => [styles.chip, active && styles.chipActive, pressed && styles.chipPressed]}
              accessibilityRole="tab"
              accessibilityState={{ selected: active }}
              accessibilityLabel={o.label}
            >
              <Text style={[styles.chipText, active && styles.chipTextActive]} numberOfLines={1}>
                {o.label}
              </Text>
              {o.icon ? <Ionicons name={o.icon} size={13} color={active ? colors.textPrimary : colors.textMuted} /> : null}
            </Pressable>
          );
        })}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  chipsWrap: { flexGrow: 0, flexShrink: 0, marginTop: spacing.sm, marginHorizontal: -spacing.xs },
  chips: { gap: spacing.sm, paddingHorizontal: spacing.xs, paddingBottom: spacing.sm, alignItems: 'center' },
  chip: {
    minHeight: TAP,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    paddingHorizontal: spacing.md,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.background,
  },
  chipActive: { backgroundColor: colors.surfaceRaised, borderColor: colors.borderStrong },
  chipPressed: { backgroundColor: colors.surfacePressed },
  chipText: { ...typography.caption, fontWeight: '600', color: colors.textMuted },
  chipTextActive: { color: colors.textPrimary },
});
