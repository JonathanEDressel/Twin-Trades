import React from 'react';
import { router } from 'expo-router';
import { useAuthStore } from '@/stores/authStore';
import { Screen, SectionLabel } from '@/components/ui/Screen';
import { ListGroup, ListRow } from '@/components/ui/ListRow';
import { Reveal } from '@/components/ui/Reveal';

export default function ProfileScreen() {
  const { user } = useAuthStore();

  return (
    <Screen title="Profile">
      <Reveal delay={40}>
        <ListGroup>
          <ListRow icon="mail-outline" title="Email" subtitle={user?.email ?? ''} />
          <ListRow icon="at-outline" title="Username" subtitle={`@${user?.username ?? ''}`} />
          {user?.display_name ? <ListRow icon="person-outline" title="Display name" subtitle={user.display_name} /> : null}
        </ListGroup>
      </Reveal>
      <Reveal delay={90}>
        <SectionLabel>Sign-in</SectionLabel>
        <ListGroup>
          <ListRow icon="key-outline" title="Change password" onPress={() => router.push('/change-password')} />
        </ListGroup>
      </Reveal>
    </Screen>
  );
}
