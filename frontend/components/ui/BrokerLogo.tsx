import React from 'react';
import { Image, StyleProp, StyleSheet, View, ViewStyle } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { colors } from '@/helpers/designTokens';

/**
 * Brokerage logos, bundled with the app (no network request). Shown only to identify the
 * user's own account at that brokerage. Simulated and unknown brokers get an icon tile.
 */
const LOGOS: Record<string, number> = {
  robinhood: require('@/assets/brokerages/robinhood.png'),
  fidelity: require('@/assets/brokerages/fidelity.png'),
  schwab: require('@/assets/brokerages/schwab.png'),
  webull: require('@/assets/brokerages/webull.png'),
  alpaca: require('@/assets/brokerages/alpaca.png'),
};

export function BrokerLogo({
  slug,
  size = 32,
  style,
}: {
  slug: string | null | undefined;
  size?: number;
  style?: StyleProp<ViewStyle>;
}) {
  const tile = { width: size, height: size, borderRadius: Math.round(size * 0.28) };
  const src = slug ? LOGOS[slug] : undefined;
  if (src) {
    return (
      <View style={[styles.tile, tile, style]} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
        <Image source={src} style={{ width: size, height: size }} resizeMode="cover" />
      </View>
    );
  }
  const simulated = slug === 'simulated';
  return (
    <View
      style={[styles.tile, tile, { backgroundColor: simulated ? colors.accentSoft : colors.surfaceRaised }, style]}
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
    >
      <Ionicons
        name={simulated ? 'flask-outline' : 'business-outline'}
        size={Math.round(size * 0.52)}
        color={simulated ? colors.accent : colors.textSecondary}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  tile: { overflow: 'hidden', alignItems: 'center', justifyContent: 'center', backgroundColor: '#FFFFFF' },
});
