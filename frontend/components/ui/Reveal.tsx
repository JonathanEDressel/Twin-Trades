import React, { useEffect, useRef } from 'react';
import { Animated, StyleProp, ViewStyle } from 'react-native';
import { duration, easing, prefersReducedMotion, NATIVE_DRIVER } from '@/helpers/motion';

interface RevealProps {
  children: React.ReactNode;
  /** Wait before appearing, for staggering a list (e.g. index * 50). */
  delay?: number;
  /** How far it rises while fading in. */
  offset?: number;
  style?: StyleProp<ViewStyle>;
}

/** Fades content in while it rises into place. Instant when Reduce Motion is on. */
export function Reveal({ children, delay = 0, offset = 14, style }: RevealProps) {
  const reduced = prefersReducedMotion();
  const progress = useRef(new Animated.Value(reduced ? 1 : 0)).current;

  useEffect(() => {
    if (reduced) return;
    const anim = Animated.timing(progress, {
      toValue: 1,
      duration: duration.slow,
      delay: Math.min(delay, 600),
      easing: easing.out,
      useNativeDriver: NATIVE_DRIVER,
    });
    anim.start();
    return () => anim.stop();
  }, []);

  return (
    <Animated.View
      style={[
        style,
        {
          opacity: progress,
          transform: [{ translateY: progress.interpolate({ inputRange: [0, 1], outputRange: [offset, 0] }) }],
        },
      ]}
    >
      {children}
    </Animated.View>
  );
}
