import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Animated, LayoutChangeEvent, StyleSheet, Text, View } from 'react-native';
import Svg, { Line, Path } from 'react-native-svg';
import { PortfolioPerformance } from '@/models/Performance';
import { colors, radius, shadow, spacing, typography } from '@/helpers/designTokens';
import { formatDate } from '@/helpers/formatters';

const HEIGHT = 140;
const PAD_Y = 8;

function pct(value: string | number | null): string {
  if (value == null) return '—';
  const n = Number(value);
  return `${n >= 0 ? '+' : ''}${n.toFixed(1)}%`;
}

function toPath(points: (number | null)[], width: number, min: number, max: number): string {
  const span = max - min || 1;
  const step = points.length > 1 ? width / (points.length - 1) : 0;
  let d = '';
  points.forEach((v, i) => {
    if (v == null) return;
    const x = i * step;
    const y = PAD_Y + (1 - (v - min) / span) * (HEIGHT - PAD_Y * 2);
    d += `${d ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`;
  });
  return d;
}

/** $100 followed vs $100 in SPY over the same days. Hypothetical, and labelled so. */
export function PerformanceChart({ performance }: { performance: PortfolioPerformance }) {
  const [width, setWidth] = useState(0);
  const fade = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    Animated.timing(fade, { toValue: 1, duration: 450, useNativeDriver: true }).start();
  }, [fade]);

  const { mine, bench, min, max } = useMemo(() => {
    const m = performance.series.map((p) => p.value);
    const b = performance.series.map((p) => p.benchmark);
    const all = [...m, ...b.filter((v): v is number => v != null)];
    return { mine: m, bench: b, min: Math.min(...all), max: Math.max(...all) };
  }, [performance.series]);

  const ret = Number(performance.return_pct);
  const lineColor = ret >= 0 ? colors.success : colors.danger;
  const baseline = PAD_Y + (1 - (100 - min) / (max - min || 1)) * (HEIGHT - PAD_Y * 2);
  const since = performance.full_period ? 'Past year' : `Since ${formatDate(performance.start)}`;

  return (
    <View style={styles.card} accessibilityLabel={`Hypothetical return ${pct(ret)}, ${performance.benchmark} ${pct(performance.benchmark_pct)}, ${since}`}>
      <View style={styles.headRow}>
        <View>
          <Text style={styles.caption}>{since} · hypothetical</Text>
          <Text style={[styles.big, { color: lineColor }]}>{performance.reliable ? pct(ret) : '—'}</Text>
        </View>
        <View style={{ alignItems: 'flex-end' }}>
          <Text style={styles.caption}>{performance.benchmark}</Text>
          <Text style={styles.bench}>{pct(performance.benchmark_pct)}</Text>
        </View>
      </View>

      <Animated.View style={{ opacity: fade }} onLayout={(e: LayoutChangeEvent) => setWidth(e.nativeEvent.layout.width)}>
        {width > 0 && (
          <Svg width={width} height={HEIGHT}>
            {min <= 100 && max >= 100 ? (
              <Line x1={0} x2={width} y1={baseline} y2={baseline} stroke={colors.border} strokeWidth={1} strokeDasharray="3 4" />
            ) : null}
            <Path d={toPath(bench, width, min, max)} stroke={colors.textMuted} strokeWidth={1.5} fill="none" strokeDasharray="5 4" />
            <Path d={toPath(mine, width, min, max)} stroke={lineColor} strokeWidth={2.5} fill="none" strokeLinejoin="round" />
          </Svg>
        )}
      </Animated.View>

      <View style={styles.legend}>
        <View style={[styles.swatch, { backgroundColor: lineColor }]} />
        <Text style={styles.legendText}>This portfolio</Text>
        <View style={[styles.swatch, styles.swatchDashed]} />
        <Text style={styles.legendText}>{performance.benchmark} (S&P 500)</Text>
      </View>

      {!performance.reliable ? (
        <Text style={styles.warn}>
          Only {Math.round(Number(performance.coverage) * 100)}% of this portfolio could be priced, so the figure isn't
          shown.
        </Text>
      ) : null}
      <Text style={styles.fine}>{performance.label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: colors.card,
    borderRadius: radius.md,
    padding: spacing.md,
    marginBottom: spacing.md,
    ...shadow.card,
  },
  headRow: { flexDirection: 'row', justifyContent: 'space-between', marginBottom: spacing.sm },
  caption: { ...typography.caption, color: colors.textMuted, fontSize: 12 },
  big: { fontSize: 26, fontWeight: '700', marginTop: 2 },
  bench: { ...typography.headline, color: colors.textMuted, marginTop: 2 },
  legend: { flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: spacing.sm },
  swatch: { width: 14, height: 3, borderRadius: 2 },
  swatchDashed: { backgroundColor: colors.textMuted, marginLeft: spacing.sm },
  legendText: { ...typography.caption, color: colors.textMuted, fontSize: 12 },
  warn: { ...typography.caption, color: colors.warning, marginTop: spacing.sm },
  fine: { ...typography.caption, color: colors.textMuted, fontSize: 11, lineHeight: 16, marginTop: spacing.sm },
});
