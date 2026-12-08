/** Hypothetical: what following a portfolio would have done, against SPY. Always show `label`. */
export interface PortfolioPerformance {
  portfolio_id: number;
  /** source_data: simulated from filings; holdings_history: from this portfolio's recorded changes. */
  basis: 'source_data' | 'holdings_history';
  start: string;
  end: string;
  full_period: boolean;
  return_pct: string;
  benchmark: string;
  benchmark_pct: string | null;
  coverage: string;
  reliable: boolean;
  rebalances: number;
  /** Weekly points of $100 followed from `start`, and $100 in the benchmark. */
  series: { day: string; value: number; benchmark: number | null }[];
  computed_at: string;
  label: string;
}
