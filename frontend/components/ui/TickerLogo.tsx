import React, { useState } from 'react';
import { Image, StyleSheet, Text, View, ViewStyle, StyleProp } from 'react-native';
import { apiAssetUrl } from '@/services/api/client';
import { colors } from '@/helpers/designTokens';

/** Tickers our API has no logo for, so each is asked about once per app session. */
const missing = new Set<string>();

/** The path our API serves a ticker's logo from (never the provider's own URL). */
export function tickerLogoPath(symbol: string): string {
  return `/tickers/${encodeURIComponent(symbol.trim().toUpperCase())}/logo`;
}

/** Stable, quiet colours for the letter fallback, picked from the symbol. */
const MONOGRAM_TONES = ['#2F6FE8', '#16B98F', '#8B5CF6', '#E0913A', '#D9467A', '#3AA6C9', '#6B7A99'];

function toneFor(symbol: string): string {
  let h = 0;
  for (let i = 0; i < symbol.length; i++) h = (h * 31 + symbol.charCodeAt(i)) >>> 0;
  return MONOGRAM_TONES[h % MONOGRAM_TONES.length];
}

/**
 * A company's logo as a rounded tile, or its letters when there's none. Decorative:
 * the ticker is always shown as text next to it (screen readers read that), so the logo
 * itself is hidden from accessibility.
 */
export function TickerLogo({
  symbol,
  size = 28,
  style,
}: {
  symbol: string;
  size?: number;
  style?: StyleProp<ViewStyle>;
}) {
  const sym = (symbol ?? '').trim().toUpperCase();
  const [failed, setFailed] = useState(() => !sym || missing.has(sym));
  const radius = Math.round(size * 0.28);
  const uri = sym ? apiAssetUrl(tickerLogoPath(sym)) : null;

  const tile: ViewStyle = { width: size, height: size, borderRadius: radius };

  if (failed || !uri) {
    const letters = sym.replace(/[^A-Z0-9]/g, '').slice(0, sym.length > 3 ? 2 : 3) || '?';
    return (
      <View
        style={[styles.monogram, tile, { backgroundColor: toneFor(sym) }, style]}
        accessibilityElementsHidden
        importantForAccessibility="no-hide-descendants"
      >
        <Text
          style={[styles.letters, { fontSize: Math.max(8, size * (letters.length > 2 ? 0.3 : 0.38)) }]}
          numberOfLines={1}
          allowFontScaling={false}
        >
          {letters}
        </Text>
      </View>
    );
  }

  return (
    <View
      style={[styles.tile, tile, style]}
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
    >
      {/* The server pads cutout logos onto their own tile (white, or dark for white logos),
          so every logo fills the tile edge to edge. */}
      <Image
        source={{ uri }}
        style={{ width: size, height: size }}
        resizeMode="cover"
        onError={() => {
          missing.add(sym);
          setFailed(true);
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  // Quiet placeholder while the image loads; the image brings its own tile colour.
  tile: {
    backgroundColor: colors.surfaceRaised,
    alignItems: 'center',
    justifyContent: 'center',
    overflow: 'hidden',
  },
  monogram: { alignItems: 'center', justifyContent: 'center' },
  letters: { color: colors.textPrimary, fontWeight: '800', letterSpacing: 0.2 },
});
