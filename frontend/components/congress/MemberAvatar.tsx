import React, { useState } from 'react';
import { Image, StyleSheet, Text, View } from 'react-native';
import { apiAssetUrl } from '@/services/api/client';
import { httpsOnly } from '@/helpers/safeUrl';
import { colors } from '@/helpers/designTokens';

// Muted party tones that sit well on the dark theme.
const PARTY_COLORS: Record<string, string> = { D: '#5B8DEF', R: '#EF6A5B', I: '#A78BEA' };

export function partyColor(party: string | null | undefined): string {
  return (party && PARTY_COLORS[party]) || colors.textMuted;
}

/**
 * Official portrait (served by our API) with a thin party-coloured ring. Without one
 * (group trackers), the portfolio's own https image; initials as the last fallback.
 */
export function MemberAvatar({
  name,
  party,
  photoUrl,
  imageUrl,
  size = 44,
}: {
  name: string;
  party?: string | null;
  photoUrl?: string | null;
  imageUrl?: string | null;
  size?: number;
}) {
  const [failed, setFailed] = useState(false);
  const uri = apiAssetUrl(photoUrl) ?? httpsOnly(imageUrl);
  const ring = partyColor(party);
  const outer = size + 6;
  const initials = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join('');
  return (
    <View
      style={[styles.ring, { width: outer, height: outer, borderRadius: outer / 2, borderColor: ring }]}
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
    >
      {uri && !failed ? (
        <Image
          source={{ uri }}
          style={{ width: size, height: size, borderRadius: size / 2, backgroundColor: colors.surfaceRaised }}
          onError={() => setFailed(true)}
        />
      ) : (
        <View style={[styles.fallback, { width: size, height: size, borderRadius: size / 2, backgroundColor: ring + '26' }]}>
          <Text style={[styles.initials, { color: ring, fontSize: size * 0.36 }]}>{initials}</Text>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  ring: { borderWidth: 1.5, alignItems: 'center', justifyContent: 'center' },
  fallback: { alignItems: 'center', justifyContent: 'center' },
  initials: { fontWeight: '700' },
});
