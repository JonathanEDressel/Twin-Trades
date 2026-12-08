import React, { useMemo, useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { useQuery } from '@tanstack/react-query';
import { fetchPlans } from '@/services/subscription';
import { PlanOption, PlanTier } from '@/models/Subscription';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';

type Period = 'monthly' | 'annual';

function slotsLabel(slots: number | null): string {
  if (slots == null) return 'Unlimited portfolios';
  return slots === 1 ? '1 portfolio' : `${slots} portfolios`;
}

/**
 * Tiers on sale (from the server) with a monthly / annual switch. The price shown is the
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
  const { data: plans = [] } = useQuery({ queryKey: ['subscription-plans'], queryFn: fetchPlans });
  const shown = useMemo(() => plans.filter((p) => p.plan === period), [plans, period]);
  const recommended: PlanTier = 'plus';

  return (
    <View>
      <View style={styles.toggle} accessibilityRole="tablist">
        {(['monthly', 'annual'] as Period[]).map((p) => (
          <TouchableOpacity
            key={p}
            style={[styles.toggleItem, period === p && styles.toggleItemOn]}
            onPress={() => setPeriod(p)}
            accessibilityRole="tab"
            accessibilityState={{ selected: period === p }}
          >
            <Text style={[styles.toggleText, period === p && styles.toggleTextOn]}>
              {p === 'monthly' ? 'Monthly' : 'Yearly · save ~17%'}
            </Text>
          </TouchableOpacity>
        ))}
      </View>

      {shown.map((plan) => {
        const current = plan.product_id === currentProductId;
        const price = storePrices[plan.product_id] ?? `$${Number(plan.price).toFixed(2)}`;
        return (
          <TouchableOpacity
            key={plan.product_id}
            activeOpacity={0.8}
            disabled={disabled || current}
            onPress={() => onSelect(plan)}
            style={[styles.card, plan.tier === recommended && styles.cardHighlight, current && styles.cardCurrent]}
            accessibilityLabel={`${plan.tier_name}, ${slotsLabel(plan.slots)}, ${price} per ${period === 'monthly' ? 'month' : 'year'}`}
          >
            <View style={{ flex: 1 }}>
              <View style={styles.nameRow}>
                <Text style={styles.name}>{plan.tier_name}</Text>
                {plan.tier === recommended && !current ? <Text style={styles.tag}>Popular</Text> : null}
              </View>
              <Text style={styles.slots}>{slotsLabel(plan.slots)}</Text>
            </View>
            <View style={{ alignItems: 'flex-end' }}>
              <Text style={styles.price}>{price}</Text>
              <Text style={styles.per}>{current ? 'Current plan' : period === 'monthly' ? 'per month' : 'per year'}</Text>
            </View>
          </TouchableOpacity>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  toggle: {
    flexDirection: 'row',
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: 3,
    marginBottom: spacing.sm,
  },
  toggleItem: { flex: 1, paddingVertical: spacing.sm, alignItems: 'center', borderRadius: radius.sm },
  toggleItemOn: { backgroundColor: colors.accent + '22' },
  toggleText: { ...typography.caption, color: colors.textMuted, fontWeight: '600' },
  toggleTextOn: { color: colors.accent },
  card: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: colors.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    marginBottom: spacing.sm,
  },
  cardHighlight: { borderColor: colors.accent },
  cardCurrent: { opacity: 0.6 },
  nameRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  name: { ...typography.headline, color: colors.textPrimary },
  tag: {
    ...typography.caption,
    fontSize: 11,
    fontWeight: '700',
    color: colors.accent,
    backgroundColor: colors.accent + '1A',
    paddingHorizontal: 6,
    paddingVertical: 2,
    borderRadius: radius.sm,
    overflow: 'hidden',
  },
  slots: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  price: { ...typography.headline, color: colors.textPrimary },
  per: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
});
