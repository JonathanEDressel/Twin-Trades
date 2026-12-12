import React, { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  fetchBrokerageConnections,
  disconnectBrokerage,
  fetchAvailableBrokerages,
  renameBrokerage,
} from '@/services/brokerage';
import { connectBrokerage, ConnectError } from '@/services/brokerageConnect';
import { ApiError } from '@/services/api/errors';
import { BrokerageConnection } from '@/models/Brokerage';
import { PrimaryButton } from '@/components/ui/PrimaryButton';
import { Toast } from '@/components/ui/Toast';
import { LoadingOverlay } from '@/components/ui/LoadingOverlay';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { ListGroup, ListRow } from '@/components/ui/ListRow';
import { Badge } from '@/components/ui/Card';
import { EmptyState, Skeleton } from '@/components/ui/Skeleton';
import { Reveal } from '@/components/ui/Reveal';
import { colors, radius, spacing, typography } from '@/helpers/designTokens';
import { confirmAction } from '@/helpers/confirm';
import { brokerDisplayName, connectionDetail, connectionTitle } from '@/helpers/brokerage';
import { BrokerLogo } from '@/components/ui/BrokerLogo';
import { BottomSheet, SheetHeader } from '@/components/ui/BottomSheet';
import { TextField } from '@/components/ui/TextField';
import { haptic } from '@/helpers/motion';
import { thisDevice } from '@/helpers/platformCopy';

const connectionName = connectionTitle;
const NICKNAME_MAX = 40;

export default function BrokeragesScreen() {
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState<{ message: string; variant: 'error' | 'success' } | null>(null);
  const [renaming, setRenaming] = useState<BrokerageConnection | null>(null);
  const qc = useQueryClient();

  const {
    data: brokerages = [],
    refetch: refetchBrokerages,
    isLoading,
  } = useQuery({
    queryKey: ['brokerage-connections'],
    queryFn: fetchBrokerageConnections,
  });

  const { data: availableSlugs = [] } = useQuery({
    queryKey: ['brokerage-available'],
    queryFn: fetchAvailableBrokerages,
  });

  async function handleConnect(slug: string) {
    // Robinhood and Fidelity have no OAuth: their own screens take the sign-in and seal
    // it with this phone's key.
    if (slug === 'fidelity' || slug === 'robinhood') {
      router.push(`/settings/${slug}`);
      return;
    }
    setLoading(true);
    try {
      const outcome = await connectBrokerage(slug);
      await refetchBrokerages();
      if (outcome === 'connected') setToast({ message: 'Brokerage accounts updated.', variant: 'success' });
    } catch (e) {
      const message =
        e instanceof ConnectError || e instanceof ApiError ? e.message : 'Could not connect the brokerage.';
      setToast({ message, variant: 'error' });
    } finally {
      setLoading(false);
    }
  }

  async function handleDisconnect(connection: BrokerageConnection) {
    const confirmed = await confirmAction({
      title: 'Disconnect',
      message: `Disconnect ${connectionName(connection)}?`,
      confirmText: 'Disconnect',
      destructive: true,
    });
    if (!confirmed) return;
    try {
      await disconnectBrokerage(connection.id);
      refetchBrokerages();
    } catch (e) {
      setToast({ message: 'Failed to disconnect brokerage.', variant: 'error' });
    }
  }

  async function handleRename(connection: BrokerageConnection, nickname: string | null) {
    try {
      await renameBrokerage(connection.id, nickname);
      setRenaming(null);
      haptic.success();
      await refetchBrokerages();
      // Account names show on portfolio pages and order reviews too.
      qc.invalidateQueries({ queryKey: ['portfolio'] });
      setToast({ message: nickname ? `Renamed to ${nickname}.` : 'Nickname removed.', variant: 'success' });
    } catch (e) {
      setToast({ message: e instanceof ApiError ? e.message : 'Could not rename the account.', variant: 'error' });
    }
  }

  const connectedSlugs = new Set(brokerages.map((b) => b.brokerage_slug));
  // Robinhood and Fidelity stay available, to link more accounts (or link again).
  const DIRECT = ['robinhood', 'fidelity'];
  const rank = (slug: string) => (DIRECT.includes(slug) ? DIRECT.indexOf(slug) : DIRECT.length);
  const unconnectedSlugs = availableSlugs
    .filter((slug) => DIRECT.includes(slug) || !connectedSlugs.has(slug))
    .sort((a, b) => rank(a) - rank(b));

  function connectTitle(slug: string): string {
    if (slug === 'robinhood') return connectedSlugs.has('robinhood') ? 'Link Robinhood again' : 'Connect Robinhood';
    if (slug === 'fidelity') return connectedSlugs.has('fidelity') ? 'Link Fidelity again' : 'Connect Fidelity';
    return `Connect ${brokerDisplayName(slug)}`;
  }

  return (
    <>
      <Screen title="Brokerages" subtitle="Accounts Twin Trades can place your approved orders in.">
        {isLoading ? (
          <View style={{ gap: spacing.sm + 4 }}>
            <Skeleton height={64} rounded={radius.lg} />
            <Skeleton height={64} rounded={radius.lg} />
          </View>
        ) : brokerages.length > 0 ? (
          <Reveal delay={40}>
            <ListGroup>
              {brokerages.map((b) => (
                <View key={b.id}>
                  <View style={styles.row}>
                    <BrokerLogo slug={b.brokerage_slug} size={40} />
                    <View style={{ flex: 1 }}>
                      <Text style={styles.name} numberOfLines={1}>
                        {connectionName(b)}
                      </Text>
                      {connectionDetail(b) ? (
                        <Text style={styles.sub} numberOfLines={1}>
                          {connectionDetail(b)}
                        </Text>
                      ) : null}
                    </View>
                    <Badge
                      label={b.can_trade === false ? 'Read-only' : 'Connected'}
                      tone={b.can_trade === false ? 'warning' : 'success'}
                    />
                  </View>
                  {b.can_trade === false && (
                    <View style={styles.readOnly}>
                      <Text style={styles.readOnlyText}>Holdings show here, but orders can't be placed.</Text>
                    </View>
                  )}
                  <View style={styles.actions}>
                    <Pressable
                      onPress={() => setRenaming(b)}
                      hitSlop={6}
                      style={styles.action}
                      accessibilityRole="button"
                      accessibilityLabel={`Rename ${connectionName(b)}`}
                    >
                      <Ionicons name="pencil" size={13} color={colors.accent} />
                      <Text style={styles.renameText}>{b.nickname ? 'Rename' : 'Add nickname'}</Text>
                    </Pressable>
                    <View style={styles.actionDot} />
                    <Pressable
                      onPress={() => handleDisconnect(b)}
                      hitSlop={6}
                      style={styles.action}
                      accessibilityRole="button"
                      accessibilityLabel={`Disconnect ${connectionName(b)}`}
                    >
                      <Text style={styles.disconnectText}>Disconnect</Text>
                    </Pressable>
                  </View>
                </View>
              ))}
            </ListGroup>
          </Reveal>
        ) : (
          <EmptyState
            icon="link-outline"
            title="No brokerages connected"
            message="Connect an account so approved orders have somewhere to go."
          />
        )}

        {unconnectedSlugs.length > 0 && (
          <Reveal delay={100}>
            <SectionLabel>Connect</SectionLabel>
            <ListGroup>
              {unconnectedSlugs.map((slug) => (
                <ListRow
                  key={slug}
                  leading={<BrokerLogo slug={slug} size={32} />}
                  title={connectTitle(slug)}
                  subtitle={
                    slug === 'fidelity' || slug === 'robinhood' ? `Your sign-in stays locked to ${thisDevice}` : undefined
                  }
                  onPress={() => handleConnect(slug)}
                />
              ))}
            </ListGroup>
          </Reveal>
        )}
      </Screen>
      <RenameSheet connection={renaming} onClose={() => setRenaming(null)} onSave={handleRename} />
      {loading && <LoadingOverlay />}
      {toast && <Toast message={toast.message} variant={toast.variant} visible onHide={() => setToast(null)} />}
    </>
  );
}

const SUGGESTIONS = ['Roth IRA', 'Traditional IRA', 'Taxable', 'Joint', 'Kids'];

/** Give an account a nickname of the user's own; it shows everywhere the account is named. */
function RenameSheet({
  connection,
  onClose,
  onSave,
}: {
  connection: BrokerageConnection | null;
  onClose: () => void;
  onSave: (connection: BrokerageConnection, nickname: string | null) => Promise<void>;
}) {
  const [text, setText] = useState('');
  const [saving, setSaving] = useState(false);
  const [shownFor, setShownFor] = useState<number | null>(null);

  // Start from the current nickname each time the sheet opens for an account.
  if (connection && shownFor !== connection.id) {
    setShownFor(connection.id);
    setText(connection.nickname ?? '');
  }
  if (!connection && shownFor !== null) setShownFor(null);

  const clean = text.replace(/\s+/g, ' ').trim();
  const unchanged = clean === (connection?.nickname ?? '');
  const original = connection
    ? [connection.brokerage_name ?? brokerDisplayName(connection.brokerage_slug), connection.account_name,
       connection.account_number_masked].filter(Boolean).join(' · ')
    : '';

  async function save(value: string | null) {
    if (!connection) return;
    setSaving(true);
    try {
      await onSave(connection, value);
    } finally {
      setSaving(false);
    }
  }

  return (
    <BottomSheet open={connection != null} onClose={onClose}>
      <SheetHeader
        icon="pencil"
        leading={<BrokerLogo slug={connection?.brokerage_slug} size={40} />}
        tone={colors.accent}
        toneBg={colors.accentSoft}
        title="Account nickname"
        subtitle={original}
        onClose={onClose}
      />
      <View style={styles.renameBody}>
        <TextField
          label="Nickname"
          value={text}
          onChangeText={(t) => setText(t.slice(0, NICKNAME_MAX))}
          placeholder={original || 'e.g. Roth IRA'}
          maxLength={NICKNAME_MAX}
          autoFocus
          autoCapitalize="words"
          returnKeyType="done"
          onSubmitEditing={() => !unchanged && !saving && save(clean || null)}
          hint={`Only you see it. ${clean.length}/${NICKNAME_MAX}`}
        />
        <View style={styles.chips}>
          {SUGGESTIONS.map((sug) => {
            const on = clean === sug;
            return (
              <Pressable
                key={sug}
                onPress={() => {
                  haptic.select();
                  setText(sug);
                }}
                style={[styles.chip, on && styles.chipOn]}
                accessibilityRole="button"
                accessibilityState={{ selected: on }}
              >
                <Text style={[styles.chipText, on && styles.chipTextOn]}>{sug}</Text>
              </Pressable>
            );
          })}
        </View>
      </View>
      <PrimaryButton
        title="Save"
        onPress={() => save(clean || null)}
        disabled={unchanged}
        loading={saving}
        style={{ marginTop: spacing.lg }}
      />
      {connection?.nickname ? (
        <PrimaryButton
          title="Remove nickname"
          variant="ghost"
          onPress={() => save(null)}
          disabled={saving}
          style={{ marginTop: spacing.xs }}
        />
      ) : null}
    </BottomSheet>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm + 4, paddingHorizontal: spacing.md, paddingTop: 14 },
  icon: {
    width: 32,
    height: 32,
    borderRadius: 10,
    backgroundColor: colors.surfaceRaised,
    alignItems: 'center',
    justifyContent: 'center',
  },
  name: { ...typography.body, color: colors.textPrimary },
  sub: { ...typography.caption, color: colors.textMuted, marginTop: 2 },
  readOnly: { paddingLeft: 68, paddingRight: spacing.md, paddingTop: spacing.sm, gap: 6 },
  readOnlyText: { ...typography.caption, color: colors.textMuted, lineHeight: 18 },
  actions: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm + 2,
    paddingLeft: 68,
    paddingTop: spacing.sm,
    paddingBottom: 14,
  },
  action: { flexDirection: 'row', alignItems: 'center', gap: 5, paddingVertical: 2 },
  actionDot: { width: 3, height: 3, borderRadius: 2, backgroundColor: colors.textFaint },
  renameText: { ...typography.caption, color: colors.accent, fontWeight: '600' },
  disconnectText: { ...typography.caption, color: colors.danger, fontWeight: '600' },
  renameBody: { marginTop: spacing.lg },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm, marginTop: spacing.md },
  chip: {
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: radius.pill,
    backgroundColor: colors.surfaceRaised,
    borderWidth: 1,
    borderColor: colors.border,
  },
  chipOn: { borderColor: colors.accent, backgroundColor: colors.accentSoft },
  chipText: { ...typography.caption, color: colors.textSecondary, fontWeight: '600' },
  chipTextOn: { color: colors.accent },
});
