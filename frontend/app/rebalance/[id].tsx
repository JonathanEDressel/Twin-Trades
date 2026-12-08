import { Redirect, useLocalSearchParams } from 'expo-router';

/**
 * twintrades://rebalance/{id} (from push notifications and emails). Opens the
 * dashboard, which shows that rebalance's review sheet. Only a numeric id is
 * passed on; nothing is approved from a link.
 */
export default function RebalanceLink() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const valid = typeof id === 'string' && /^\d{1,12}$/.test(id);
  return (
    <Redirect href={valid ? { pathname: '/(app)/(tabs)', params: { rebalance: id } } : '/(app)/(tabs)'} />
  );
}
