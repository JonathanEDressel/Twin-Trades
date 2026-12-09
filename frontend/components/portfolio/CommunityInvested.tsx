import React, { useEffect, useRef, useState } from 'react';
import { Animated, StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { easing, prefersReducedMotion, NATIVE_DRIVER } from '@/helpers/motion';

const whole = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });

/**
 * "$124,000 invested by Twin Trades members". The server sends this only above $50,000,
 * already rounded to the nearest thousand; the figure counts up once when it appears.
 */
export function CommunityInvested({ amount }: { amount: string }) {
  const target = Math.round(Number(amount) || 0);
  const reduced = prefersReducedMotion();
  const [shown, setShown] = useState(reduced ? target : 0);
  const count = useRef(new Animated.Value(0)).current;
  const glow = useRef(new Animated.Value(reduced ? 1 : 0)).current;

  useEffect(() => {
    if (reduced) {
      setShown(target);
      return;
    }
    const id = count.addListener(({ value }) => setShown(Math.round((value * target) / 1000) * 1000));
    const anim = Animated.parallel([
      Animated.timing(count, { toValue: 1, duration: 1100, delay: 200, easing: easing.out, useNativeDriver: false }),
      Animated.timing(glow, { toValue: 1, duration: 500, delay: 100, easing: easing.out, useNativeDriver: NATIVE_DRIVER }),
    ]);
    anim.start(() => setShown(target));
    return () => {
      anim.stop();
      count.removeListener(id);
    };
  }, [target]);

  if (!target) return null;
  return (
    <Animated.View
      style={[styles.wrap, { opacity: glow, transform: [{ scale: glow.interpolate({ inputRange: [0, 1], outputRange: [0.97, 1] }) }] }]}
      accessible
      accessibilityLabel={`About ${whole.format(target)} invested by Twin Trades members`}
    >
      <View style={styles.icon}>
        <Ionicons name="people" size={16} color={colors.success} />
      </View>
      <View style={{ flex: 1 }}>
        <Text style={styles.amount}>{whole.format(shown)}</Text>
        <Text style={styles.label}>invested by Twin Trades members</Text>
      </View>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    backgroundColor: colors.tealSoft,
    borderRadius: radius.lg,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 4,
    marginTop: spacing.md,
  },
  icon: {
    width: 32,
    height: 32,
    borderRadius: 16,
    backgroundColor: colors.background,
    alignItems: 'center',
    justifyContent: 'center',
  },
  amount: { ...typography.headline, ...typography.number, color: colors.textPrimary },
  label: { ...typography.caption, color: colors.textSecondary, marginTop: 1 },
});
