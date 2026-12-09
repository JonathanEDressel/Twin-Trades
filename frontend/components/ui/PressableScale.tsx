import React, { useRef } from 'react';
import { Animated, Pressable, PressableProps, StyleProp, ViewStyle } from 'react-native';
import { haptic, spring, NATIVE_DRIVER } from '@/helpers/motion';

interface PressableScaleProps extends Omit<PressableProps, 'style'> {
  style?: StyleProp<ViewStyle>;
  /** How far it shrinks while held (0.97 = 3%). */
  scaleTo?: number;
  /** Light tap feedback on press. */
  haptics?: boolean;
  children?: React.ReactNode;
}

/** A pressable that eases down slightly under the finger and springs back. */
export function PressableScale({
  style,
  scaleTo = 0.97,
  haptics = false,
  onPressIn,
  onPressOut,
  onPress,
  disabled,
  children,
  ...rest
}: PressableScaleProps) {
  const scale = useRef(new Animated.Value(1)).current;

  function to(value: number) {
    Animated.spring(scale, { toValue: value, useNativeDriver: NATIVE_DRIVER, ...spring.press }).start();
  }

  return (
    <Pressable
      {...rest}
      disabled={disabled}
      onPressIn={(e) => {
        to(scaleTo);
        onPressIn?.(e);
      }}
      onPressOut={(e) => {
        to(1);
        onPressOut?.(e);
      }}
      onPress={(e) => {
        if (haptics) haptic.tap();
        onPress?.(e);
      }}
    >
      <Animated.View style={[style, { transform: [{ scale }] }, disabled ? { opacity: 0.45 } : null]}>
        {children}
      </Animated.View>
    </Pressable>
  );
}
