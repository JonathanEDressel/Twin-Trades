/**
 * A six-box code entry. One hidden TextInput takes the typing (so paste and the iOS
 * one-time-code suggestion work); the boxes only show it. A highlight glides to the
 * box being filled.
 */
import React, { forwardRef, useEffect, useRef, useState } from 'react';
import { Animated, LayoutChangeEvent, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { colors, radius, typography } from '@/helpers/designTokens';
import { prefersReducedMotion, NATIVE_DRIVER } from '@/helpers/motion';

interface CodeInputProps {
  value: string;
  onChange: (value: string) => void;
  length?: number;
  /** Called once when every box is filled. */
  onComplete?: (value: string) => void;
  error?: boolean;
  autoFocus?: boolean;
}

const GAP = 10;

export const CodeInput = forwardRef<TextInput, CodeInputProps>(function CodeInput(
  { value, onChange, length = 6, onComplete, error = false, autoFocus = true },
  ref,
) {
  const inner = useRef<TextInput>(null);
  const [focused, setFocused] = useState(false);
  const [width, setWidth] = useState(0);
  const active = Math.min(value.length, length - 1);
  const x = useRef(new Animated.Value(active)).current;
  const shown = useRef(new Animated.Value(0)).current;
  const shake = useRef(new Animated.Value(0)).current;

  React.useImperativeHandle(ref, () => inner.current as TextInput);

  useEffect(() => {
    if (prefersReducedMotion()) x.setValue(active);
    else Animated.spring(x, { toValue: active, useNativeDriver: NATIVE_DRIVER, speed: 22, bounciness: 6 }).start();
  }, [active]);

  useEffect(() => {
    Animated.timing(shown, { toValue: focused ? 1 : 0, duration: 160, useNativeDriver: NATIVE_DRIVER }).start();
  }, [focused]);

  useEffect(() => {
    if (!error || prefersReducedMotion()) return;
    shake.setValue(0);
    Animated.sequence(
      [8, -8, 5, -5, 0].map((to) => Animated.timing(shake, { toValue: to, duration: 55, useNativeDriver: NATIVE_DRIVER })),
    ).start();
  }, [error]);

  const box = width > 0 ? (width - GAP * (length - 1)) / length : 0;

  return (
    <Pressable onPress={() => inner.current?.focus()} accessibilityLabel="Verification code">
      <Animated.View
        style={[styles.row, { transform: [{ translateX: shake }] }]}
        onLayout={(e: LayoutChangeEvent) => setWidth(e.nativeEvent.layout.width)}
      >
        {Array.from({ length }).map((_, i) => {
          const char = value[i] ?? '';
          return (
            <View
              key={i}
              style={[
                styles.box,
                box > 0 && { width: box, flex: 0 },
                char ? styles.boxFilled : null,
                error ? styles.boxError : null,
              ]}
            >
              <Text style={styles.char}>{char}</Text>
            </View>
          );
        })}
        {box > 0 && value.length < length && (
          <Animated.View
            style={[
              styles.highlight,
              { pointerEvents: 'none' },
              {
                width: box,
                opacity: shown,
                transform: [{ translateX: Animated.multiply(x, box + GAP) }],
              },
            ]}
          />
        )}
      </Animated.View>
      <TextInput
        ref={inner}
        value={value}
        onChangeText={(text) => {
          const digits = text.replace(/\D/g, '').slice(0, length);
          onChange(digits);
          if (digits.length === length && value.length !== length) onComplete?.(digits);
        }}
        keyboardType="number-pad"
        textContentType="oneTimeCode"
        autoComplete="one-time-code"
        keyboardAppearance="dark"
        maxLength={length}
        autoFocus={autoFocus}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        caretHidden
        style={styles.hidden}
        accessibilityLabel="Verification code"
      />
    </Pressable>
  );
});

const styles = StyleSheet.create({
  row: { flexDirection: 'row', justifyContent: 'space-between' },
  box: {
    height: 58,
    flex: 1,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  boxFilled: { borderColor: colors.borderStrong, backgroundColor: colors.surfaceRaised },
  boxError: { borderColor: colors.danger },
  char: { ...typography.title, fontSize: 24, color: colors.textPrimary, ...typography.number },
  highlight: {
    position: 'absolute',
    left: 0,
    top: 0,
    height: 58,
    borderRadius: radius.md,
    borderWidth: 2,
    borderColor: colors.accent,
  },
  hidden: { position: 'absolute', width: 1, height: 1, opacity: 0.01 },
});
