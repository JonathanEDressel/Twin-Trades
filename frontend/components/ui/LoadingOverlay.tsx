import React, { useEffect, useRef } from 'react';
import { ActivityIndicator, Animated, StyleSheet, View } from 'react-native';
import { colors, radius } from '@/helpers/designTokens';
import { NATIVE_DRIVER } from '@/helpers/motion';

/** Dims the screen while something it depends on is in flight. */
export function LoadingOverlay() {
  const opacity = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    Animated.timing(opacity, { toValue: 1, duration: 180, useNativeDriver: NATIVE_DRIVER }).start();
  }, []);
  return (
    <Animated.View style={[styles.overlay, { opacity }]} accessibilityLabel="Loading" accessibilityRole="progressbar">
      <View style={styles.box}>
        <ActivityIndicator size="large" color={colors.textPrimary} />
      </View>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  overlay: {
    ...StyleSheet.absoluteFillObject,
    backgroundColor: colors.overlay,
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 100,
  },
  box: {
    width: 84,
    height: 84,
    borderRadius: radius.lg,
    backgroundColor: colors.surfaceRaised,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
