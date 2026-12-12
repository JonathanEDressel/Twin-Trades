import type * as React from 'react';
import { NavLink, Outlet } from 'react-router';
import {
  Activity,
  ArrowLeftRight,
  Briefcase,
  CreditCard,
  FileWarning,
  Gauge,
  Landmark,
  LogOut,
  RefreshCcw,
  ScrollText,
  Server,
  Settings,
  Users,
} from 'lucide-react';
import { useAuth } from '@/auth/AuthProvider';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Dialog } from '@/components/ui/dialog';
import { cn } from '@/lib/utils';
import { APP_ENV } from '@/config';
import { ROLE_LABELS } from '@/lib/format';

type NavItem = { to: string; label: string; icon: React.ComponentType<{ className?: string }>; end?: boolean };

const NAV: { group: string; items: NavItem[] }[] = [
  { group: 'Overview', items: [{ to: '/', label: 'Dashboard', icon: Gauge, end: true }] },
  {
    group: 'Manage',
    items: [
      { to: '/users', label: 'Users', icon: Users },
      { to: '/portfolios', label: 'Portfolios', icon: Briefcase },
      { to: '/trackers', label: 'Trackers', icon: Landmark },
    ],
  },
  {
    group: 'Operations',
    items: [
      { to: '/trades', label: 'Trades', icon: ArrowLeftRight },
      { to: '/rebalances', label: 'Rebalances', icon: RefreshCcw },
      { to: '/brokerages', label: 'Brokerages', icon: Activity },
      { to: '/subscriptions', label: 'Subscriptions', icon: CreditCard },
    ],
  },
  {
    group: 'System',
    items: [
      { to: '/system', label: 'System health', icon: Server },
      { to: '/settings', label: 'Settings', icon: Settings },
      { to: '/changelog', label: 'Change log', icon: ScrollText },
      { to: '/logs', label: 'Error logs', icon: FileWarning },
    ],
  },
];

export function AppLayout() {
  const { user, signOut, idleWarning, stayActive } = useAuth();
  return (
    <div className="flex h-full">
      <aside className="flex w-60 shrink-0 flex-col border-r bg-sidebar">
        <div className="flex items-center gap-2 px-5 py-4">
          <span className="font-semibold">Twin Trades</span>
          <Badge variant="secondary">Admin</Badge>
          {APP_ENV !== 'production' ? <Badge variant="warning">{APP_ENV}</Badge> : null}
        </div>
        <nav aria-label="Main" className="flex-1 overflow-y-auto px-3 pb-4">
          {NAV.map((section) => (
            <div key={section.group} className="mt-3">
              <p className="px-2 pb-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">{section.group}</p>
              <ul className="grid gap-0.5">
                {section.items.map(({ to, label, icon: Icon, end }) => (
                  <li key={to}>
                    <NavLink
                      to={to}
                      end={end}
                      className={({ isActive }) =>
                        cn(
                          'flex items-center gap-2.5 rounded-md px-2 py-1.5 text-sm hover:bg-muted',
                          isActive && 'bg-muted font-medium text-primary',
                        )
                      }
                    >
                      <Icon className="h-4 w-4" />
                      {label}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
        <div className="border-t p-3">
          <div className="mb-2 px-2 text-sm">
            <p className="truncate font-medium">{user?.username}</p>
            <p className="text-xs text-muted-foreground">{ROLE_LABELS[user?.role ?? 'user']}</p>
          </div>
          <Button variant="ghost" className="w-full justify-start" onClick={() => void signOut()}>
            <LogOut className="h-4 w-4" />
            Sign out
          </Button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-7xl p-8">
          <Outlet />
        </div>
      </main>
      <Dialog
        open={idleWarning}
        onClose={stayActive}
        title="Still there?"
        description="You'll be signed out in about a minute because of inactivity."
        footer={
          <>
            <Button variant="outline" onClick={() => void signOut()}>
              Sign out now
            </Button>
            <Button onClick={stayActive}>Stay signed in</Button>
          </>
        }
      />
    </div>
  );
}

export function PageHeader({ title, description, actions }: {
  title: string;
  description?: React.ReactNode;
  actions?: React.ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {description ? <p className="mt-1 text-sm text-muted-foreground">{description}</p> : null}
      </div>
      {actions ? <div className="flex gap-2">{actions}</div> : null}
    </div>
  );
}
