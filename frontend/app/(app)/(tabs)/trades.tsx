import React, { useCallback, useMemo, useRef, useState } from "react";
import {
  ActivityIndicator,
  FlatList,
  NativeScrollEvent,
  NativeSyntheticEvent,
  Platform,
  RefreshControl,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { router } from "expo-router";
import { Ionicons } from "@expo/vector-icons";
import { useInfiniteQuery } from "@tanstack/react-query";
import { fetchTradeHistory } from "@/services/trade";
import { Trade } from "@/models/Trade";
import { Screen } from "@/components/ui/Screen";
import { SkeletonCard, EmptyState } from "@/components/ui/Skeleton";
import { PrimaryButton } from "@/components/ui/PrimaryButton";
import { PressableScale } from "@/components/ui/PressableScale";
import { FilterChips } from "@/components/admin/AdminKit";
import { TickerLogo } from "@/components/ui/TickerLogo";
import {
  colors,
  layout,
  radius,
  shadow,
  spacing,
  typography,
} from "@/helpers/designTokens";
import { haptic } from "@/helpers/motion";
import { formatCurrency } from "@/helpers/formatters";

/** Trades fetched per "Load more". */
const PAGE_SIZE = 150;

// Every list item has a fixed height, so the list can work out where any item sits without
// rendering it (getItemLayout). Only the items near the screen exist at any time (about
// 40–50 however many are loaded); the rest are empty space of the right height.
const HEADER_H = 60;
const ROW_H = 68;
const SHOW_TOP_AFTER = 1400;

type Filter = "all" | "buy" | "sell" | "failed";

const FILTERS: { value: Filter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "buy", label: "Buys" },
  { value: "sell", label: "Sells" },
  { value: "failed", label: "Failed" },
];

const EMPTY: Record<Filter, { title: string; message: string }> = {
  all: {
    title: "No trades yet",
    message: "Orders show up here once you approve them in a review.",
  },
  buy: {
    title: "No buys yet",
    message: "Buys show up here once you approve them in a review.",
  },
  sell: {
    title: "No sells yet",
    message:
      "Sells show up here when a rebalance trims a position or you sell a portfolio.",
  },
  failed: {
    title: "Nothing failed",
    message: "Every order you approved went through to your brokerage.",
  },
};

/** Status from the server → a short label and colour. Unknown statuses show as-is. */
function statusLook(status: string): { label: string; tone: string } {
  switch (status) {
    case "filled":
      return { label: "Filled", tone: colors.success };
    case "failed":
      return { label: "Failed", tone: colors.danger };
    case "cancelled":
      return { label: "Cancelled", tone: colors.textMuted };
    case "submitting":
    case "submitted":
    case "pending":
      return { label: "Pending", tone: colors.warning };
    default:
      return {
        label: status.charAt(0).toUpperCase() + status.slice(1),
        tone: colors.textMuted,
      };
  }
}

function dayKey(d: Date): string {
  return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
}

function dayLabel(d: Date): string {
  const today = new Date();
  const yesterday = new Date();
  yesterday.setDate(today.getDate() - 1);
  if (dayKey(d) === dayKey(today)) return "Today";
  if (dayKey(d) === dayKey(yesterday)) return "Yesterday";
  return d.toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    ...(d.getFullYear() !== today.getFullYear() ? { year: "numeric" } : {}),
  });
}

function formatQty(q: string): string {
  const n = parseFloat(q);
  if (isNaN(n)) return q;
  return n.toLocaleString("en-US", { maximumFractionDigits: 6 });
}

function plural(n: number, one: string, many = `${one}s`): string {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}

// ── List items ──────────────────────────────────────────────────────────────

interface DaySummary {
  key: string;
  label: string;
  count: number;
  buys: number;
  sells: number;
  failed: number;
  total: number;
}

type Item =
  | { type: "header"; key: string; day: DaySummary; collapsed: boolean }
  | { type: "trade"; key: string; trade: Trade; first: boolean; last: boolean };

const DayHeader = React.memo(function DayHeader({
  day,
  collapsed,
  onToggle,
}: {
  day: DaySummary;
  collapsed: boolean;
  onToggle: (key: string) => void;
}) {
  const parts = [plural(day.count, "order")];
  if (day.total > 0) parts.push(formatCurrency(day.total));
  return (
    <PressableScale
      onPress={() => onToggle(day.key)}
      style={styles.header}
      accessibilityRole="button"
      accessibilityState={{ expanded: !collapsed }}
      accessibilityLabel={`${day.label}, ${parts.join(", ")}${day.failed ? `, ${day.failed} failed` : ""}. ${
        collapsed ? "Show" : "Hide"
      } orders`}
    >
      <View style={[styles.chevron, collapsed && styles.chevronCollapsed]}>
        <Ionicons name="chevron-down" size={14} color={colors.textSecondary} />
      </View>
      <Text style={styles.headerLabel} numberOfLines={1}>
        {day.label}
      </Text>
      {day.failed > 0 && (
        <View style={styles.failedPill}>
          <Text style={styles.failedPillText}>{day.failed} failed</Text>
        </View>
      )}
      <View style={styles.flex} />
      <Text style={[styles.headerMeta, typography.number]} numberOfLines={1}>
        {parts.join(" · ")}
      </Text>
    </PressableScale>
  );
});

const TradeRow = React.memo(function TradeRow({
  trade,
  first,
  last,
}: {
  trade: Trade;
  first: boolean;
  last: boolean;
}) {
  const isBuy = trade.action === "buy";
  const status = statusLook(trade.status);
  const time = new Date(trade.created_at).toLocaleTimeString("en-US", {
    hour: "numeric",
    minute: "2-digit",
  });
  const qty = parseFloat(trade.quantity);
  const price = trade.price ? parseFloat(trade.price) : null;
  const amount = price !== null && !isNaN(qty) ? qty * price : null;
  const detail =
    price !== null
      ? `${formatQty(trade.quantity)} @ ${formatCurrency(price)}`
      : `${formatQty(trade.quantity)} ${qty === 1 ? "share" : "shares"}`;
  return (
    <View
      style={[styles.row, first && styles.rowFirst, last && styles.rowLast]}
      accessible
      accessibilityLabel={`${isBuy ? "Bought" : "Sold"} ${trade.ticker}, ${detail}${
        amount !== null ? `, ${formatCurrency(amount)}` : ""
      }, ${status.label}, ${time}`}
    >
      <TickerLogo symbol={trade.ticker} size={38} />
      <View style={styles.flex}>
        <View style={styles.tickerLine}>
          <Text style={styles.ticker} numberOfLines={1}>
            {trade.ticker}
          </Text>
          <Text
            style={[
              styles.side,
              { color: isBuy ? colors.success : colors.danger },
            ]}
          >
            {isBuy ? "Buy" : "Sell"}
          </Text>
        </View>
        <Text style={[styles.detail, typography.number]} numberOfLines={1}>
          {detail} · {time}
        </Text>
      </View>
      <View style={styles.right}>
        <Text style={[styles.amount, typography.number]} numberOfLines={1}>
          {amount !== null
            ? `${isBuy ? "" : "+"}${formatCurrency(amount)}`
            : "—"}
        </Text>
        <View style={styles.statusLine}>
          <View style={[styles.statusDot, { backgroundColor: status.tone }]} />
          <Text style={[styles.statusText, { color: status.tone }]}>
            {status.label}
          </Text>
        </View>
      </View>
      {!last && <View style={styles.separator} />}
    </View>
  );
});

// ── Screen ──────────────────────────────────────────────────────────────────

export default function TradesScreen() {
  const [filter, setFilter] = useState<Filter>("all");
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());
  const [refreshing, setRefreshing] = useState(false);
  const [showTop, setShowTop] = useState(false);
  const listRef = useRef<FlatList<Item>>(null);

  const query = {
    action: filter === "buy" || filter === "sell" ? filter : undefined,
    status: filter === "failed" ? "failed" : undefined,
  } as const;

  const {
    data,
    fetchNextPage,
    hasNextPage,
    isFetchingNextPage,
    isLoading,
    isError,
    refetch,
  } = useInfiniteQuery({
    queryKey: ["trade-history", filter],
    queryFn: ({ pageParam = 1 }) =>
      fetchTradeHistory(pageParam as number, PAGE_SIZE, query),
    initialPageParam: 1,
    getNextPageParam: (last, all) => {
      const loaded = all.reduce((n, p) => n + p.trades.length, 0);
      return last.trades.length > 0 && loaded < last.total
        ? all.length + 1
        : undefined;
    },
  });

  const total = data?.pages[data.pages.length - 1]?.total ?? 0;

  // Newest first, as the server sends them; one group per calendar day, then flattened into
  // fixed-height items (a header per day, then its trades unless the day is collapsed).
  const { days, items, offsets, loaded } = useMemo(() => {
    const trades = data?.pages.flatMap((p) => p.trades) ?? [];
    const groups: { day: DaySummary; trades: Trade[] }[] = [];
    for (const t of trades) {
      const d = new Date(t.created_at);
      const key = dayKey(d);
      let g = groups[groups.length - 1];
      if (!g || g.day.key !== key) {
        g = {
          day: {
            key,
            label: dayLabel(d),
            count: 0,
            buys: 0,
            sells: 0,
            failed: 0,
            total: 0,
          },
          trades: [],
        };
        groups.push(g);
      }
      g.trades.push(t);
      g.day.count += 1;
      if (t.action === "buy") g.day.buys += 1;
      else g.day.sells += 1;
      if (t.status === "failed") g.day.failed += 1;
      if (t.price && t.status !== "failed" && t.status !== "cancelled") {
        g.day.total += parseFloat(t.quantity) * parseFloat(t.price) || 0;
      }
    }
    const out: Item[] = [];
    const at: number[] = [];
    let y = 0;
    for (const g of groups) {
      const isCollapsed = collapsed.has(g.day.key);
      out.push({
        type: "header",
        key: `h-${g.day.key}`,
        day: g.day,
        collapsed: isCollapsed,
      });
      at.push(y);
      y += HEADER_H;
      if (isCollapsed) continue;
      g.trades.forEach((t, i) => {
        out.push({
          type: "trade",
          key: `t-${t.id}`,
          trade: t,
          first: i === 0,
          last: i === g.trades.length - 1,
        });
        at.push(y);
        y += ROW_H;
      });
    }
    return {
      days: groups.map((g) => g.day.key),
      items: out,
      offsets: at,
      loaded: trades.length,
    };
  }, [data, collapsed]);

  const getItemLayout = useCallback(
    (_: ArrayLike<Item> | null | undefined, index: number) => ({
      length: items[index]?.type === "header" ? HEADER_H : ROW_H,
      offset: offsets[index] ?? 0,
      index,
    }),
    [items, offsets],
  );

  const toggleDay = useCallback((key: string) => {
    haptic.select();
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }, []);

  const allCollapsed = days.length > 0 && days.every((k) => collapsed.has(k));
  function toggleAll() {
    haptic.select();
    setCollapsed(allCollapsed ? new Set() : new Set(days));
  }

  const renderItem = useCallback(
    ({ item }: { item: Item }) =>
      item.type === "header" ? (
        <DayHeader
          day={item.day}
          collapsed={item.collapsed}
          onToggle={toggleDay}
        />
      ) : (
        <TradeRow trade={item.trade} first={item.first} last={item.last} />
      ),
    [toggleDay],
  );

  function onScroll(e: NativeSyntheticEvent<NativeScrollEvent>) {
    const far = e.nativeEvent.contentOffset.y > SHOW_TOP_AFTER;
    if (far !== showTop) setShowTop(far);
  }

  async function onRefresh() {
    setRefreshing(true);
    try {
      await refetch();
    } finally {
      setRefreshing(false);
    }
  }

  const footer =
    loaded === 0 ? null : (
      <View style={styles.footer}>
        <Text style={[styles.footerText, typography.number]}>
          {hasNextPage
            ? `Showing ${loaded.toLocaleString("en-US")} of ${plural(total, "order")}`
            : `All ${plural(loaded, "order")} shown`}
        </Text>
        {hasNextPage && (
          <PrimaryButton
            title={`Load ${Math.min(PAGE_SIZE, total - loaded).toLocaleString("en-US")} more`}
            variant="secondary"
            onPress={() => fetchNextPage()}
            loading={isFetchingNextPage}
            disabled={isFetchingNextPage}
            style={styles.loadMore}
          />
        )}
      </View>
    );

  return (
    <Screen
      tab
      scroll={false}
      title="Activity"
      subtitle="Every order placed for you, newest first."
    >
      <View style={styles.toolbar}>
        <View style={styles.flex}>
          <FilterChips
            options={FILTERS}
            value={filter}
            onChange={setFilter}
            label="Show"
          />
        </View>
        {days.length > 1 && (
          <PressableScale
            onPress={toggleAll}
            hitSlop={8}
            style={styles.toggleAll}
            accessibilityRole="button"
            accessibilityLabel={
              allCollapsed ? "Expand all days" : "Collapse all days"
            }
          >
            <Ionicons
              name={allCollapsed ? "chevron-expand" : "chevron-collapse"}
              size={18}
              color={colors.textSecondary}
            />
          </PressableScale>
        )}
      </View>

      <FlatList
        ref={listRef}
        data={isLoading ? [] : items}
        keyExtractor={(item) => item.key}
        renderItem={renderItem}
        getItemLayout={getItemLayout}
        // Windowing: render about a screen's worth at first, then keep roughly one screen
        // above and below the visible part; everything else is unmounted.
        initialNumToRender={16}
        maxToRenderPerBatch={16}
        updateCellsBatchingPeriod={40}
        windowSize={3}
        removeClippedSubviews={Platform.OS !== "web"}
        style={styles.list}
        contentContainerStyle={styles.listContent}
        showsVerticalScrollIndicator
        onScroll={onScroll}
        scrollEventThrottle={64}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={onRefresh}
            tintColor={colors.textMuted}
          />
        }
        ListEmptyComponent={
          isLoading ? (
            <View style={{ marginTop: spacing.sm }}>
              <SkeletonCard />
              <SkeletonCard />
              <SkeletonCard />
            </View>
          ) : isError ? (
            <EmptyState
              icon="cloud-offline-outline"
              title="Couldn't load your activity"
              message="Check your connection and try again."
              action={
                <PrimaryButton
                  title="Try again"
                  variant="secondary"
                  onPress={() => refetch()}
                />
              }
            />
          ) : (
            <EmptyState
              icon="pulse-outline"
              title={EMPTY[filter].title}
              message={EMPTY[filter].message}
              action={
                filter === "all" ? (
                  <PrimaryButton
                    title="Explore portfolios"
                    variant="secondary"
                    onPress={() => router.push("/(app)/(tabs)/marketplace")}
                  />
                ) : undefined
              }
            />
          )
        }
        ListFooterComponent={footer}
      />

      {showTop && (
        <View pointerEvents="box-none" style={styles.topWrap}>
          <PressableScale
            onPress={() => {
              haptic.tap();
              listRef.current?.scrollToOffset({ offset: 0, animated: true });
            }}
            style={styles.topButton}
            accessibilityRole="button"
            accessibilityLabel="Back to top"
          >
            <Ionicons name="arrow-up" size={15} color={colors.textPrimary} />
            <Text style={styles.topText}>Top</Text>
          </PressableScale>
        </View>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  toolbar: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    marginBottom: spacing.xs,
  },
  toggleAll: {
    width: 40,
    height: 40,
    borderRadius: 20,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
  },
  // Screen pads the sides; the list fills the rest and scrolls under the tab bar.
  list: { flex: 1, marginHorizontal: -layout.screenPadding },
  // Extra room at the end so the Top pill never covers Load more.
  listContent: {
    paddingHorizontal: layout.screenPadding,
    paddingBottom: layout.tabBarClearance + 52,
  },

  header: {
    height: HEADER_H,
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    paddingTop: spacing.md,
    paddingLeft: 2,
    paddingRight: spacing.xs,
  },
  chevron: {
    width: 22,
    height: 22,
    borderRadius: 11,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.surfaceRaised,
  },
  chevronCollapsed: { transform: [{ rotate: "-90deg" }] },
  headerLabel: {
    ...typography.headline,
    color: colors.textPrimary,
    flexShrink: 1,
  },
  headerMeta: { ...typography.caption, color: colors.textMuted, flexShrink: 0 },
  failedPill: {
    backgroundColor: colors.dangerSoft,
    borderRadius: radius.pill,
    paddingHorizontal: 8,
    paddingVertical: 2,
  },
  failedPillText: {
    ...typography.caption,
    fontSize: 11,
    fontWeight: "700",
    color: colors.danger,
  },

  row: {
    height: ROW_H,
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm + 4,
    paddingHorizontal: spacing.md,
    backgroundColor: colors.surface,
    borderLeftWidth: 1,
    borderRightWidth: 1,
    borderColor: colors.border,
  },
  rowFirst: {
    borderTopWidth: 1,
    borderTopLeftRadius: radius.lg,
    borderTopRightRadius: radius.lg,
  },
  rowLast: {
    borderBottomWidth: 1,
    borderBottomLeftRadius: radius.lg,
    borderBottomRightRadius: radius.lg,
  },
  separator: {
    position: "absolute",
    left: spacing.md + 38 + spacing.sm + 4,
    right: 0,
    bottom: 0,
    height: StyleSheet.hairlineWidth,
    backgroundColor: colors.borderStrong,
  },
  tickerLine: { flexDirection: "row", alignItems: "baseline", gap: spacing.sm },
  ticker: {
    ...typography.callout,
    fontWeight: "700",
    color: colors.textPrimary,
    flexShrink: 1,
  },
  side: { ...typography.caption, fontWeight: "600" },
  detail: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  right: { alignItems: "flex-end", gap: 3, maxWidth: "40%" },
  amount: {
    ...typography.callout,
    fontWeight: "600",
    color: colors.textPrimary,
  },
  statusLine: { flexDirection: "row", alignItems: "center", gap: 5 },
  statusDot: { width: 6, height: 6, borderRadius: 3 },
  statusText: { ...typography.caption, fontWeight: "600" },

  footer: { alignItems: "center", gap: spacing.sm, paddingTop: spacing.lg },
  footerText: { ...typography.caption, color: colors.textMuted },
  loadMore: { alignSelf: "stretch" },
  // PressableScale styles its inner view, so the positioning lives on this wrapper.
  topWrap: {
    position: "absolute",
    left: 0,
    right: 0,
    bottom: layout.tabBarClearance - spacing.xs,
    alignItems: "center",
  },
  topButton: {
    height: 36,
    paddingHorizontal: spacing.md,
    borderRadius: 18,
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    backgroundColor: colors.surfaceRaised,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    ...shadow.card,
  },
  topText: {
    ...typography.caption,
    fontWeight: "700",
    color: colors.textPrimary,
  },
});
