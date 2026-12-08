import React, { useEffect, useRef } from 'react';
import { Animated, PanResponder, StyleSheet, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { colors, typography } from '@/helpers/designTokens';
import { haptic } from '@/helpers/motion';

const THUMB_SIZE = 52;
const PADDING = 5;
const TRACK_HEIGHT = THUMB_SIZE + PADDING * 2;
const SWIPE_THRESHOLD = 0.82;

interface SwipeToConfirmProps {
  label: string;
  onComplete: () => void;
  disabled?: boolean;
  /** Change this to snap the thumb back (e.g. after a cancelled Face ID prompt). */
  resetKey?: number;
}

/**
 * A deliberate, hard-to-trigger-by-accident confirmation. The knob must be dragged
 * most of the way across; the track fills behind it and the label fades as it goes.
 * Released early, it springs back. Screen-reader users get an "activate" action with
 * the same label, since a drag isn't possible for them.
 */
export function SwipeToConfirm({ label, onComplete, disabled = false, resetKey = 0 }: SwipeToConfirmProps) {
  // JS driver throughout: the fill width and label opacity come from the same value.
  const translateX = useRef(new Animated.Value(0)).current;
  const trackWidth = useRef(0);
  const disabledRef = useRef(disabled);
  disabledRef.current = disabled;
  const onCompleteRef = useRef(onComplete);
  onCompleteRef.current = onComplete;

  useEffect(() => {
    Animated.spring(translateX, { toValue: 0, useNativeDriver: false, bounciness: 6 }).start();
  }, [resetKey, translateX]);

  const maxTravel = () => trackWidth.current - THUMB_SIZE - PADDING * 2;

  const panResponder = useRef(
    PanResponder.create({
      onStartShouldSetPanResponder: () => !disabledRef.current,
      onMoveShouldSetPanResponder: () => !disabledRef.current,
      // Keep the gesture even if a parent ScrollView wants it.
      onPanResponderTerminationRequest: () => false,
      onPanResponderGrant: () => haptic.select(),
      onPanResponderMove: (_, gs) => {
        const max = maxTravel();
        if (max <= 0) return;
        translateX.setValue(Math.max(0, Math.min(gs.dx, max)));
      },
      onPanResponderRelease: (_, gs) => {
        const max = maxTravel();
        if (max <= 0) return;
        if (gs.dx >= max * SWIPE_THRESHOLD) {
          haptic.success();
          Animated.spring(translateX, { toValue: max, useNativeDriver: false, bounciness: 0 }).start();
          onCompleteRef.current();
        } else {
          Animated.spring(translateX, { toValue: 0, useNativeDriver: false, bounciness: 8 }).start();
        }
      },
      onPanResponderTerminate: () => {
        Animated.spring(translateX, { toValue: 0, useNativeDriver: false }).start();
      },
    }),
  ).current;

  const labelOpacity = translateX.interpolate({ inputRange: [0, 90], outputRange: [1, 0], extrapolate: 'clamp' });
  const fillWidth = Animated.add(translateX, THUMB_SIZE + PADDING * 2);

  return (
    <View
      style={[styles.track, disabled && styles.trackDisabled]}
      onLayout={(e) => {
        trackWidth.current = e.nativeEvent.layout.width;
      }}
      accessible
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled }}
      accessibilityActions={[{ name: 'activate', label }]}
      onAccessibilityAction={(e) => {
        if (e.nativeEvent.actionName === 'activate' && !disabledRef.current) {
          haptic.success();
          onCompleteRef.current();
        }
      }}
    >
      {!disabled && <Animated.View style={[styles.fill, { width: fillWidth }]} />}
      <Animated.Text
        style={[styles.label, disabled && styles.labelDisabled, { opacity: labelOpacity }]}
        numberOfLines={1}
      >
        {label}
      </Animated.Text>
      <Animated.View
        style={[styles.thumb, disabled && styles.thumbDisabled, { transform: [{ translateX }] }]}
        {...panResponder.panHandlers}
      >
        <Ionicons name="chevron-forward" size={24} color={disabled ? colors.textFaint : colors.onLight} />
      </Animated.View>
    </View>
  );
}

const styles = StyleSheet.create({
  track: {
    height: TRACK_HEIGHT,
    backgroundColor: colors.surfaceRaised,
    borderRadius: TRACK_HEIGHT / 2,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    justifyContent: 'center',
    alignItems: 'center',
    overflow: 'hidden',
  },
  trackDisabled: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
  },
  fill: {
    position: 'absolute',
    left: 0,
    top: 0,
    bottom: 0,
    borderRadius: TRACK_HEIGHT / 2,
    backgroundColor: colors.accentSoft,
  },
  label: {
    ...typography.callout,
    color: colors.textPrimary,
    fontWeight: '600',
    position: 'absolute',
    left: THUMB_SIZE + PADDING * 3,
    right: PADDING * 3,
    textAlign: 'center',
  },
  labelDisabled: {
    color: colors.textMuted,
  },
  thumb: {
    position: 'absolute',
    left: PADDING,
    width: THUMB_SIZE,
    height: THUMB_SIZE,
    borderRadius: THUMB_SIZE / 2,
    backgroundColor: colors.textPrimary,
    alignItems: 'center',
    justifyContent: 'center',
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 4 },
    shadowOpacity: 0.35,
    shadowRadius: 8,
    elevation: 4,
  },
  thumbDisabled: {
    backgroundColor: colors.surfaceRaised,
  },
});
