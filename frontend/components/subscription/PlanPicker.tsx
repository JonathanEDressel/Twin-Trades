import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Animated, StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useQuery } from '@tanstack/react-query';
import { fetchPlans } from '@/services/subscription';
import { PlanOption, PlanTier } from '@/models/Subscription';
import { PressableScale } from '@/components/ui/PressableScale';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Badge } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { haptic, prefersReducedMotion } from '@/helpers/motion';

type Period = 'monthly' | 'annual';

const RECOMMENDED: PlanTier = 'plus';

function slotsLabel(slots: number | null): string {
  if (slots == null) return 'Unlimited portfolios';
  return slots === 1 ? '1 portfolio' : `${slots} portfolios`;
}

/**
 * Tiers on sale (from the server) with a monthly / yearly switch. Tap a plan to choose it,
 * then confirm with the button below (the App Store sheet follows). The price shown is the
 * App Store's localised price when StoreKit has loaded it, else the server's USD price.
 */
export function PlanPicker({
  currentProductId,
  storePrices = {},
  disabled,
  onSelect,
}: {
  currentProductId?: string | null;
  storePrices?: Record<string, string>;
  disabled?: boolean;
  onSelect: (plan: PlanOption) => void;
}) {
  const [period, setPeriod] = useState<Period>('monthly');
  const { data: plans = [], isLoading } = useQuery({ queryKey: ['subscription-plans'], queryFn: fetchPlans });
  const shown = useMemo(() => plans.filter((p) => p.plan === period), [plans, period]);
  const [chosenTier, setChosenTier] = useState<PlanTier | null>(null);

  // Default to the recommended plan (or the first one that isn't the current plan).
  const selectable = shown.filter((p) => p.product_id !== currentProductId);
  const chosen =
    selectable.find((p) => p.tier === chosenTier) ??
    selectable.find((p) => p.tier === RECOMMENDED) ??
    selectable[0] ??
    null;

  const per = period === 'monthly' ? 'month' : 'year';
  const action = chosen
    ? `${currentProductId ? 'Switch to' : 'Continue with'} ${chosen.tier_name}`
    : 'Choose a plan';

  return (
    <View>
      <SegmentedControl
        options={[
          { value: 'monthly', label: 'Monthly' },
          { value: 'annual', label: 'Yearly · save ~17%' },
        ]}
        value={period}
        onChange={setPeriod}
        style={{ marginBottom: spacing.md }}
      />

      {isLoading && (
        <View style={{ gap: spacing.sm + 4 }}>
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} height={76} rounded={radius.lg} />
          ))}
        </View>
      )}

      {shown.map((plan) => {
        const current = plan.product_id === currentProductId;
        const price = storePrices[plan.product_id] ?? `$${Number(plan.price).toFixed(2)}`;
        return (
          <PlanCard
            key={plan.product_id}
            plan={plan}
            price={price}
            per={per}
            current={current}
            selected={!current && chosen?.product_id === plan.product_id}
            disabled={disabled || current}
            onPress={() => {
              haptic.select();
              setChosenTier(plan.tier);
            }}
          />
        );
      })}

      {shown.length > 0 && (
        <PrimaryButton
          title={action}
          onPress={() => chosen && onSelect(chosen)}
          disabled={disabled || !chosen}
          style={{ marginTop: spacing.sm }}
        />
      )}
    </View>
  );
}

function PlanCard({
  plan,
  price,
  per,
  current,
  selected,
  disabled,
  onPress,
}: {
  plan: PlanOption;
  price: string;
  per: string;
  current: boolean;
  selected: boolean;
  disabled?: boolean;
  onPress: () => void;
}) {
  const ring = useRef(new Animated.Value(selected ? 1 : 0)).current;
  useEffect(() => {
    if (prefersReducedMotion()) ring.setValue(selected ? 1 : 0);
    else Animated.timing(ring, { toValue: selected ? 1 : 0, duration: 200, useNativeDriver: false }).start();
  }, [selected]);

  const borderColor = ring.interpolate({ inputRange: [0, 1], outputRange: [colors.border, colors.accent] });
  const backgroundColor = ring.interpolate({ inputRange: [0, 1], outputRange: [colors.surface, '#111A28'] });

  return (
    <PressableScale
      onPress={onPress}
      disabled={disabled}
      scaleTo={0.98}
      accessibilityRole="radio"
      accessibilityState={{ checked: selected, disabled: !!disabled }}
      accessibilityLabel={`${plan.tier_name}, ${slotsLabel(plan.slots)}, ${price} per ${per}${current ? ', current plan' : ''}`}
      style={{ marginBottom: spacing.sm + 4 }}
    >
      <Animated.View style={[styles.card, { borderColor, backgroundColor }]}>
        <View style={[styles.radio, selected && styles.radioOn]}>
          {selected ? <Ionicons name="checkmark" size={14} color="#FFFFFF" /> : null}
        </View>
        <View style={{ flex: 1 }}>
          <View style={styles.nameRow}>
            <Text style={styles.name}>{plan.tier_name}</Text>
            {current ? (
              <Badge label="Current" />
            ) : plan.tier === RECOMMENDED ? (
              <Badge label="Popular" tone="accent" />
            ) : null}
          </View>
          <Text style={styles.slots}>{slotsLabel(plan.slots)}</Text>
        </View>
        <View style={{ alignItems: 'flex-end' }}>
          <Text style={styles.price}>{price}</Text>
          <Text style={styles.per}>per {per}</Text>
        </View>
      </Animated.View>
    </PressableScale>
  );
}

const styles = StyleSheet.create({
  card: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    borderRadius: radius.lg,
    borderWidth: 1.5,
    paddingVertical: spacing.md + 2,
    paddingHorizontal: spacing.md,
  },
  radio: {
    width: 22,
    height: 22,
    borderRadius: 11,
    borderWidth: 1.5,
    borderColor: colors.borderStrong,
    alignItems: 'center',
    justifyContent: 'center',
  },
  radioOn: { backgroundColor: colors.accent, borderColor: colors.accent },
  nameRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  name: { ...typography.headline, color: colors.textPrimary },
  slots: { ...typography.caption, color: colors.textMuted, marginTop: 3 },
  price: { fontSize: 20, fontWeight: '700', letterSpacing: -0.3, color: colors.textPrimary, ...typography.number },
  per: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
});
