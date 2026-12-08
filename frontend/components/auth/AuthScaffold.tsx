/**
 * The frame shared by the sign-in family of screens (register, reset, verify, forced
 * password change): the same dark canvas as the login, an optional back button that
 * never leaves the signed-out area, an optional small mark, a title that settles in,
 * and the content kept above the keyboard.
 */
import React from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { router } from 'expo-router';
import { BackButton } from '@/components/ui/Screen';
import { Reveal } from '@/components/ui/Reveal';
import { LogoMark } from '@/components/brand/LogoMark';
import { colors, layout, spacing, typography } from '@/helpers/designTokens';

interface AuthScaffoldProps {
  title: string;
  subtitle?: React.ReactNode;
  /** Show a back button (falls back to the sign-in screen when there is no history). */
  back?: boolean;
  /** Show the small brand mark above the title. */
  mark?: boolean;
  /** Something floated over the screen (a Toast). */
  overlay?: React.ReactNode;
  children: React.ReactNode;
}

export function AuthScaffold({ title, subtitle, back = true, mark = false, overlay, children }: AuthScaffoldProps) {
  return (
    <SafeAreaView style={styles.safe}>
      <KeyboardAvoidingView style={styles.fill} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        {back ? (
          <View style={styles.topBar}>
            <BackButton onPress={() => (router.canGoBack() ? router.back() : router.replace('/(auth)/login'))} />
          </View>
        ) : null}
        <ScrollView
          contentContainerStyle={styles.container}
          keyboardShouldPersistTaps="handled"
          showsVerticalScrollIndicator={false}
        >
          <Reveal offset={10} style={styles.head}>
            {mark ? (
              <View style={styles.mark}>
                <LogoMark size={56} />
              </View>
            ) : null}
            <Text style={styles.title} accessibilityRole="header">
              {title}
            </Text>
            {subtitle ? (
              typeof subtitle === 'string' ? <Text style={styles.subtitle}>{subtitle}</Text> : subtitle
            ) : null}
          </Reveal>
          {children}
        </ScrollView>
      </KeyboardAvoidingView>
      {overlay}
    </SafeAreaView>
  );
}

/** Fields and buttons that rise in one after another under the title. */
export function Step({ index, children }: { index: number; children: React.ReactNode }) {
  return <Reveal delay={80 + index * 60}>{children}</Reveal>;
}

export const authStyles = StyleSheet.create({
  actions: { marginTop: spacing.md, gap: spacing.sm + 4 },
  footer: { marginTop: spacing.xl, alignItems: 'center', gap: spacing.sm },
  muted: { ...typography.caption, color: colors.textMuted, textAlign: 'center' },
  link: { ...typography.caption, color: colors.accent, fontWeight: '600' },
  body: { ...typography.callout, color: colors.textSecondary, lineHeight: 22 },
  strong: { color: colors.textPrimary, fontWeight: '600' },
});

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  fill: { flex: 1 },
  topBar: { paddingHorizontal: layout.screenPadding, paddingTop: spacing.sm, minHeight: 48 },
  container: {
    flexGrow: 1,
    justifyContent: 'center',
    paddingHorizontal: layout.screenPadding + 4,
    paddingBottom: spacing.xl,
  },
  head: { marginBottom: spacing.xl },
  mark: { marginBottom: spacing.md },
  title: { ...typography.title, color: colors.textPrimary },
  subtitle: { ...typography.callout, color: colors.textMuted, marginTop: spacing.sm, lineHeight: 22 },
});
