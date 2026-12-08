import React, { useEffect, useRef, useState } from 'react';
import { Animated, LayoutChangeEvent, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import type { BottomTabBarProps } from '@react-navigation/bottom-tabs';
import { colors, radius, spacing } from '@/helpers/designTokens';
import { haptic, prefersReducedMotion } from '@/helpers/motion';

type IconName = keyof typeof Ionicons.glyphMap;

/** Route name → label and icons (outline when idle, filled when chosen). */
export const TABS: Record<string, { label: string; icon: IconName; active: IconName }> = {
  index: { label: 'Home', icon: 'home-outline', active: 'home' },
  marketplace: { label: 'Explore', icon: 'compass-outline', active: 'compass' },
  trades: { label: 'Activity', icon: 'pulse-outline', active: 'pulse' },
  settings: { label: 'Account', icon: 'person-circle-outline', active: 'person-circle' },
};

/** A floating bar; a soft highlight glides to the chosen tab. */
export function TabBar({ state, navigation }: BottomTabBarProps) {
  const insets = useSafeAreaInsets();
  const routes = state.routes.filter((r) => TABS[r.name]);
  const current = routes.findIndex((r) => r.key === state.routes[state.index]?.key);
  const [width, setWidth] = useState(0);
  const x = useRef(new Animated.Value(Math.max(current, 0))).current;

  useEffect(() => {
    if (current < 0) return;
    if (prefersReducedMotion()) x.setValue(current);
    else Animated.spring(x, { toValue: current, useNativeDriver: true, speed: 18, bounciness: 5 }).start();
  }, [current]);

  const slot = width > 0 ? (width - 12) / routes.length : 0;

  return (
    <View pointerEvents="box-none" style={[styles.wrap, { paddingBottom: Math.max(insets.bottom, spacing.sm) }]}>
      <View style={styles.bar} onLayout={(e: LayoutChangeEvent) => setWidth(e.nativeEvent.layout.width)} accessibilityRole="tablist">
        {slot > 0 && current >= 0 && (
          <Animated.View style={[styles.highlight, { width: slot, transform: [{ translateX: Animated.multiply(x, slot) }] }]} />
        )}
        {routes.map((route) => {
          const tab = TABS[route.name];
          const focused = route.key === state.routes[state.index]?.key;
          return (
            <Pressable
              key={route.key}
              style={styles.item}
              accessibilityRole="tab"
              accessibilityState={{ selected: focused }}
              accessibilityLabel={tab.label}
              onPress={() => {
                const event = navigation.emit({ type: 'tabPress', target: route.key, canPreventDefault: true });
                if (!focused && !event.defaultPrevented) {
                  haptic.select();
                  navigation.navigate(route.name, route.params);
                }
              }}
            >
              <Ionicons name={focused ? tab.active : tab.icon} size={22} color={focused ? colors.textPrimary : colors.textMuted} />
              <Text style={[styles.label, focused && styles.labelActive]}>{tab.label}</Text>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { position: 'absolute', left: 0, right: 0, bottom: 0, paddingHorizontal: spacing.md },
  bar: {
    flexDirection: 'row',
    backgroundColor: 'rgba(22, 27, 36, 0.96)',
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    padding: 6,
    shadowColor: '#000',
    shadowOpacity: 0.5,
    shadowRadius: 24,
    shadowOffset: { width: 0, height: 12 },
    elevation: 16,
  },
  highlight: {
    position: 'absolute',
    top: 6,
    bottom: 6,
    left: 6,
    borderRadius: radius.pill,
    backgroundColor: colors.surfacePressed,
  },
  item: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingVertical: 8, gap: 2 },
  label: { fontSize: 11, fontWeight: '600', color: colors.textMuted },
  labelActive: { color: colors.textPrimary },
});
