import React, { useMemo, useState } from 'react';
import { FlatList, RefreshControl, ScrollView, StyleSheet, Text, View } from 'react-native';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useQuery } from '@tanstack/react-query';
import { fetchMarketplace, fetchMyPortfolios } from '@/services/portfolio';
import { Portfolio } from '@/models/Portfolio';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { Badge } from '@/components/ui/Card';
import { PressableScale } from '@/components/ui/PressableScale';
import { Reveal } from '@/components/ui/Reveal';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { EmptyState, SkeletonCard } from '@/components/ui/Skeleton';
import { MemberAvatar } from '@/components/congress/MemberAvatar';
import { PortfolioAvatar } from '@/components/portfolio/PortfolioCard';
import { formatQuarter, formatDate } from '@/helpers/formatters';
import { colors, layout, radius, spacing, typography } from '@/helpers/designTokens';
import { haptic } from '@/helpers/motion';

type Period = '1W' | '1M' | '3M' | '6M' | '1Y';
type SortOrder = 'desc' | 'asc';

const PERIOD_KEYS: Record<Period, keyof Portfolio> = {
  '1W': 'return_1w',
  '1M': 'return_1m',
  '3M': 'return_3m',
  '6M': 'return_6m',
  '1Y': 'return_1y',
};
const PERIODS: { value: Period; label: string }[] = (['1W', '1M', '3M', '6M', '1Y'] as Period[]).map((p) => ({
  value: p,
  label: p,
}));

function getReturnForPeriod(p: Portfolio, period: Period): number {
  const key = PERIOD_KEYS[period];
  const val = p[key] as string | null;
  return val !== null ? parseFloat(val) : NaN;
}

function formatReturn(val: number): { label: string; color: string } {
  if (isNaN(val)) return { label: '—', color: colors.textMuted };
  const sign = val >= 0 ? '+' : '';
  return { label: `${sign}${val.toFixed(2)}%`, color: val >= 0 ? colors.success : colors.danger };
}

const open = (id: number) => router.push(`/portfolio/${id}`);

function TrendingCard({ portfolio, period, rank }: { portfolio: Portfolio; period: Period; rank: number }) {
  const ret = formatReturn(getReturnForPeriod(portfolio, period));
  return (
    <PressableScale
      style={styles.tile}
      onPress={() => open(portfolio.id)}
      accessibilityRole="button"
      accessibilityLabel={`${portfolio.name}, ${period} return ${ret.label}`}
    >
      <View style={styles.tileTop}>
        <PortfolioAvatar portfolio={portfolio} size={40} />
        <Text style={styles.rank}>#{rank}</Text>
      </View>
      <Text style={styles.tileName} numberOfLines={2}>
        {portfolio.name}
      </Text>
      <Text style={[styles.tileReturn, { color: ret.color }]}>{ret.label}</Text>
      <Text style={styles.tileCaption}>{period} · hypothetical</Text>
    </PressableScale>
  );
}

const CHAMBER: Record<string, string> = { house: 'House', senate: 'Senate' };

function TrackerCard({ portfolio }: { portfolio: Portfolio }) {
  const t = portfolio.tracker;
  const meta =
    t?.kind === 'member'
      ? [t.party, t.chamber ? CHAMBER[t.chamber] : null, t.state].filter(Boolean).join(' · ')
      : t?.kind === 'fund'
        ? t.period
          ? `13F · ${formatQuarter(t.period)}`
          : '13F'
        : 'Group';
  return (
    <PressableScale
      style={[styles.tile, styles.trackerTile]}
      onPress={() => open(portfolio.id)}
      accessibilityRole="button"
      accessibilityLabel={`${portfolio.name}, ${meta}`}
    >
      {portfolio.source === 'congress' ? (
        <MemberAvatar
          name={t?.label ?? portfolio.name}
          party={t?.party}
          photoUrl={t?.photo_url}
          imageUrl={portfolio.icon_url}
          size={50}
        />
      ) : (
        <PortfolioAvatar portfolio={portfolio} size={56} />
      )}
      <Text style={[styles.tileName, styles.center]} numberOfLines={2}>
        {portfolio.name}
      </Text>
      <Text style={styles.meta} numberOfLines={1}>
        {meta}
      </Text>
      {t?.last_disclosed ? (
        <Text style={styles.filed} numberOfLines={1}>
          Filed {formatDate(t.last_disclosed)}
        </Text>
      ) : null}
    </PressableScale>
  );
}

function ExploreRow({ portfolio, period, following }: { portfolio: Portfolio; period: Period; following: boolean }) {
  const ret = formatReturn(getReturnForPeriod(portfolio, period));
  return (
    <PressableScale
      style={styles.row}
      scaleTo={0.985}
      onPress={() => open(portfolio.id)}
      accessibilityRole="button"
      accessibilityLabel={`${portfolio.name}, ${period} return ${ret.label}`}
    >
      <PortfolioAvatar portfolio={portfolio} size={42} />
      <View style={styles.rowText}>
        <Text style={styles.rowName} numberOfLines={1}>
          {portfolio.name}
        </Text>
        <Text style={styles.rowSub} numberOfLines={1}>
          {portfolio.source === 'congress' ? 'Politician' : portfolio.source === 'sec13f' ? 'Hedge fund' : 'Curated'}
          {` · ${portfolio.holdings.length} holding${portfolio.holdings.length !== 1 ? 's' : ''}`}
        </Text>
      </View>
      {following ? <Badge label="Following" tone="accent" /> : null}
      <Text style={[styles.rowReturn, { color: ret.color }]}>{ret.label}</Text>
    </PressableScale>
  );
}

/** A horizontal strip of tiles under a label, bleeding to the screen edges. */
function Strip({ label, note, children }: { label: string; note?: string; children: React.ReactNode }) {
  return (
    <View style={styles.strip}>
      <View style={styles.padded}>
        <SectionLabel>{label}</SectionLabel>
      </View>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.stripScroll}>
        {children}
      </ScrollView>
      {note ? <Text style={[styles.note, styles.padded]}>{note}</Text> : null}
    </View>
  );
}

export default function ExploreScreen() {
  const [period, setPeriod] = useState<Period>('1M');
  const [sortOrder, setSortOrder] = useState<SortOrder>('desc');

  const { data: myPortfolios = [] } = useQuery({
    queryKey: ['my-portfolios'],
    queryFn: fetchMyPortfolios,
  });

  const { data, isLoading, isRefetching, refetch } = useQuery({
    queryKey: ['marketplace-all'],
    queryFn: () => fetchMarketplace(1, 100),
  });

  const myPortfolioIds = new Set(myPortfolios.map((p) => p.id));
  const allPortfolios = data?.portfolios ?? [];

  const politicians = useMemo(
    () =>
      allPortfolios
        .filter((p) => p.source === 'congress')
        .sort((a, b) => (b.tracker?.last_disclosed ?? '').localeCompare(a.tracker?.last_disclosed ?? '')),
    [allPortfolios],
  );

  const funds = useMemo(
    () => allPortfolios.filter((p) => p.source === 'sec13f').sort((a, b) => a.name.localeCompare(b.name)),
    [allPortfolios],
  );

  const trending = useMemo(() => {
    return [...allPortfolios].sort((a, b) => (b.user_count ?? 0) - (a.user_count ?? 0)).slice(0, 5);
  }, [allPortfolios]);

  const sorted = useMemo(() => {
    return [...allPortfolios].sort((a, b) => {
      const av = getReturnForPeriod(a, period);
      const bv = getReturnForPeriod(b, period);
      const aNum = isNaN(av) ? -Infinity : av;
      const bNum = isNaN(bv) ? -Infinity : bv;
      return sortOrder === 'desc' ? bNum - aNum : aNum - bNum;
    });
  }, [allPortfolios, period, sortOrder]);

  const header = (
    <View>
      <Reveal offset={8} style={[styles.padded, styles.titleWrap]}>
        <Text style={styles.title} accessibilityRole="header">
          Explore
        </Text>
        <Text style={styles.subtitle}>Portfolios you can follow. You approve every trade.</Text>
      </Reveal>

      {isLoading ? (
        <View style={styles.padded}>
          {[0, 1, 2, 3].map((i) => (
            <SkeletonCard key={i} />
          ))}
        </View>
      ) : (
        <>
          {trending.length > 0 && (
            <Reveal delay={60}>
              <Strip label="Most followed">
                {trending.map((p, i) => (
                  <TrendingCard key={p.id} portfolio={p} period={period} rank={i + 1} />
                ))}
              </Strip>
            </Reveal>
          )}

          {/* Politicians: trackers built from STOCK Act disclosures */}
          {politicians.length > 0 && (
            <Reveal delay={120}>
              <Strip label="Politicians" note="Built from public disclosures, which can lag trades by up to 45 days.">
                {politicians.map((p) => (
                  <TrackerCard key={p.id} portfolio={p} />
                ))}
              </Strip>
            </Reveal>
          )}

          {/* Hedge funds: trackers built from quarterly SEC 13F filings */}
          {funds.length > 0 && (
            <Reveal delay={180}>
              <Strip
                label="Hedge funds"
                note="From quarterly 13F filings, published up to 45 days after each quarter ends."
              >
                {funds.map((p) => (
                  <TrackerCard key={p.id} portfolio={p} />
                ))}
              </Strip>
            </Reveal>
          )}

          {allPortfolios.length > 0 && (
            <Reveal delay={220} style={styles.padded}>
              <SectionLabel
                right={
                  <PressableScale
                    style={styles.sortBtn}
                    onPress={() => {
                      haptic.select();
                      setSortOrder((o) => (o === 'desc' ? 'asc' : 'desc'));
                    }}
                    accessibilityRole="button"
                    accessibilityLabel={sortOrder === 'desc' ? 'Sorted by highest return' : 'Sorted by lowest return'}
                  >
                    <Ionicons name={sortOrder === 'desc' ? 'arrow-down' : 'arrow-up'} size={13} color={colors.textSecondary} />
                    <Text style={styles.sortText}>{sortOrder === 'desc' ? 'Highest' : 'Lowest'}</Text>
                  </PressableScale>
                }
              >
                All portfolios
              </SectionLabel>
              <SegmentedControl options={PERIODS} value={period} onChange={setPeriod} />
              <Text style={[styles.note, { marginBottom: spacing.md }]}>
                Returns are hypothetical, simulated from public filings or each portfolio's recorded holdings. Past
                performance does not guarantee future results.
              </Text>
            </Reveal>
          )}
        </>
      )}
    </View>
  );

  return (
    <Screen tab scroll={false} contentStyle={styles.screen}>
      <FlatList
        data={isLoading ? [] : sorted}
        keyExtractor={(p) => String(p.id)}
        refreshControl={
          <RefreshControl refreshing={isRefetching} onRefresh={() => refetch()} tintColor={colors.textMuted} />
        }
        ListHeaderComponent={header}
        renderItem={({ item, index }: { item: Portfolio; index: number }) => (
          <Reveal delay={260 + index * 50} style={styles.padded}>
            <ExploreRow portfolio={item} period={period} following={myPortfolioIds.has(item.id)} />
          </Reveal>
        )}
        ListEmptyComponent={
          !isLoading ? (
            <EmptyState
              icon="compass-outline"
              title="Nothing to explore yet"
              message="New portfolios will show up here as soon as they're published."
            />
          ) : null
        }
        contentContainerStyle={{ paddingBottom: layout.tabBarClearance }}
        showsVerticalScrollIndicator={false}
      />
    </Screen>
  );
}

const TILE = 140;

const styles = StyleSheet.create({
  screen: { paddingHorizontal: 0, paddingTop: 0 },
  padded: { paddingHorizontal: layout.screenPadding },
  titleWrap: { marginTop: spacing.md, marginBottom: spacing.sm },
  title: { ...typography.title, color: colors.textPrimary },
  subtitle: { ...typography.callout, color: colors.textMuted, marginTop: spacing.xs },

  strip: { marginBottom: spacing.xs },
  stripScroll: { gap: spacing.sm + 2, paddingHorizontal: layout.screenPadding },
  note: { ...typography.caption, color: colors.textFaint, fontSize: 11, lineHeight: 16, marginTop: spacing.sm },

  tile: {
    width: TILE,
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    gap: 6,
  },
  trackerTile: { alignItems: 'center' },
  tileTop: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 4 },
  rank: { ...typography.caption, ...typography.number, color: colors.textFaint, fontWeight: '700' },
  tileName: { ...typography.caption, fontWeight: '600', color: colors.textPrimary, lineHeight: 18, minHeight: 36 },
  center: { textAlign: 'center' },
  tileReturn: { fontSize: 18, fontWeight: '700', letterSpacing: -0.3, ...typography.number },
  tileCaption: { fontSize: 10, color: colors.textFaint },
  meta: { ...typography.caption, color: colors.textMuted, fontSize: 12 },
  filed: { fontSize: 11, color: colors.textFaint },

  sortBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    backgroundColor: colors.surfaceRaised,
    borderRadius: radius.pill,
    paddingVertical: 5,
    paddingHorizontal: 10,
  },
  sortText: { ...typography.caption, color: colors.textSecondary, fontWeight: '600', fontSize: 12 },

  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 4,
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    paddingVertical: spacing.sm + 6,
    paddingHorizontal: spacing.md,
    marginBottom: spacing.sm,
  },
  rowText: { flex: 1, minWidth: 0 },
  rowName: { ...typography.body, fontWeight: '600', color: colors.textPrimary },
  rowSub: { ...typography.caption, color: colors.textMuted, marginTop: 2, fontSize: 12 },
  rowReturn: { ...typography.callout, ...typography.number, fontWeight: '700', minWidth: 64, textAlign: 'right' },
});
