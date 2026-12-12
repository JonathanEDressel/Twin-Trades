import { BrokerageConnection } from '@/models/Brokerage';

const NAMES: Record<string, string> = {
  robinhood: 'Robinhood',
  fidelity: 'Fidelity',
  schwab: 'Charles Schwab',
  webull: 'Webull',
  alpaca: 'Alpaca',
  simulated: 'Simulated',
};

/** The brokerage's display name from its slug. */
export function brokerDisplayName(slug: string | null | undefined): string {
  if (!slug) return 'Brokerage';
  return NAMES[slug] ?? slug.charAt(0).toUpperCase() + slug.slice(1);
}

/** What the user calls the account: their nickname, else the broker's name and last 4. */
export function connectionTitle(c: BrokerageConnection): string {
  if (c.nickname) return c.nickname;
  const name = c.brokerage_name ?? brokerDisplayName(c.brokerage_slug);
  return c.account_number_masked ? `${name} ${c.account_number_masked}` : name;
}

/** The second line: the broker's own description (shown under a nickname, or the account type). */
export function connectionDetail(c: BrokerageConnection): string | null {
  const name = c.brokerage_name ?? brokerDisplayName(c.brokerage_slug);
  if (c.nickname) {
    return [name, c.account_name, c.account_number_masked].filter(Boolean).join(' · ');
  }
  return c.account_name ?? null;
}
