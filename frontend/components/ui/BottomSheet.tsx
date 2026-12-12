import React, { useEffect, useRef } from 'react';
import { Animated, KeyboardAvoidingView, Modal, Platform, Pressable, StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { PressableScale } from '@/components/ui/PressableScale';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { easing, prefersReducedMotion, NATIVE_DRIVER } from '@/helpers/motion';

/** A bottom sheet: dimmed backdrop (tap to close), rises in (still with Reduce Motion). */
export function BottomSheet({ open, onClose, children }: { open: boolean; onClose: () => void; children: React.ReactNode }) {
  const rise = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    if (!open) return;
    if (prefersReducedMotion()) {
      rise.setValue(1);
      return;
    }
    rise.setValue(0);
    Animated.timing(rise, { toValue: 1, duration: 300, easing: easing.out, useNativeDriver: NATIVE_DRIVER }).start();
  }, [open]);
  return (
    <Modal visible={open} transparent animationType="fade" onRequestClose={onClose} statusBarTranslucent>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={styles.backdrop}>
        <Pressable style={StyleSheet.absoluteFill} onPress={onClose} accessibilityLabel="Close" />
        <Animated.View
          style={[
            styles.sheet,
            { opacity: rise, transform: [{ translateY: rise.interpolate({ inputRange: [0, 1], outputRange: [48, 0] }) }] },
          ]}
          accessibilityViewIsModal
        >
          <View style={styles.grabber} />
          {children}
        </Animated.View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

/** Icon, title, "portfolio · account" and a close button. */
export function SheetHeader({
  icon,
  leading,
  tone,
  toneBg,
  title,
  subtitle,
  onClose,
}: {
  icon: keyof typeof Ionicons.glyphMap;
  /** Shown instead of the icon (e.g. the broker's logo). */
  leading?: React.ReactNode;
  tone: string;
  toneBg: string;
  title: string;
  subtitle: string;
  onClose: () => void;
}) {
  return (
    <View style={styles.sheetHeader}>
      {leading ?? (
        <View style={[styles.headerIcon, { backgroundColor: toneBg }]}>
          <Ionicons name={icon} size={20} color={tone} />
        </View>
      )}
      <View style={styles.flex}>
        <Text style={styles.sheetTitle} accessibilityRole="header">
          {title}
        </Text>
        <Text style={styles.sheetSubtitle} numberOfLines={1}>
          {subtitle}
        </Text>
      </View>
      <PressableScale onPress={onClose} style={styles.closeBtn} hitSlop={10} accessibilityRole="button" accessibilityLabel="Close">
        <Ionicons name="close" size={18} color={colors.textSecondary} />
      </PressableScale>
    </View>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  backdrop: { flex: 1, backgroundColor: colors.overlay, justifyContent: 'flex-end' },
  sheet: {
    backgroundColor: colors.surface,
    borderTopLeftRadius: radius.lg + 8,
    borderTopRightRadius: radius.lg + 8,
    borderWidth: 1,
    borderBottomWidth: 0,
    borderColor: colors.border,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xl,
    maxHeight: '92%',
    width: '100%',
    maxWidth: 560,
    alignSelf: 'center',
  },
  grabber: {
    alignSelf: 'center',
    width: 36,
    height: 5,
    borderRadius: 3,
    backgroundColor: colors.borderStrong,
    marginBottom: spacing.md,
  },
  sheetHeader: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm + 4 },
  headerIcon: { width: 40, height: 40, borderRadius: 20, alignItems: 'center', justifyContent: 'center' },
  sheetTitle: { ...typography.headline, fontSize: 19, color: colors.textPrimary },
  sheetSubtitle: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  closeBtn: {
    width: 32,
    height: 32,
    borderRadius: 16,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.surfaceRaised,
  },
});
