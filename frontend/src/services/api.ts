import axios from 'axios';

const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

export const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

function downloadFile(url: string): void {
  const link = document.createElement('a');
  link.href = url;
  link.rel = 'noopener';
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
}

export interface AccountInfo {
  account_id: string;
  account_key: string;
  account_name: string;
  total_fund: number;
  available_fund: number;
}

export interface AccountsListResponse {
  accounts: AccountInfo[];
}

export interface AvailableFundResponse {
  account_id: string;
  account_name: string;
  total_fund: number;
  available_fund: number;
  open_orders_commitment: number;
  actual_available_fund: number;
}

export const fundService = {
  getAccounts: async (): Promise<AccountsListResponse> => {
    const response = await api.get<AccountsListResponse>('/api/fund/accounts');
    return response.data;
  },

  getAvailableFund: async (accountId?: string): Promise<AvailableFundResponse> => {
    const params = accountId ? { account_id: accountId } : {};
    const response = await api.get<AvailableFundResponse>('/api/fund/available', { params });
    return response.data;
  },
};

export interface SearchResultItem {
  symbol: string;
  description: string;
  identifier: number | null;
  asset_type: string;
  exchange: string;
}

export interface SearchResponse {
  results: SearchResultItem[];
  total: number;
}

export interface WorkflowIndicatorInfo {
  name: string;
  unit_time: string;
  value?: number;
  zone_value?: number;
  current_value?: number | null;
}

export interface WorkflowCloseInfo {
  direction: string;
  unit_time: string;
  value?: number;
}

export interface WorkflowConditionInfo {
  indicator: WorkflowIndicatorInfo;
  close: WorkflowCloseInfo;
  element?: string;
}

export interface WorkflowTriggerInfo {
  unit_time: string;
  signal: string;
  location: string;
  order_direction: string;
  quantity: number;
}

export interface WorkflowInfo {
  name: string;
  index: string;
  cfd: string;
  enabled: boolean;
  dry_run: boolean;
  end_date?: string;
  is_us: boolean;
  conditions: WorkflowConditionInfo[];
  trigger: WorkflowTriggerInfo;
}

export interface AssetWorkflowsResponse {
  asset_symbol: string;
  total: number;
  workflows: WorkflowInfo[];
}

// Workflow Management Interfaces
export interface WorkflowListItem {
  id: string;
  name: string;
  index: string;
  cfd: string;
  enable: boolean;
  dry_run: boolean;
  is_us: boolean;
  end_date: string | null;
  primary_indicator: string | null;
  primary_unit_time: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowListResponse {
  workflows: WorkflowListItem[];
  total: number;
  page: number;
  per_page: number;
  total_pages: number;
}

export interface IndicatorDetail {
  name: string;
  ut: string;
  value: number | null;
  zone_value: number | null;
  x1_date?: string | null;
  x1_price?: number | null;
  x2_date?: string | null;
  x2_price?: number | null;
}

export interface CloseDetail {
  direction: string;
  ut: string;
  spread: number;
}

export interface ConditionDetail {
  indicator: IndicatorDetail;
  close: CloseDetail;
  element: string | null;
}

export interface TriggerDetail {
  ut: string;
  signal: string;
  location: string;
  order_direction: string;
  quantity: number;
}

export interface WorkflowDetail {
  id: string;
  name: string;
  index: string;
  cfd: string;
  enable: boolean;
  dry_run: boolean;
  is_us: boolean;
  end_date: string | null;
  conditions: ConditionDetail[];
  trigger: TriggerDetail;
  tradingview_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface OrderHistoryItem {
  id: string;
  workflow_id: string;
  placed_at: number;
  order_code: string;
  order_price: number;
  order_quantity: number;
  order_direction: string;
}

export interface AllWorkflowOrderItem {
  id: string;
  workflow_id: string;
  workflow_name: string;
  placed_at: number;
  order_code: string;
  order_price: number;
  order_quantity: number;
  order_direction: string;
}

export interface AllWorkflowOrdersResponse {
  orders: AllWorkflowOrderItem[];
  total_count: number;
  limit: number;
}

export interface PointInput {
  date: string;
  price: number;
}

export interface WorkflowIndicatorInput {
  name: string;
  ut: string;
  value: number | null;
  zone_value: number | null;
  x1?: PointInput;
  x2?: PointInput;
}

export interface WorkflowCloseInput {
  direction: string;
  ut: string;
  spread: number;
}

export interface WorkflowConditionInput {
  indicator: WorkflowIndicatorInput;
  close: WorkflowCloseInput;
  element: string | null;
}

export interface WorkflowTriggerInput {
  ut: string;
  location: string;
  order_direction: string;
  quantity: number;
}

export interface WorkflowCreateRequest {
  name: string;
  index: string;
  cfd: string;
  enable: boolean;
  dry_run: boolean;
  is_us: boolean;
  end_date: string | null;
  conditions: WorkflowConditionInput[];
  trigger: WorkflowTriggerInput;
}

export interface OrderHistoryResponse {
  workflow_id: string;
  orders: OrderHistoryItem[];
  total_count: number;
  limit: number;
}

export const searchService = {
  search: async (
    keyword: string,
    assetType?: string
  ): Promise<SearchResponse> => {
    const params: Record<string, string> = { keyword };
    if (assetType) {
      params.asset_type = assetType;
    }
    const response = await api.get<SearchResponse>('/api/search', { params });
    return response.data;
  },
};

export const workflowService = {
  getAssetWorkflows: async (
    code: string,
    countryCode: string = 'xpar',
    forceFromDisk: boolean = false
  ): Promise<AssetWorkflowsResponse> => {
    const params: Record<string, string | boolean> = {
      code,
      country_code: countryCode,
      force_from_disk: forceFromDisk,
    };
    const response = await api.get<AssetWorkflowsResponse>(
      '/api/workflow/asset',
      { params }
    );
    return response.data;
  },

  listWorkflows: async (): Promise<WorkflowListResponse> => {
    const response = await api.get<WorkflowListResponse>('/api/workflow/workflows');
    return response.data;
  },

  getWorkflowDetail: async (id: string): Promise<WorkflowDetail> => {
    const response = await api.get<WorkflowDetail>(`/api/workflow/workflows/${id}`);
    return response.data;
  },

  getWorkflowOrderHistory: async (
    workflowId: string,
    limit: number = 20
  ): Promise<OrderHistoryResponse> => {
    const params: Record<string, number> = { limit };
    const response = await api.get<OrderHistoryResponse>(
      `/api/workflow/workflows/${workflowId}/orders`,
      { params }
    );
    return response.data;
  },

  getAllOrders: async (limit: number = 100): Promise<AllWorkflowOrdersResponse> => {
    const params: Record<string, number> = { limit };
    const response = await api.get<AllWorkflowOrdersResponse>('/api/workflow/orders', { params });
    return response.data;
  },

  createWorkflow: async (data: WorkflowCreateRequest): Promise<WorkflowDetail> => {
    const response = await api.post<WorkflowDetail>('/api/workflow/workflows', data);
    return response.data;
  },

  updateWorkflow: async (id: string, data: WorkflowCreateRequest): Promise<WorkflowDetail> => {
    const response = await api.put<WorkflowDetail>(`/api/workflow/workflows/${id}`, data);
    return response.data;
  },

  deleteWorkflow: async (id: string): Promise<void> => {
    await api.delete(`/api/workflow/workflows/${id}`);
  },

  getIndicatorTypes: async (): Promise<{ value: string; label: string }[]> => {
    const response = await api.get<{ value: string; label: string }[]>('/api/workflow/indicator-types');
    return response.data;
  },
};

export interface MovingAverageInfo {
  period: number;
  value: number;
  is_above: boolean;
  unit_time: string;
}

export interface AssetIndicatorsResponse {
  asset_symbol: string;
  description: string;
  current_price: number;
  variation_pct: number;
  currency: string;
  unit_time: string;
  moving_averages: MovingAverageInfo[];
  tradingview_url?: string;
}

export const indicatorService = {
  getAssetIndicators: async (
    code: string,
    countryCode: string = 'xpar',
    unitTime: string = 'daily',
    exchange: string = 'saxo'
  ): Promise<AssetIndicatorsResponse> => {
    const params: Record<string, string> = {
      country_code: countryCode,
      unit_time: unitTime,
      exchange: exchange,
    };
    const response = await api.get<AssetIndicatorsResponse>(
      `/api/indicator/asset/${code}`,
      { params }
    );
    return response.data;
  },
};

export interface WatchlistItem {
  id: string;
  asset_symbol: string;
  description: string;
  country_code: string;
  current_price: number;
  variation_pct: number;
  currency: string;
  added_at: string;
  labels: string[];
  tradingview_url?: string;
  exchange: string;
}

export interface WatchlistResponse {
  items: WatchlistItem[];
  total: number;
}

export interface AddToWatchlistRequest {
  asset_id: string;
  asset_symbol: string;
  description: string;
  country_code: string;
  labels?: string[];
  exchange?: string;
}

export interface AddToWatchlistResponse {
  message: string;
  asset_id: string;
  asset_symbol: string;
}

export interface RemoveFromWatchlistResponse {
  message: string;
  asset_id: string;
}

export interface CheckWatchlistResponse {
  in_watchlist: boolean;
  asset_id: string;
  labels: string[];
}

export interface UpdateLabelsRequest {
  labels: string[];
}

export interface UpdateLabelsResponse {
  message: string;
  asset_id: string;
  labels: string[];
}

export const watchlistService = {
  getWatchlist: async (): Promise<WatchlistResponse> => {
    const response = await api.get<WatchlistResponse>('/api/watchlist');
    return response.data;
  },

  getAllWatchlist: async (): Promise<WatchlistResponse> => {
    const response = await api.get<WatchlistResponse>('/api/watchlist/all');
    return response.data;
  },

  getLongTermPositions: async (): Promise<WatchlistResponse> => {
    const response = await api.get<WatchlistResponse>('/api/watchlist/long-term');
    return response.data;
  },

  addToWatchlist: async (
    request: AddToWatchlistRequest
  ): Promise<AddToWatchlistResponse> => {
    const response = await api.post<AddToWatchlistResponse>(
      '/api/watchlist',
      request
    );
    return response.data;
  },

  removeFromWatchlist: async (
    assetId: string
  ): Promise<RemoveFromWatchlistResponse> => {
    const response = await api.delete<RemoveFromWatchlistResponse>(
      `/api/watchlist/${assetId}`
    );
    return response.data;
  },

  checkWatchlist: async (assetId: string): Promise<CheckWatchlistResponse> => {
    const response = await api.get<CheckWatchlistResponse>(
      `/api/watchlist/check/${assetId}`
    );
    return response.data;
  },

  updateLabels: async (
    assetId: string,
    labels: string[]
  ): Promise<UpdateLabelsResponse> => {
    const response = await api.patch<UpdateLabelsResponse>(
      `/api/watchlist/${assetId}/labels`,
      { labels }
    );
    return response.data;
  },
};

export const indexesService = {
  getIndexes: async (): Promise<WatchlistResponse> => {
    const response = await api.get<WatchlistResponse>('/api/indexes');
    return response.data;
  },
};

export type BreakEvenStatus = 'protected' | 'eligible' | 'not_eligible';

export interface DerivativePosition {
  net_position_id: string;
  symbol: string;
  description: string;
  exchange: string;
  asset_type: string;
  direction: 'Buy' | 'Sell';
  amount: number;
  average_open_price: number;
  current_price: number;
  pnl_points: number;
  pnl_account_currency: number;
  decimals: number;
  stop_prices: number[];
  break_even_price: number;
  status: BreakEvenStatus;
  status_reason: string | null;
  creates_standalone_stop: boolean;
}

export interface DerivativePositionsResponse {
  account_id: string;
  account_name: string;
  currency: string;
  break_even_offset_points: number;
  total_pnl: number;
  positions: DerivativePosition[];
  updated_at: string;
}

export interface StopChange {
  order_id: string;
  previous_price: number | null;
  new_price: number;
}

export interface BreakEvenResult {
  net_position_id: string;
  break_even_price: number;
  stop: StopChange;
  standalone_stop_created: boolean;
}

export const positionsService = {
  getDerivativePositions: async (): Promise<DerivativePositionsResponse> => {
    const response = await api.get<DerivativePositionsResponse>('/api/positions/derivatives');
    return response.data;
  },
  moveToBreakEven: async (netPositionId: string): Promise<BreakEvenResult> => {
    const response = await api.post<BreakEvenResult>(
      `/api/positions/derivatives/${encodeURIComponent(netPositionId)}/break-even`,
    );
    return response.data;
  },
};

export interface ReportOrder {
  code: string;
  name: string;
  date: string;
  direction: string;
  quantity: number;
  price: number;
  price_eur: number | null;
  total: number;
  total_eur: number;
  currency: string;
  asset_type: string;
  underlying_price: number | null;
}

export interface ReportListResponse {
  orders: ReportOrder[];
  total_count: number;
  from_date: string;
  to_date: string | null;
}

export interface ReportSummary {
  total_orders: number;
  total_volume_eur: number;
  total_fees_eur: number;
  buy_orders: number;
  buy_volume_eur: number;
  sell_orders: number;
  sell_volume_eur: number;
}

export interface CreateGSheetOrderRequest {
  account_id: string;
  from_date: string;
  order_index: number;
  stop?: number;
  objective?: number;
  strategy?: string;
  signal?: string;
  comment?: string;
  long_term?: boolean;
  long_term_comment?: string;
}

export interface UpdateGSheetOrderRequest {
  account_id: string;
  from_date: string;
  order_index: number;
  line_number: number;
  close: boolean;
  stopped: boolean;
  be_stopped: boolean;
  stop?: number;
  objective?: number;
  strategy?: string;
  signal?: string;
  comment?: string;
}

export const reportService = {
  getOrders: async (
    accountId: string,
    fromDate: string,
    toDate?: string
  ): Promise<ReportListResponse> => {
    const params: Record<string, string> = {
      account_id: accountId,
      from_date: fromDate,
    };
    if (toDate) {
      params.to_date = toDate;
    }
    const response = await api.get<ReportListResponse>('/api/report/orders', { params });
    return response.data;
  },

  getSummary: async (
    accountId: string,
    fromDate: string,
    toDate?: string
  ): Promise<ReportSummary> => {
    const params: Record<string, string> = {
      account_id: accountId,
      from_date: fromDate,
    };
    if (toDate) {
      params.to_date = toDate;
    }
    const response = await api.get<ReportSummary>('/api/report/summary', { params });
    return response.data;
  },

  createGSheetOrder: async (
    request: CreateGSheetOrderRequest
  ): Promise<{ status: string; message: string }> => {
    const response = await api.post('/api/report/gsheet/create', request);
    return response.data;
  },

  updateGSheetOrder: async (
    request: UpdateGSheetOrderRequest
  ): Promise<{ status: string; message: string }> => {
    const response = await api.post('/api/report/gsheet/update', request);
    return response.data;
  },
};

export interface EnumOption {
  value: string;
  label: string;
}

export interface ReportConfig {
  strategies: EnumOption[];
  signals: EnumOption[];
}

export const reportConfigService = {
  getConfig: async (): Promise<ReportConfig> => {
    const response = await api.get<ReportConfig>('/api/report/config');
    return response.data;
  },
};

export interface SetTradingViewLinkResponse {
  message: string;
  asset_id: string;
  tradingview_url: string;
}

export const tradingViewService = {
  setTradingViewLink: async (
    assetId: string,
    tradingviewUrl: string
  ): Promise<SetTradingViewLinkResponse> => {
    const response = await api.put<SetTradingViewLinkResponse>(
      `/api/asset-details/${assetId}/tradingview`,
      { tradingview_url: tradingviewUrl }
    );
    return response.data;
  },
};

export interface OrderRequest {
  code: string;
  price: number;
  quantity: number;
  order_type: string;
  direction: string;
  country_code?: string;
  stop?: number;
  objective?: number;
  strategy?: string;
  signal?: string;
  comment?: string;
  account_key?: string;
}

export interface OcoOrderRequest {
  code: string;
  quantity: number;
  limit_price: number;
  limit_direction: string;
  stop_price: number;
  stop_direction: string;
  country_code?: string;
  stop?: number;
  objective?: number;
  strategy?: string;
  signal?: string;
  comment?: string;
  account_key?: string;
}

export interface StopLimitOrderRequest {
  code: string;
  quantity: number;
  limit_price: number;
  stop_price: number;
  country_code?: string;
  stop?: number;
  objective?: number;
  strategy?: string;
  signal?: string;
  comment?: string;
  account_key?: string;
}

export interface OrderResponse {
  success: boolean;
  message: string;
  order_id?: string;
  details?: Record<string, unknown>;
}

export const orderService = {
  createOrder: async (request: OrderRequest): Promise<OrderResponse> => {
    const response = await api.post<OrderResponse>('/api/orders', request);
    return response.data;
  },

  createOcoOrder: async (request: OcoOrderRequest): Promise<OrderResponse> => {
    const response = await api.post<OrderResponse>('/api/orders/oco', request);
    return response.data;
  },

  createStopLimitOrder: async (
    request: StopLimitOrderRequest
  ): Promise<OrderResponse> => {
    const response = await api.post<OrderResponse>(
      '/api/orders/stop-limit',
      request
    );
    return response.data;
  },
};

export interface HomepageItem {
  id: string;
  asset_symbol: string;
  description: string;
  current_price: number;
  variation_pct: number;
  currency: string;
  tradingview_url?: string;
  exchange: string;
  ma50_value: number;
  is_above_ma50: boolean;
}

export interface HomepageResponse {
  items: HomepageItem[];
  total: number;
}

export const homepageService = {
  getHomepageAssets: async (): Promise<HomepageResponse> => {
    const response = await api.get<HomepageResponse>('/api/homepage');
    return response.data;
  },
};

export interface AlertItem {
  id: string;
  alert_type: string;
  asset_code: string;
  asset_description: string;
  exchange: string;
  country_code: string | null;
  date: string;
  data: Record<string, unknown>;
  age_hours: number;
  tradingview_url?: string;
}

export interface AlertsResponse {
  alerts: AlertItem[];
  total_count: number;
  available_filters: {
    asset_codes: string[];
    alert_types: string[];
    country_codes: string[];
  };
}

export interface RunAlertsResponse {
  status: 'success' | 'no_alerts' | 'error';
  alerts_detected: number;
  alerts: AlertItem[];
  execution_time_ms: number;
  message: string;
  next_allowed_at: string;
}

export const alertService = {
  getAll: async (params?: {
    asset_code?: string;
    alert_type?: string;
    country_code?: string;
  }): Promise<AlertsResponse> => {
    const response = await api.get<AlertsResponse>('/api/alerts', { params });
    return response.data;
  },

  run: async (params: {
    asset_code: string;
    country_code: string | null;
    exchange: string;
  }): Promise<RunAlertsResponse> => {
    const response = await api.post<RunAlertsResponse>(
      '/api/alerts/run',
      params,
      { timeout: 60000 }
    );
    return response.data;
  },
};

export interface AssetDetailResponse {
  asset_id: string;
  tradingview_url?: string;
  updated_at?: string;
  is_excluded?: boolean;
}

export interface AssetListResponse {
  assets: AssetDetailResponse[];
  count: number;
  excluded_count?: number;
  active_count?: number;
}

export const assetDetailsService = {
  getAllAssets: async (): Promise<AssetListResponse> => {
    const response = await api.get<AssetListResponse>('/api/asset-details');
    return response.data;
  },

  getExcludedAssets: async (): Promise<AssetListResponse> => {
    const response = await api.get<AssetListResponse>('/api/asset-details/excluded/list');
    return response.data;
  },

  updateExclusion: async (
    assetId: string,
    isExcluded: boolean
  ): Promise<AssetDetailResponse> => {
    const response = await api.put<AssetDetailResponse>(
      `/api/asset-details/${assetId}/exclusion`,
      { is_excluded: isExcluded }
    );
    return response.data;
  },

  getAssetDetails: async (assetId: string): Promise<AssetDetailResponse> => {
    const response = await api.get<AssetDetailResponse>(`/api/asset-details/${assetId}`);
    return response.data;
  },
};

export interface TradeRepublicTransaction {
  datetime: string;
  date: string;
  account_type: string;
  category: string;
  type: string;
  asset_class: string | null;
  name: string | null;
  symbol: string | null;
  shares: number | null;
  price: number | null;
  amount: number;
  fee: number | null;
  tax: number | null;
  currency: string;
  original_amount: number | null;
  original_currency: string | null;
  fx_rate: number | null;
  description: string | null;
  transaction_id: string;
  counterparty_name: string | null;
  counterparty_iban: string | null;
  payment_reference: string | null;
  mcc_code: string | null;
}

export interface TradeRepublicParseError {
  row_number: number;
  raw_line: string;
  reason: string;
}

export interface UploadTradeRepublicResponse {
  transactions: TradeRepublicTransaction[];
  errors: TradeRepublicParseError[];
  total_rows: number;
}

export interface ExportTradeRepublicRequest {
  transactions: TradeRepublicTransaction[];
}

export interface ExportTradeRepublicResponse {
  status: string;
  exported_count: number;
}

export const tradeRepublicService = {
  upload: async (file: File): Promise<UploadTradeRepublicResponse> => {
    const formData = new FormData();
    formData.append('file', file);
    const response = await api.post<UploadTradeRepublicResponse>(
      '/api/trade-republic/upload',
      formData,
      { headers: { 'Content-Type': 'multipart/form-data' } }
    );
    return response.data;
  },

  export: async (
    transactions: TradeRepublicTransaction[]
  ): Promise<ExportTradeRepublicResponse> => {
    const response = await api.post<ExportTradeRepublicResponse>(
      '/api/trade-republic/gsheet/export',
      { transactions }
    );
    return response.data;
  },
};

export interface WorkflowTrigger {
  workflow_name: string;
  direction: 'BUY' | 'SELL';
  order_price: number;
  trigger_close: number | null;
  placed_at: number;
  dry_run: boolean;
}

export interface TriagedAsset {
  asset_code: string;
  asset_description: string;
  exchange: string;
  country_code: string | null;
  conviction: 'high' | 'watch' | 'noise';
  rank: number | null;
  rationale: string;
  patterns: string[];
  ma50_slope: number | null;
  tradingview_url: string | null;
  workflow_triggers: WorkflowTrigger[] | null;
}

export interface AlertDigest {
  run_date: string;
  created_at: number;
  summary: string;
  counts: Record<string, number>;
  triaged_assets: TriagedAsset[];
  fallback_used: boolean;
  model: string;
}

export interface AlertDigestListResponse {
  digests: AlertDigest[];
}

export const alertDigestService = {
  listRecent: async (limit?: number): Promise<AlertDigestListResponse> => {
    const response = await api.get<AlertDigestListResponse>(
      '/api/alert-digests',
      { params: limit ? { limit } : undefined }
    );
    return response.data;
  },

  getByRunDate: async (runDate: string): Promise<AlertDigest> => {
    const response = await api.get<AlertDigest>(
      `/api/alert-digests/${runDate}`
    );
    return response.data;
  },
};

export interface BacktestDefinitionParameters {
  stop_loss_points: number;
  take_profit_offset_points: number;
  break_even_trigger_points: number;
  max_entry_distance_points: number;
}

export interface BacktestDefinition {
  code: string;
  display_name: string;
  instrument: string;
  double_take_profit: boolean;
  default_parameters: BacktestDefinitionParameters;
}

export interface BacktestTrade {
  entry_time: string;
  entry_price: number;
  exit_time: string;
  exit_price: number;
  exit_reason: string;
  direction: string;
  points: number;
}

export interface BacktestCandle {
  date: string | null;
  open: number;
  close: number;
  lower: number;
  higher: number;
}

export interface BacktestDayDetail {
  date: string;
  status: string;
  h1_high: number | null;
  h1_low: number | null;
  candles: BacktestCandle[];
  trades: BacktestTrade[];
}

export interface BacktestSummary {
  definition_code: string;
  start_date: string;
  end_date: string;
  number_of_days: number;
  number_of_trades: number;
  number_of_winning_positions: number;
  number_of_losing_positions: number;
  number_of_be: number;
  average_win: number | null;
  average_loss: number | null;
  final_result: number;
}

export interface BacktestDayResultSummary {
  date: string;
  status: string;
  trade_count: number;
  points: number;
}

export interface BacktestRunResponse {
  summary: BacktestSummary;
  days: BacktestDayResultSummary[];
}

// Optional strategy thresholds. Any value left undefined falls back to
// the backend default (stop-loss 50, take-profit offset 10, break-even
// trigger 20, max entry distance 20).
export interface BacktestParameters {
  stop_loss_points?: number;
  take_profit_offset_points?: number;
  break_even_trigger_points?: number;
  max_entry_distance_points?: number;
}

const backtestParamEntries = (
  params?: BacktestParameters
): Record<string, string> => {
  const entries: Record<string, string> = {};
  if (!params) return entries;
  (Object.keys(params) as (keyof BacktestParameters)[]).forEach((key) => {
    const value = params[key];
    if (value !== undefined && value !== null) {
      entries[key] = String(value);
    }
  });
  return entries;
};

export const backtestService = {
  getDefinitions: async (): Promise<BacktestDefinition[]> => {
    const response = await api.get<BacktestDefinition[]>('/api/backtest/definitions');
    return response.data;
  },

  getDayDetail: async (
    definition: string,
    date: string,
    parameters?: BacktestParameters
  ): Promise<BacktestDayDetail> => {
    const response = await api.get<BacktestDayDetail>('/api/backtest/day', {
      params: { definition, date, ...backtestParamEntries(parameters) },
    });
    return response.data;
  },

  runRange: async (
    definition: string,
    startDate: string,
    endDate: string,
    parameters?: BacktestParameters
  ): Promise<BacktestRunResponse> => {
    const response = await api.get<BacktestRunResponse>('/api/backtest/run', {
      params: {
        definition,
        start_date: startDate,
        end_date: endDate,
        ...backtestParamEntries(parameters),
      },
    });
    return response.data;
  },

  exportDayCsv: (
    definition: string,
    date: string,
    parameters?: BacktestParameters
  ): void => {
    const params = new URLSearchParams({
      definition,
      date,
      ...backtestParamEntries(parameters),
    });
    downloadFile(`${API_BASE_URL}/api/backtest/day/csv?${params.toString()}`);
  },

  exportRunCsv: (
    definition: string,
    startDate: string,
    endDate: string,
    parameters?: BacktestParameters
  ): void => {
    const params = new URLSearchParams({
      definition,
      start_date: startDate,
      end_date: endDate,
      ...backtestParamEntries(parameters),
    });
    downloadFile(`${API_BASE_URL}/api/backtest/run/csv?${params.toString()}`);
  },
};
