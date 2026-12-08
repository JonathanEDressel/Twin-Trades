import { Tabs } from 'expo-router';
import { TabBar, TABS } from '@/components/ui/TabBar';
import { colors } from '@/helpers/designTokens';

export default function TabLayout() {
  return (
    <Tabs
      tabBar={(props) => <TabBar {...props} />}
      screenOptions={{
        headerShown: false,
        sceneStyle: { backgroundColor: colors.background },
        animation: 'fade',
      }}
    >
      <Tabs.Screen name="index" options={{ title: TABS.index.label }} />
      <Tabs.Screen name="marketplace" options={{ title: TABS.marketplace.label }} />
      <Tabs.Screen name="trades" options={{ title: TABS.trades.label }} />
      <Tabs.Screen name="settings" options={{ title: TABS.settings.label }} />
    </Tabs>
  );
}
