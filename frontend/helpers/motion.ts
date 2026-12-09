/**
 * Motion: one set of durations and curves for the whole app, Reduce Motion respected,
 * and light haptics for the moments that matter (a press, a success, an error).
 */
import { useEffect, useState } from 'react';
import { AccessibilityInfo, Easing, Platform } from 'react-native';
import * as Haptics from 'expo-haptics';

/** The native animation driver exists only on iOS/Android; on the web Animated runs in JS. */
export const NATIVE_DRIVER = Platform.OS !== 'web';

export const duration = {
  fast: 160,
  base: 260,
  slow: 420,
  intro: 1900,
} as const;

export const easing = {
  /** Things arriving: quick start, soft landing. */
  out: Easing.bezier(0.16, 1, 0.3, 1),
  /** Things moving between two places. */
  inOut: Easing.bezier(0.65, 0, 0.35, 1),
} as const;

export const spring = {
  press: { speed: 40, bounciness: 0 },
  settle: { speed: 14, bounciness: 6 },
} as const;

let reduceMotion = false;
AccessibilityInfo.isReduceMotionEnabled?.()
  .then((v) => {
    reduceMotion = v;
  })
  .catch(() => {});
AccessibilityInfo.addEventListener?.('reduceMotionChanged', (v) => {
  reduceMotion = v;
});

/** True when the user asked the system for less motion. */
export function prefersReducedMotion(): boolean {
  return reduceMotion;
}

export function useReducedMotion(): boolean {
  const [value, setValue] = useState(reduceMotion);
  useEffect(() => {
    let alive = true;
    AccessibilityInfo.isReduceMotionEnabled?.()
      .then((v) => alive && setValue(v))
      .catch(() => {});
    const sub = AccessibilityInfo.addEventListener?.('reduceMotionChanged', setValue);
    return () => {
      alive = false;
      sub?.remove?.();
    };
  }, []);
  return value;
}

const canBuzz = Platform.OS === 'ios' || Platform.OS === 'android';

export const haptic = {
  tap() {
    if (canBuzz) Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
  },
  select() {
    if (canBuzz) Haptics.selectionAsync().catch(() => {});
  },
  success() {
    if (canBuzz) Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
  },
  error() {
    if (canBuzz) Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error).catch(() => {});
  },
};
