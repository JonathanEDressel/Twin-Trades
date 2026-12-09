/**
 * Small building blocks shared by the admin screens, sized for phones (44pt targets).
 * Built only from design tokens and the components in components/ui.
 */
import React from 'react';
import {
  Alert,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { ApiError } from '@/services/api/errors';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { haptic } from '@/helpers/motion';

export const TAP = 44;

/** The server's reason, or the fallback. Null when the user cancelled the password prompt. */
export function errorMessage(e: unknown, fallback: string): string | null {
  if (e instanceof ApiError) {
    if (e.code === 'STEP_UP_CANCELLED') return null;
    return e.userMessage || fallback;
  }
  return fallback;
}

/**
 * Ask before a consequential action. Alert buttons do nothing on react-native-web, so the
 * web build uses the browser's confirm dialog.
 */
export function confirmAction({
  title,
  message,
  confirmText = 'Confirm',
  destructive = false,
}: {
  title: string;
  message: string;
  confirmText?: string;
  destructive?: boolean;
}): Promise<boolean> {
  if (Platform.OS === 'web') {
    const ok = typeof window !== 'undefined' && typeof window.confirm === 'function'
      ? window.confirm(`${title}\n\n${message}`)
      : false;
    return Promise.resolve(ok);
  }
  return new Promise((resolve) => {
    Alert.alert(
      title,
      message,
      [
        { text: 'Cancel', style: 'cancel', onPress: () => resolve(false) },
        { text: confirmText, style: destructive ? 'destructive' : 'default', onPress: () => resolve(true) },
      ],
      { cancelable: true, onDismiss: () => resolve(false) },
    );
  });
}

// ── Filters ─────────────────────────────────────────────────────────────────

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

/** A pill search field (44pt). */
export function SearchField({
  value,
  onChangeText,
  placeholder,
  label,
}: {
  value: string;
  onChangeText: (v: string) => void;
  placeholder: string;
  label: string;
}) {
  return (
    <View style={styles.search}>
      <Ionicons name="search" size={17} color={colors.textMuted} />
      <TextInput
        style={styles.searchInput}
        placeholder={placeholder}
        placeholderTextColor={colors.textFaint}
        selectionColor={colors.accent}
        keyboardAppearance="dark"
        value={value}
        onChangeText={onChangeText}
        autoCapitalize="none"
        autoCorrect={false}
        returnKeyType="search"
        accessibilityLabel={label}
      />
      {value ? (
        <Pressable onPress={() => onChangeText('')} hitSlop={8} accessibilityRole="button" accessibilityLabel="Clear search" style={styles.clear}>
          <Ionicons name="close-circle" size={18} color={colors.textMuted} />
        </Pressable>
      ) : null}
    </View>
  );
}

// ── Bottom sheet ────────────────────────────────────────────────────────────

/** A bottom sheet: grabber, title, scrolling body and actions pinned above the home indicator. */
export function AdminSheet({
  visible,
  title,
  subtitle,
  onClose,
  children,
  footer,
}: {
  visible: boolean;
  title: string;
  subtitle?: string;
  onClose: () => void;
  children: React.ReactNode;
  footer?: React.ReactNode;
}) {
  const insets = useSafeAreaInsets();
  return (
    <Modal visible={visible} animationType="slide" transparent onRequestClose={onClose} statusBarTranslucent>
      <KeyboardAvoidingView style={styles.modalRoot} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <Pressable style={styles.backdrop} onPress={onClose} accessibilityRole="button" accessibilityLabel="Close" />
        <View style={[styles.sheet, { paddingBottom: Math.max(insets.bottom, spacing.md) }]}>
          <View style={styles.grabber} />
          <View style={styles.sheetHeader}>
            <View style={{ flex: 1 }}>
              <Text style={styles.sheetTitle} numberOfLines={2} accessibilityRole="header">
                {title}
              </Text>
              {subtitle ? <Text style={styles.sheetSubtitle}>{subtitle}</Text> : null}
            </View>
            <Pressable onPress={onClose} style={styles.sheetClose} accessibilityRole="button" accessibilityLabel="Close">
              <Ionicons name="close" size={20} color={colors.textSecondary} />
            </Pressable>
          </View>
          <ScrollView
            style={styles.sheetBody}
            contentContainerStyle={{ paddingBottom: spacing.md }}
            keyboardShouldPersistTaps="handled"
            showsVerticalScrollIndicator={false}
            bounces={false}
          >
            {children}
          </ScrollView>
          {footer ? <View style={styles.sheetFooter}>{footer}</View> : null}
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

// ── Display ─────────────────────────────────────────────────────────────────

type Tone = 'default' | 'success' | 'danger' | 'warning' | 'muted';

const TONE_COLORS: Record<Tone, string> = {
  default: colors.textPrimary,
  success: colors.success,
  danger: colors.danger,
  warning: colors.warning,
  muted: colors.textMuted,
};

/** A compact figure with a label. Put two or three in a `StatGrid`. */
export function StatTile({ label, value, tone = 'default', hint }: { label: string; value: string; tone?: Tone; hint?: string }) {
  return (
    <View style={styles.tile} accessible accessibilityLabel={`${label}: ${value}`}>
      <Text style={styles.tileLabel} numberOfLines={1}>
        {label}
      </Text>
      <Text style={[styles.tileValue, { color: TONE_COLORS[tone] }]} numberOfLines={1} adjustsFontSizeToFit>
        {value}
      </Text>
      {hint ? (
        <Text style={styles.tileHint} numberOfLines={1}>
          {hint}
        </Text>
      ) : null}
    </View>
  );
}

export function StatGrid({ children }: { children: React.ReactNode }) {
  return <View style={styles.grid}>{children}</View>;
}

/** A label/value line inside a card; wraps instead of overflowing. */
export function KeyValue({ label, value, tone = 'default' }: { label: string; value: string; tone?: Tone }) {
  return (
    <View style={styles.kv}>
      <Text style={styles.kvLabel}>{label}</Text>
      <Text style={[styles.kvValue, { color: TONE_COLORS[tone] }]} selectable>
        {value}
      </Text>
    </View>
  );
}

/** "not_enough_cash" → "Not enough cash". */
export function humanize(code: string | null | undefined): string {
  if (!code) return '';
  const words = code.replace(/[_-]+/g, ' ').trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export type BadgeTone = 'neutral' | 'accent' | 'success' | 'danger' | 'warning';

/** Badge tone for batch, order and trade statuses. */
export function statusTone(status: string | null | undefined): BadgeTone {
  switch (status) {
    case 'completed':
    case 'filled':
      return 'success';
    case 'failed':
    case 'blocked':
      return 'danger';
    case 'partial':
    case 'deferred':
    case 'executing':
    case 'submitting':
    case 'submitted':
      return 'warning';
    case 'confirmed':
    case 'previewed':
    case 'planned':
      return 'accent';
    default:
      return 'neutral';
  }
}

const BROKER_NAMES: Record<string, string> = {
  fidelity: 'Fidelity',
  robinhood: 'Robinhood',
  alpaca: 'Alpaca',
  schwab: 'Schwab',
  webull: 'Webull',
  simulated: 'Simulated',
};

export function brokerName(slug: string | null | undefined): string {
  if (!slug) return 'Unknown';
  return BROKER_NAMES[slug] ?? humanize(slug);
}

/** "Load more" footer / spacer for lists. */
export function ListFooterSpace() {
  return <View style={{ height: spacing.xl }} />;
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

  search: {
    minHeight: TAP,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    backgroundColor: colors.surface,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: colors.border,
    paddingLeft: spacing.md,
    paddingRight: spacing.xs,
  },
  searchInput: { flex: 1, ...typography.callout, color: colors.textPrimary, paddingVertical: 11, minWidth: 0 },
  clear: { width: 36, height: 36, alignItems: 'center', justifyContent: 'center' },

  modalRoot: { flex: 1, justifyContent: 'flex-end' },
  backdrop: { ...StyleSheet.absoluteFillObject, backgroundColor: colors.overlay },
  sheet: {
    backgroundColor: colors.surface,
    borderTopLeftRadius: radius.lg,
    borderTopRightRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    maxHeight: '92%',
    width: '100%',
    maxWidth: 640,
    alignSelf: 'center',
  },
  grabber: {
    alignSelf: 'center',
    width: 36,
    height: 5,
    borderRadius: 3,
    backgroundColor: colors.borderStrong,
    marginBottom: spacing.sm,
  },
  sheetHeader: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.sm, marginBottom: spacing.md },
  sheetTitle: { ...typography.headline, color: colors.textPrimary, paddingTop: spacing.sm + 2 },
  sheetSubtitle: { ...typography.caption, color: colors.textMuted, marginTop: 4 },
  sheetClose: {
    width: TAP,
    height: TAP,
    borderRadius: TAP / 2,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.surfaceRaised,
  },
  sheetBody: { flexGrow: 0 },
  sheetFooter: {
    gap: spacing.sm,
    paddingTop: spacing.sm + 4,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.borderStrong,
  },

  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  tile: {
    flexGrow: 1,
    flexBasis: '30%',
    minWidth: 96,
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.sm + 4,
    paddingVertical: spacing.sm + 4,
  },
  tileLabel: { ...typography.overline, color: colors.textMuted },
  tileValue: { ...typography.headline, ...typography.number, marginTop: 6 },
  tileHint: { ...typography.caption, color: colors.textMuted, marginTop: 2 },

  kv: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: spacing.sm,
    minHeight: 32,
    paddingVertical: 4,
  },
  kvLabel: { ...typography.callout, color: colors.textMuted, flexShrink: 1 },
  kvValue: { ...typography.callout, ...typography.number, fontWeight: '600', flexShrink: 1, textAlign: 'right' },
});
