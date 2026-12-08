import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { colors, spacing, typography } from '@/helpers/designTokens';

/** The password rules (same as validatePassword), ticking off as they are met. */
const RULES: { label: string; ok: (v: string) => boolean }[] = [
  { label: '8+ characters', ok: (v) => v.length >= 8 },
  { label: 'Uppercase', ok: (v) => /[A-Z]/.test(v) },
  { label: 'Lowercase', ok: (v) => /[a-z]/.test(v) },
  { label: 'Number', ok: (v) => /[0-9]/.test(v) },
  { label: 'Symbol (!@#$%^&*)', ok: (v) => /[!@#$%^&*]/.test(v) },
];

export function PasswordRules({ value, showErrors = false }: { value: string; showErrors?: boolean }) {
  return (
    <View style={styles.wrap} accessibilityLabel="Password requirements">
      {RULES.map((r) => {
        const met = r.ok(value);
        const missed = showErrors && !met;
        return (
          <View key={r.label} style={styles.rule}>
            <Ionicons
              name={met ? 'checkmark-circle' : 'ellipse-outline'}
              size={14}
              color={met ? colors.success : missed ? colors.danger : colors.textFaint}
            />
            <Text style={[styles.text, met && styles.met, missed && styles.missed]}>{r.label}</Text>
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { flexDirection: 'row', flexWrap: 'wrap', columnGap: spacing.md, rowGap: 6, marginTop: -spacing.xs, marginBottom: spacing.md },
  rule: { flexDirection: 'row', alignItems: 'center', gap: 5 },
  text: { ...typography.caption, color: colors.textMuted },
  met: { color: colors.textSecondary },
  missed: { color: colors.danger },
});
