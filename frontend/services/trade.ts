import apiClient from '@/services/api/client';
import { endpoints } from '@/services/api/endpoints';
import { TradeHistoryResponse } from '@/models/Trade';
import {
  PreviewRequest,
  TradePreview,
  TradeReceipt,
  TradingSettings,
  TradingSettingsUpdate,
} from '@/models/TradeBatch';

export async function fetchTradeHistory(
  page = 1,
  pageSize = 20
): Promise<TradeHistoryResponse> {
  const { data } = await apiClient.get<TradeHistoryResponse>(
    endpoints.tradeHistory(page, pageSize)
  );
  return data;
}

/** Plans the orders and runs the checks. Places nothing. */
export async function previewTrades(request: PreviewRequest): Promise<TradePreview> {
  const { data } = await apiClient.post<TradePreview>(endpoints.tradePreview(), request);
  return data;
}

/**
 * The swipe. Places exactly the previewed orders. The server asks for a step-up
 * token; the API client prompts for the password and replays the request.
 */
export async function confirmTrades(
  batchToken: string,
  direct?: { deviceKey: string; code?: string },
): Promise<TradeReceipt> {
  const body: Record<string, unknown> = { batch_token: batchToken, acknowledged: true };
  if (direct?.code) body.direct_code = direct.code;
  const { data } = await apiClient.post<TradeReceipt>(endpoints.tradeConfirm(), body, {
    // Placing orders can take a while across several accounts (and a broker sign-in).
    timeout: direct ? 120000 : 60000,
    // Only for accounts that trade while the user is present (Fidelity); never stored.
    headers: direct ? { 'X-Device-Key': direct.deviceKey } : undefined,
  });
  return data;
}

export async function fetchTradeReceipt(batchId: number): Promise<TradeReceipt> {
  const { data } = await apiClient.get<TradeReceipt>(endpoints.tradeBatch(batchId));
  return data;
}

export async function fetchTradingSettings(): Promise<TradingSettings> {
  const { data } = await apiClient.get<TradingSettings>(endpoints.tradingSettings());
  return data;
}

export async function updateTradingSettings(update: TradingSettingsUpdate): Promise<TradingSettings> {
  const { data } = await apiClient.put<TradingSettings>(endpoints.tradingSettings(), update);
  return data;
}
