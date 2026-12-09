/**
 * The Twin Trades mark as vector art: two arcs, two T's and two rising sets of candles,
 * blue on the left and teal on the right. `LogoMark` draws it still; `AnimatedLogoMark`
 * builds it piece by piece for the sign-in screen.
 */
import React, { useEffect, useId, useRef } from 'react';
import { Animated, Easing, StyleSheet, View } from 'react-native';
import Svg, { Circle, Defs, G, Line, LinearGradient, Path, RadialGradient, Rect, Stop } from 'react-native-svg';
import { AnimatedPath } from '@/components/ui/AnimatedPath';
import { easing as curves, NATIVE_DRIVER } from '@/helpers/motion';

const LEFT_ARC = 'M86.1 21.2 A80 80 0 0 0 86.1 178.8';
const RIGHT_ARC = 'M113.9 21.2 A80 80 0 0 1 113.9 178.8';
const ARC_LENGTH = 224;
const LEFT_T = 'M42 56 L97 56 L97 152 L91.5 162 L86 152 L86 69 L54 69 Z';
const RIGHT_T = 'M158 56 L103 56 L103 152 L108.5 162 L114 152 L114 69 L146 69 Z';

type Candle = { x: number; top: number; bottom: number; side: 'l' | 'r' };
const CANDLES: Candle[] = [
  { x: 56, top: 118, bottom: 134, side: 'l' },
  { x: 66, top: 106, bottom: 124, side: 'l' },
  { x: 76, top: 94, bottom: 114, side: 'l' },
  { x: 124, top: 132, bottom: 146, side: 'r' },
  { x: 134, top: 120, bottom: 136, side: 'r' },
  { x: 144, top: 108, bottom: 126, side: 'r' },
  { x: 154, top: 96, bottom: 114, side: 'r' },
];

const BLUE = ['#6BB0FF', '#2F6FE8'] as const;
const TEAL = ['#7DF5D6', '#16B98F'] as const;

function useIds() {
  const raw = useId().replace(/[^a-zA-Z0-9]/g, '');
  return { blue: `b${raw}`, teal: `t${raw}`, glow: `g${raw}` };
}

function Gradients({ ids }: { ids: ReturnType<typeof useIds> }) {
  return (
    <Defs>
      <LinearGradient id={ids.blue} x1="0" y1="0" x2="0" y2="1">
        <Stop offset="0" stopColor={BLUE[0]} />
        <Stop offset="1" stopColor={BLUE[1]} />
      </LinearGradient>
      <LinearGradient id={ids.teal} x1="0" y1="0" x2="0" y2="1">
        <Stop offset="0" stopColor={TEAL[0]} />
        <Stop offset="1" stopColor={TEAL[1]} />
      </LinearGradient>
      <RadialGradient id={ids.glow} cx="50%" cy="50%" r="50%">
        <Stop offset="0" stopColor="#3C7FF2" stopOpacity="0.35" />
        <Stop offset="0.55" stopColor="#25D7A9" stopOpacity="0.12" />
        <Stop offset="1" stopColor="#07090D" stopOpacity="0" />
      </RadialGradient>
    </Defs>
  );
}

function CandleShape({ c, fill }: { c: Candle; fill: string }) {
  return (
    <G>
      <Line x1={c.x} y1={c.top - 7} x2={c.x} y2={c.bottom + 7} stroke={fill} strokeWidth={1.6} />
      <Rect x={c.x - 3.2} y={c.top} width={6.4} height={c.bottom - c.top} rx={1} fill={fill} />
    </G>
  );
}

/** The still mark. */
export function LogoMark({ size = 48 }: { size?: number }) {
  const ids = useIds();
  return (
    <Svg width={size} height={size} viewBox="0 0 200 200" accessibilityLabel="Twin Trades">
      <Gradients ids={ids} />
      <Path d={LEFT_ARC} stroke={`url(#${ids.blue})`} strokeWidth={5} fill="none" strokeLinecap="round" />
      <Path d={RIGHT_ARC} stroke={`url(#${ids.teal})`} strokeWidth={5} fill="none" strokeLinecap="round" />
      <Path d={LEFT_T} fill={`url(#${ids.blue})`} />
      <Path d={RIGHT_T} fill={`url(#${ids.teal})`} />
      {CANDLES.map((c, i) => (
        <CandleShape key={i} c={c} fill={c.side === 'l' ? BLUE[1] : TEAL[1]} />
      ))}
    </Svg>
  );
}


interface AnimatedLogoMarkProps {
  size: number;
  /** Start the build (false keeps it hidden). */
  play: boolean;
  /** Show the finished mark straight away (Reduce Motion, or a skip). */
  instant?: boolean;
  onDone?: () => void;
}

/**
 * The sign-in intro: the arcs draw themselves, the twin T's slide in from either side
 * and meet, the candles rise one by one, and a soft glow settles in behind, then
 * keeps breathing slowly.
 */
export function AnimatedLogoMark({ size, play, instant = false, onDone }: AnimatedLogoMarkProps) {
  const ids = useIds();
  const arcs = useRef(new Animated.Value(0)).current; // JS-driven (stroke offset)
  const glow = useRef(new Animated.Value(0)).current;
  const twins = useRef(new Animated.Value(0)).current;
  const candles = useRef(CANDLES.map(() => new Animated.Value(0))).current;
  const done = useRef(false);

  function finish() {
    if (done.current) return;
    done.current = true;
    onDone?.();
    Animated.loop(
      Animated.sequence([
        Animated.timing(glow, { toValue: 0.55, duration: 2600, easing: Easing.inOut(Easing.sin), useNativeDriver: NATIVE_DRIVER }),
        Animated.timing(glow, { toValue: 1, duration: 2600, easing: Easing.inOut(Easing.sin), useNativeDriver: NATIVE_DRIVER }),
      ]),
    ).start();
  }

  useEffect(() => {
    if (!play) return;
    if (instant) {
      arcs.stopAnimation();
      twins.stopAnimation();
      candles.forEach((c) => c.stopAnimation());
      arcs.setValue(1);
      twins.setValue(1);
      glow.setValue(1);
      candles.forEach((c) => c.setValue(1));
      finish();
      return;
    }
    const build = Animated.parallel([
      Animated.timing(glow, { toValue: 1, duration: 1100, easing: curves.out, useNativeDriver: NATIVE_DRIVER }),
      Animated.timing(arcs, { toValue: 1, duration: 820, easing: curves.out, useNativeDriver: false }),
      Animated.timing(twins, { toValue: 1, duration: 700, delay: 260, easing: curves.out, useNativeDriver: NATIVE_DRIVER }),
      Animated.stagger(
        70,
        candles.map((c) =>
          Animated.timing(c, { toValue: 1, duration: 320, delay: 820, easing: curves.out, useNativeDriver: NATIVE_DRIVER }),
        ),
      ),
    ]);
    build.start(({ finished }) => finished && finish());
    return () => build.stop();
  }, [play, instant]);

  const shift = size * 0.14;
  const dash = arcs.interpolate({ inputRange: [0, 1], outputRange: [ARC_LENGTH, 0] });
  const layer = StyleSheet.absoluteFill;

  return (
    <View style={{ width: size, height: size }} accessible accessibilityLabel="Twin Trades">
      {/* Glow, drawn larger than the mark so it fades out softly. */}
      <Animated.View style={[styles.glow, { opacity: glow, width: size * 1.7, height: size * 1.7, left: -size * 0.35, top: -size * 0.35 }]}>
        <Svg width="100%" height="100%" viewBox="0 0 200 200">
          <Gradients ids={ids} />
          <Circle cx={100} cy={100} r={100} fill={`url(#${ids.glow})`} />
        </Svg>
      </Animated.View>

      <Svg style={layer} viewBox="0 0 200 200">
        <Gradients ids={ids} />
        <AnimatedPath
          d={LEFT_ARC}
          stroke={`url(#${ids.blue})`}
          strokeWidth={5}
          fill="none"
          strokeLinecap="round"
          strokeDasharray={`${ARC_LENGTH}`}
          strokeDashoffset={dash}
        />
        <AnimatedPath
          d={RIGHT_ARC}
          stroke={`url(#${ids.teal})`}
          strokeWidth={5}
          fill="none"
          strokeLinecap="round"
          strokeDasharray={`${ARC_LENGTH}`}
          strokeDashoffset={dash}
        />
      </Svg>

      <Animated.View
        style={[layer, { opacity: twins, transform: [{ translateX: twins.interpolate({ inputRange: [0, 1], outputRange: [-shift, 0] }) }] }]}
      >
        <Svg width="100%" height="100%" viewBox="0 0 200 200">
          <Gradients ids={ids} />
          <Path d={LEFT_T} fill={`url(#${ids.blue})`} />
        </Svg>
      </Animated.View>
      <Animated.View
        style={[layer, { opacity: twins, transform: [{ translateX: twins.interpolate({ inputRange: [0, 1], outputRange: [shift, 0] }) }] }]}
      >
        <Svg width="100%" height="100%" viewBox="0 0 200 200">
          <Gradients ids={ids} />
          <Path d={RIGHT_T} fill={`url(#${ids.teal})`} />
        </Svg>
      </Animated.View>

      {CANDLES.map((c, i) => (
        <Animated.View
          key={i}
          style={[
            layer,
            {
              opacity: candles[i],
              transform: [{ translateY: candles[i].interpolate({ inputRange: [0, 1], outputRange: [size * 0.05, 0] }) }],
            },
          ]}
        >
          <Svg width="100%" height="100%" viewBox="0 0 200 200">
            <CandleShape c={c} fill={c.side === 'l' ? BLUE[1] : TEAL[1]} />
          </Svg>
        </Animated.View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  glow: { position: 'absolute' },
});
