import React, { useEffect, useRef, useState } from 'react';
import { Animated, StyleSheet, Text, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useQuery } from '@tanstack/react-query';
import { fetchPlans } from '@/services/subscription';
import { PlanOption } from '@/models/Subscription';
import { PressableScale } from '@/components/ui/PressableScale';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Badge } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { haptic, prefersReducedMotion } from '@/helpers/motion';

const RECOMMENDED = 'annual';

const LABELS: Record<string, { name: string; per: string }> = {
  monthly: { name: 'Monthly', per: 'per month' },
  annual: { name: 'Yearly', per: 'per year' },
  lifetime: { name: 'Lifetime', per: 'one time' },
};

/** "Save 17%" for the yearly plan against twelve monthly payments. */
function savings(plan: PlanOption, plans: PlanOption[]): string | null {
  if (plan.plan !== 'annual') return null;
  const monthly = plans.find((p) => p.plan === 'monthly');
  if (!monthly) return null;
  const pct = Math.round((1 - Number(plan.price) / (Number(monthly.price) * 12)) * 100);
  return pct > 0 ? `Save ${pct}%` : null;
}

/**
 * The plan's three ways to pay (from the server): monthly, yearly, lifetime. Every option
 * covers unlimited portfolios. Tap one, then confirm with the button below (the App Store
 * sheet follows). The price is the App Store's localised price when StoreKit has loaded
 * it, else the server's USD price.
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
  const { data: plans = [], isLoading } = useQuery({ queryKey: ['subscription-plans'], queryFn: fetchPlans });
  const [chosenId, setChosenId] = useState<string | null>(null);

  const selectable = plans.filter((p) => p.product_id !== currentProductId);
  const chosen =
    selectable.find((p) => p.product_id === chosenId) ??
    selectable.find((p) => p.plan === RECOMMENDED) ??
    selectable[0] ??
    null;

  const action = chosen
    ? `${currentProductId ? 'Switch to' : 'Continue with'} ${LABELS[chosen.plan]?.name ?? chosen.plan}`
    : 'Choose a plan';

  return (
    <View>
      {isLoading && (
        <View style={{ gap: spacing.sm + 4 }}>
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} height={76} rounded={radius.lg} />
          ))}
        </View>
      )}

      {plans.map((plan) => {
        const current = plan.product_id === currentProductId;
        const price = storePrices[plan.product_id] ?? `$${Number(plan.price).toFixed(2)}`;
        return (
          <PlanCard
            key={plan.product_id}
            plan={plan}
            price={price}
            note={savings(plan, plans)}
            current={current}
            selected={!current && chosen?.product_id === plan.product_id}
            disabled={disabled || current}
            onPress={() => {
              haptic.select();
              setChosenId(plan.product_id);
            }}
          />
        );
      })}

      {plans.length > 0 && (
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
  note,
  current,
  selected,
  disabled,
  onPress,
}: {
  plan: PlanOption;
  price: string;
  note: string | null;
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
  const label = LABELS[plan.plan] ?? { name: plan.plan, per: '' };

  return (
    <PressableScale
      onPress={onPress}
      disabled={disabled}
      scaleTo={0.98}
      accessibilityRole="radio"
      accessibilityState={{ checked: selected, disabled: !!disabled }}
      accessibilityLabel={`${label.name}, unlimited portfolios, ${price} ${label.per}${current ? ', current plan' : ''}`}
      style={{ marginBottom: spacing.sm + 4 }}
    >
      <Animated.View style={[styles.card, { borderColor, backgroundColor }]}>
        <View style={[styles.radio, selected && styles.radioOn]}>
          {selected ? <Ionicons name="checkmark" size={14} color="#FFFFFF" /> : null}
        </View>
        <View style={{ flex: 1 }}>
          <View style={styles.nameRow}>
            <Text style={styles.name}>{label.name}</Text>
            {current ? (
              <Badge label="Current" />
            ) : note ? (
              <Badge label={note} tone="accent" />
            ) : null}
          </View>
          <Text style={styles.slots}>Unlimited portfolios</Text>
        </View>
        <View style={{ alignItems: 'flex-end' }}>
          <Text style={styles.price}>{price}</Text>
          <Text style={styles.per}>{label.per}</Text>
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
