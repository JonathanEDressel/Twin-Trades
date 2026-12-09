import React, { forwardRef, useRef, useState } from 'react';
import { Animated, Platform, Pressable, StyleSheet, Text, TextInput, TextInputProps, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';

interface TextFieldProps extends TextInputProps {
  label: string;
  /** Shown under the field in red; also marks the field invalid. */
  error?: string | null;
  hint?: string;
  /** For passwords: adds a show/hide toggle. */
  secure?: boolean;
}

/**
 * On web the browser draws its own square focus ring inside our rounded field, and
 * autofill paints the field light blue/yellow. Turn both off once; our border shows focus.
 */
function installWebInputStyles() {
  if (Platform.OS !== 'web' || typeof document === 'undefined' || document.getElementById('tt-input-css')) return;
  const el = document.createElement('style');
  el.id = 'tt-input-css';
  el.textContent = `
    input:focus, textarea:focus { outline: none; }
    input:-webkit-autofill, input:-webkit-autofill:hover, input:-webkit-autofill:focus {
      -webkit-box-shadow: 0 0 0 1000px ${colors.surface} inset;
      -webkit-text-fill-color: ${colors.textPrimary};
      caret-color: ${colors.textPrimary};
      transition: background-color 9999s;
    }`;
  document.head.appendChild(el);
}
installWebInputStyles();

/** A labelled input whose outline brightens on focus. */
export const TextField = forwardRef<TextInput, TextFieldProps>(function TextField(
  { label, error, hint, secure, style, onFocus, onBlur, ...rest },
  ref,
) {
  const [focused, setFocused] = useState(false);
  const [hidden, setHidden] = useState(true);
  const focus = useRef(new Animated.Value(0)).current;

  function animate(to: number) {
    Animated.timing(focus, { toValue: to, duration: 160, useNativeDriver: false }).start();
  }

  const borderColor = error
    ? colors.danger
    : focus.interpolate({ inputRange: [0, 1], outputRange: [colors.borderStrong, colors.accent] });
  const backgroundColor = focus.interpolate({ inputRange: [0, 1], outputRange: [colors.surface, colors.surfaceRaised] });

  return (
    <View style={styles.wrap}>
      <Text style={[styles.label, focused && { color: colors.textSecondary }]}>{label}</Text>
      <Animated.View style={[styles.field, { borderColor, backgroundColor }]}>
        <TextInput
          ref={ref}
          placeholderTextColor={colors.textFaint}
          selectionColor={colors.accent}
          keyboardAppearance="dark"
          secureTextEntry={secure ? hidden : rest.secureTextEntry}
          accessibilityLabel={label}
          {...rest}
          style={[styles.input, style]}
          onFocus={(e) => {
            setFocused(true);
            animate(1);
            onFocus?.(e);
          }}
          onBlur={(e) => {
            setFocused(false);
            animate(0);
            onBlur?.(e);
          }}
        />
        {secure ? (
          <Pressable
            onPress={() => setHidden((h) => !h)}
            hitSlop={10}
            style={styles.toggle}
            accessibilityRole="button"
            accessibilityLabel={hidden ? 'Show password' : 'Hide password'}
          >
            <Ionicons name={hidden ? 'eye-outline' : 'eye-off-outline'} size={20} color={colors.textMuted} />
          </Pressable>
        ) : null}
      </Animated.View>
      {error ? (
        <Text style={styles.error}>{error}</Text>
      ) : hint ? (
        <Text style={styles.hint}>{hint}</Text>
      ) : null}
    </View>
  );
});

const styles = StyleSheet.create({
  wrap: { marginBottom: spacing.md },
  label: { ...typography.caption, color: colors.textMuted, marginBottom: 6, fontWeight: '500' },
  field: {
    flexDirection: 'row',
    alignItems: 'center',
    borderWidth: 1,
    borderRadius: radius.md,
    paddingHorizontal: spacing.md,
    minHeight: 52,
  },
  input: {
    flex: 1,
    ...typography.body,
    color: colors.textPrimary,
    paddingVertical: 14,
    paddingHorizontal: 0,
    ...(Platform.OS === 'android' ? { includeFontPadding: false, textAlignVertical: 'center' as const } : null),
  },
  toggle: { marginLeft: spacing.sm },
  error: { ...typography.caption, color: colors.danger, marginTop: 6 },
  hint: { ...typography.caption, color: colors.textMuted, marginTop: 6, lineHeight: 18 },
});
