import React, { useState } from 'react';
import { Image, StyleSheet, Text, View } from 'react-native';
import { Portfolio } from '@/models/Portfolio';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { formatPercent } from '@/helpers/formatters';
import { Badge } from '@/components/ui/Card';
import { PressableScale } from '@/components/ui/PressableScale';
import { MemberAvatar } from '@/components/congress/MemberAvatar';

interface PortfolioCardProps {
  portfolio: Portfolio;
  onPress?: () => void;
  isFollowing?: boolean;
}

/**
 * The portfolio's face: a member's portrait for politician trackers, the portfolio's
 * image when it has one, otherwise its initial on a soft tile.
 */
export function PortfolioAvatar({ portfolio, size = 44 }: { portfolio: Portfolio; size?: number }) {
  const [failed, setFailed] = useState(false);
  const t = portfolio.tracker;
  if (t && portfolio.source === 'congress') {
    return <MemberAvatar
        name={t.label ?? portfolio.name}
        party={t.party}
        photoUrl={t.photo_url}
        imageUrl={portfolio.icon_url}
        size={size - 6}
      />;
  }
  if (portfolio.icon_url && !failed) {
    return (
      <Image
        source={{ uri: portfolio.icon_url }}
        style={{ width: size, height: size, borderRadius: size / 2, backgroundColor: colors.surfaceRaised }}
        onError={() => setFailed(true)}
        accessibilityIgnoresInvertColors
      />
    );
  }
  const fund = portfolio.source === 'sec13f';
  return (
    <View
      style={[
        styles.fallback,
        { width: size, height: size, borderRadius: size / 2, backgroundColor: fund ? colors.tealSoft : colors.accentSoft },
      ]}
    >
      <Text style={[styles.letter, { fontSize: size * 0.4, color: fund ? colors.accentTeal : colors.accent }]}>
        {portfolio.name.charAt(0).toUpperCase()}
      </Text>
    </View>
  );
}

/** A compact, quiet card: face, name, one line of description, and the return. */
export function PortfolioCard({ portfolio, onPress, isFollowing = false }: PortfolioCardProps) {
  const returnPct = portfolio.total_return_pct ? parseFloat(portfolio.total_return_pct) : null;
  const positive = returnPct !== null && returnPct >= 0;
  const holdings = portfolio.holdings.length;

  return (
    <PressableScale
      style={styles.card}
      onPress={onPress}
      scaleTo={0.985}
      accessibilityRole="button"
      accessibilityLabel={`${portfolio.name}${isFollowing ? ', following' : ''}`}
    >
      <PortfolioAvatar portfolio={portfolio} size={46} />
      <View style={styles.content}>
        <View style={styles.nameRow}>
          <Text style={styles.name} numberOfLines={1}>
            {portfolio.name}
          </Text>
          {isFollowing && <Badge label="Following" tone="accent" />}
        </View>
        <Text style={styles.description} numberOfLines={1}>
          {portfolio.description || `${holdings} holding${holdings !== 1 ? 's' : ''}`}
        </Text>
      </View>
      {returnPct !== null && (
        <View style={styles.returnWrap}>
          <Text style={[styles.returnPct, { color: positive ? colors.success : colors.danger }]}>
            {formatPercent(returnPct)}
          </Text>
          <Text style={styles.returnCaption}>hypothetical</Text>
        </View>
      )}
    </PressableScale>
  );
}

const styles = StyleSheet.create({
  card: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    paddingVertical: spacing.md,
    paddingHorizontal: spacing.md,
    marginBottom: spacing.sm,
  },
  fallback: { alignItems: 'center', justifyContent: 'center' },
  letter: { fontWeight: '700' },
  content: { flex: 1, minWidth: 0 },
  nameRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  name: { ...typography.headline, color: colors.textPrimary, flexShrink: 1 },
  description: { ...typography.caption, color: colors.textMuted, marginTop: 3 },
  returnWrap: { alignItems: 'flex-end' },
  returnPct: { ...typography.callout, ...typography.number, fontWeight: '700' },
  returnCaption: { fontSize: 10, color: colors.textFaint, marginTop: 1 },
});
