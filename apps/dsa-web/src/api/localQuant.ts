import apiClient from './index';
import { toCamelCase } from './utils';
import type { AlphaSiftCandidate, AlphaSiftStrategy } from './alphasift';

const LOCAL_QUANT_SCREEN_TIMEOUT_MS = 180000;

export type LocalQuantStrategiesResponse = {
  enabled: boolean;
  strategies: AlphaSiftStrategy[];
  strategyCount: number;
};

export type LocalQuantScreenResponse = {
  enabled: boolean;
  candidates: AlphaSiftCandidate[];
  candidateCount: number;
  strategy: string;
  market: string;
  tradeDate: string;
  snapshotCount?: number;
  afterFilterCount?: number;
  warnings?: string[];
  sourceErrors?: string[];
};

export const localQuantApi = {
  async getStrategies(): Promise<LocalQuantStrategiesResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/local-quant/strategies');
    return toCamelCase<LocalQuantStrategiesResponse>(response.data);
  },

  async screen(payload: {
    tradeDate: string;
    strategy: string;
    maxResults: number;
    stockPool?: string[];
    lookbackDays?: number;
  }): Promise<LocalQuantScreenResponse> {
    const response = await apiClient.post<Record<string, unknown>>(
      '/api/v1/local-quant/screen',
      {
        trade_date: payload.tradeDate,
        strategy: payload.strategy,
        max_results: payload.maxResults,
        stock_pool: payload.stockPool,
        lookback_days: payload.lookbackDays ?? 120,
      },
      { timeout: LOCAL_QUANT_SCREEN_TIMEOUT_MS },
    );
    return toCamelCase<LocalQuantScreenResponse>(response.data);
  },
};
