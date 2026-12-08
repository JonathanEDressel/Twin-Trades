import React, { useState } from 'react';
import { Image, StyleSheet, Text, View } from 'react-native';
import { apiAssetUrl } from '@/services/api/client';
import { colors } from '@/helpers/designTokens';

const PARTY_COLORS: Record<string, string> = { D: '#2F6FED', R: '#E0463C', I: '#8A63D2' };

export function partyColor(party: string | null | undefined): string {
  return (party && PARTY_COLORS[party]) || colors.textMuted;
}

/** Official portrait (served by our API) with a party-colored ring; initials as fallback. */
export function MemberAvatar({
  name,
  party,
  photoUrl,
  size = 44,
}: {
  name: string;
  party?: string | null;
  photoUrl?: string | null;
  size?: number;
}) {
  const [failed, setFailed] = useState(false);
  const uri = apiAssetUrl(photoUrl);
  const ring = partyColor(party);
  const initials = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join('');
  return (
    <View
      style={[styles.ring, { width: size + 6, height: size + 6, borderRadius: (size + 6) / 2, borderColor: ring }]}
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
    >
      {uri && !failed ? (
        <Image
          source={{ uri }}
          style={{ width: size, height: size, borderRadius: size / 2 }}
          onError={() => setFailed(true)}
        />
      ) : (
        <View style={[styles.fallback, { width: size, height: size, borderRadius: size / 2, backgroundColor: ring + '22' }]}>
          <Text style={[styles.initials, { color: ring, fontSize: size * 0.36 }]}>{initials}</Text>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  ring: { borderWidth: 2, alignItems: 'center', justifyContent: 'center' },
  fallback: { alignItems: 'center', justifyContent: 'center' },
  initials: { fontWeight: '700' },
});
