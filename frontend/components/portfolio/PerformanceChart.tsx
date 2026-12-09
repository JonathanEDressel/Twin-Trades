import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Animated, LayoutChangeEvent, StyleSheet, Text, View } from 'react-native';
import Svg, { Defs, Line, LinearGradient, Path, Stop } from 'react-native-svg';
import { AnimatedPath } from '@/components/ui/AnimatedPath';
import { PortfolioPerformance } from '@/models/Performance';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { easing, prefersReducedMotion } from '@/helpers/motion';
import { formatDate } from '@/helpers/formatters';

const HEIGHT = 150;
const PAD_Y = 10;


function pct(value: string | number | null): string {
  if (value == null) return '—';
  const n = Number(value);
  return `${n >= 0 ? '+' : ''}${n.toFixed(1)}%`;
}

type Built = { d: string; length: number; first: number | null; last: number | null };

function toPath(points: (number | null)[], width: number, min: number, max: number): Built {
  const span = max - min || 1;
  const step = points.length > 1 ? width / (points.length - 1) : 0;
  let d = '';
  let length = 0;
  let prev: [number, number] | null = null;
  let first: number | null = null;
  let last: number | null = null;
  points.forEach((v, i) => {
    if (v == null) return;
    const x = i * step;
    const y = PAD_Y + (1 - (v - min) / span) * (HEIGHT - PAD_Y * 2);
    d += `${d ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`;
    if (prev) length += Math.hypot(x - prev[0], y - prev[1]);
    else first = x;
    prev = [x, y];
    last = x;
  });
  return { d, length: Math.ceil(length) + 2, first, last };
}

/** $100 followed vs $100 in SPY over the same days. Hypothetical, and labelled so. */
export function PerformanceChart({ performance }: { performance: PortfolioPerformance }) {
  const [width, setWidth] = useState(0);
  const draw = useRef(new Animated.Value(prefersReducedMotion() ? 1 : 0)).current;

  const { mine, bench, min, max } = useMemo(() => {
    const m = performance.series.map((p) => p.value);
    const b = performance.series.map((p) => p.benchmark);
    const all = [...m, ...b.filter((v): v is number => v != null)];
    return { mine: m, bench: b, min: Math.min(...all), max: Math.max(...all) };
  }, [performance.series]);

  const lines = useMemo(() => {
    if (width === 0) return null;
    return { mine: toPath(mine, width, min, max), bench: toPath(bench, width, min, max) };
  }, [mine, bench, min, max, width]);

  // Draw the lines in once the chart knows its width.
  useEffect(() => {
    if (!lines || prefersReducedMotion()) return;
    draw.setValue(0);
    const anim = Animated.timing(draw, { toValue: 1, duration: 1100, easing: easing.out, useNativeDriver: false });
    anim.start();
    return () => anim.stop();
  }, [lines]);

  const ret = Number(performance.return_pct);
  const resultColor = ret >= 0 ? colors.success : colors.danger;
  const baseline = PAD_Y + (1 - (100 - min) / (max - min || 1)) * (HEIGHT - PAD_Y * 2);
  const since = performance.full_period ? 'Past year' : `Since ${formatDate(performance.start)}`;

  const area =
    lines && lines.mine.first != null && lines.mine.last != null
      ? `${lines.mine.d}L${lines.mine.last.toFixed(1)},${HEIGHT}L${lines.mine.first.toFixed(1)},${HEIGHT}Z`
      : '';

  return (
    <View
      style={styles.card}
      accessibilityLabel={`Hypothetical return ${performance.reliable ? pct(ret) : 'not shown'}, ${performance.benchmark} ${pct(performance.benchmark_pct)}, ${since}`}
    >
      <View style={styles.headRow}>
        <View>
          <Text style={styles.caption}>{since} · hypothetical</Text>
          <Text style={[styles.big, { color: performance.reliable ? resultColor : colors.textMuted }]}>
            {performance.reliable ? pct(ret) : '—'}
          </Text>
        </View>
        <View style={{ alignItems: 'flex-end' }}>
          <Text style={styles.caption}>{performance.benchmark}</Text>
          <Text style={styles.bench}>{pct(performance.benchmark_pct)}</Text>
        </View>
      </View>

      <View onLayout={(e: LayoutChangeEvent) => setWidth(e.nativeEvent.layout.width)} style={{ height: HEIGHT }}>
        {lines && (
          <Svg width={width} height={HEIGHT}>
            <Defs>
              <LinearGradient id="perfFill" x1="0" y1="0" x2="0" y2="1">
                <Stop offset="0" stopColor={colors.accentTeal} stopOpacity="0.22" />
                <Stop offset="1" stopColor={colors.accentTeal} stopOpacity="0" />
              </LinearGradient>
            </Defs>
            {min <= 100 && max >= 100 ? (
              <Line x1={0} x2={width} y1={baseline} y2={baseline} stroke={colors.borderStrong} strokeWidth={1} strokeDasharray="2 5" />
            ) : null}
            {area ? <AnimatedPath d={area} fill="url(#perfFill)" opacity={draw} /> : null}
            <AnimatedPath
              d={lines.bench.d}
              stroke={colors.textMuted}
              strokeWidth={1.5}
              fill="none"
              strokeDasharray="5 5"
              opacity={draw.interpolate({ inputRange: [0, 0.4, 1], outputRange: [0, 0.6, 0.9] })}
            />
            <AnimatedPath
              d={lines.mine.d}
              stroke={colors.accentTeal}
              strokeWidth={2.5}
              fill="none"
              strokeLinejoin="round"
              strokeLinecap="round"
              strokeDasharray={`${lines.mine.length}`}
              strokeDashoffset={draw.interpolate({ inputRange: [0, 1], outputRange: [lines.mine.length, 0] })}
            />
          </Svg>
        )}
      </View>

      <View style={styles.legend}>
        <View style={[styles.swatch, { backgroundColor: colors.accentTeal }]} />
        <Text style={styles.legendText}>This portfolio</Text>
        <View style={styles.dashed}>
          <View style={styles.dash} />
          <View style={styles.dash} />
        </View>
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
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md + 4,
    marginBottom: spacing.md,
  },
  headRow: { flexDirection: 'row', justifyContent: 'space-between', marginBottom: spacing.md },
  caption: { ...typography.caption, color: colors.textMuted, fontSize: 12 },
  big: { fontSize: 28, fontWeight: '700', letterSpacing: -0.5, marginTop: 2, ...typography.number },
  bench: { ...typography.headline, ...typography.number, color: colors.textSecondary, marginTop: 4 },
  legend: { flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: spacing.md },
  swatch: { width: 14, height: 3, borderRadius: 2 },
  dashed: { flexDirection: 'row', gap: 2, marginLeft: spacing.sm },
  dash: { width: 6, height: 2, borderRadius: 1, backgroundColor: colors.textMuted },
  legendText: { ...typography.caption, color: colors.textMuted, fontSize: 12 },
  warn: { ...typography.caption, color: colors.warning, marginTop: spacing.sm },
  fine: { ...typography.caption, color: colors.textMuted, fontSize: 11, lineHeight: 16, marginTop: spacing.sm },
});
