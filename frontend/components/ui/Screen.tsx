import React from 'react';
import {
  KeyboardAvoidingView,
  Platform,
  RefreshControlProps,
  ScrollView,
  StyleProp,
  StyleSheet,
  Text,
  View,
  ViewStyle,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { colors, layout, spacing, typography } from '@/helpers/designTokens';
import { PressableScale } from '@/components/ui/PressableScale';
import { Reveal } from '@/components/ui/Reveal';

interface ScreenProps {
  /** Large title at the top of the content. */
  title?: string;
  subtitle?: string;
  /** Show a back button (default: true when not a tab screen). */
  back?: boolean;
  /** Something on the right of the top bar (an icon button). */
  right?: React.ReactNode;
  /** A tab screen: leaves room for the floating tab bar and hides back. */
  tab?: boolean;
  /** Wrap the content in a ScrollView (default true). */
  scroll?: boolean;
  refreshControl?: React.ReactElement<RefreshControlProps>;
  /** Content kept above the keyboard (forms). */
  keyboard?: boolean;
  contentStyle?: StyleProp<ViewStyle>;
  /** Pinned under the content, above the home indicator (a main button). */
  footer?: React.ReactNode;
  children?: React.ReactNode;
}

export function Screen({
  title,
  subtitle,
  back,
  right,
  tab = false,
  scroll = true,
  refreshControl,
  keyboard = false,
  contentStyle,
  footer,
  children,
}: ScreenProps) {
  const showBack = back ?? !tab;
  const bottom = tab ? layout.tabBarClearance : spacing.xl;

  const header = (
    <>
      {(showBack || right) && (
        <View style={styles.topBar}>
          {showBack ? <BackButton /> : <View />}
          {right ?? <View />}
        </View>
      )}
      {title ? (
        <Reveal offset={8} style={[styles.titleWrap, !showBack && !right && { marginTop: spacing.md }]}>
          <Text style={styles.title} accessibilityRole="header">
            {title}
          </Text>
          {subtitle ? <Text style={styles.subtitle}>{subtitle}</Text> : null}
        </Reveal>
      ) : null}
    </>
  );

  const body = scroll ? (
    <ScrollView
      contentContainerStyle={[styles.content, { paddingBottom: bottom }, contentStyle]}
      refreshControl={refreshControl}
      keyboardShouldPersistTaps="handled"
      showsVerticalScrollIndicator={false}
    >
      {header}
      {children}
    </ScrollView>
  ) : (
    <View style={[styles.content, styles.fill, contentStyle]}>
      {header}
      {children}
    </View>
  );

  return (
    <SafeAreaView style={styles.safe} edges={tab ? ['top'] : ['top', 'bottom']}>
      {keyboard ? (
        <KeyboardAvoidingView style={styles.fill} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
          {body}
          {footer ? <View style={styles.footer}>{footer}</View> : null}
        </KeyboardAvoidingView>
      ) : (
        <>
          {body}
          {footer ? <View style={styles.footer}>{footer}</View> : null}
        </>
      )}
    </SafeAreaView>
  );
}

export function BackButton({ onPress }: { onPress?: () => void }) {
  return (
    <PressableScale
      onPress={onPress ?? (() => (router.canGoBack() ? router.back() : router.replace('/(app)/(tabs)/')))}
      hitSlop={10}
      accessibilityRole="button"
      accessibilityLabel="Back"
      style={styles.iconButton}
    >
      <Ionicons name="chevron-back" size={20} color={colors.textPrimary} />
    </PressableScale>
  );
}

/** A round icon button for the top bar. */
export function IconButton({
  name,
  onPress,
  label,
}: {
  name: keyof typeof Ionicons.glyphMap;
  onPress: () => void;
  label: string;
}) {
  return (
    <PressableScale onPress={onPress} hitSlop={10} accessibilityRole="button" accessibilityLabel={label} style={styles.iconButton}>
      <Ionicons name={name} size={19} color={colors.textPrimary} />
    </PressableScale>
  );
}

/** A small uppercase label above a group of content. */
export function SectionLabel({ children, right }: { children: React.ReactNode; right?: React.ReactNode }) {
  return (
    <View style={styles.sectionRow}>
      <Text style={styles.section}>{children}</Text>
      {right}
    </View>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  fill: { flex: 1 },
  content: { paddingHorizontal: layout.screenPadding, paddingTop: spacing.sm },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: spacing.md,
    minHeight: 40,
  },
  iconButton: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: colors.surfaceRaised,
    alignItems: 'center',
    justifyContent: 'center',
  },
  titleWrap: { marginBottom: spacing.lg },
  title: { ...typography.title, color: colors.textPrimary },
  subtitle: { ...typography.callout, color: colors.textMuted, marginTop: spacing.xs, lineHeight: 21 },
  sectionRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginTop: spacing.lg,
    marginBottom: spacing.sm + 2,
  },
  section: { ...typography.overline, color: colors.textMuted },
  footer: {
    paddingHorizontal: layout.screenPadding,
    paddingTop: spacing.sm,
    paddingBottom: spacing.md,
    backgroundColor: colors.background,
  },
});
