/**
 * API contract types for the AI Signal Desk frontend.
 *
 * These are ambient declarations (no runtime code) — editors pick them up via
 * jsconfig.json and give full IntelliSense inside .vue / .js files.
 *
 * TWO contracts are documented on purpose:
 *
 *  1. "Legacy" namespace — the shapes the frontend consumes TODAY via
 *     src/api/client.js (served by the original monolith backend, preserved in
 *     _backup_20251216). Field names like `tp1`/`summary_en`/`rr_tp1` come from
 *     there. When the backend migrates a route to the modular FastAPI app
 *     (backend/app), update the shape HERE IN THE SAME PR as the route change —
 *     this file is the frontend contract, not a guess.
 *
 *  2. "Current" namespace — the Pydantic response models already served by the
 *     modular FastAPI backend (backend/app/routes/*). New code should target
 *     these as the backend migration completes.
 */

/* ========================================================================== */
/* Shared primitives                                                          */
/* ========================================================================== */

export type Direction = "BUY" | "SELL" | "WAIT";

export type SignalStatus =
  | "OPEN"
  | "TP1_HIT"
  | "TP2_HIT"
  | "SL_HIT"
  | "BREAKEVEN"
  | "CLOSED"
  | "CANCELLED"
  | "WAIT";

export type Timeframe = "5m" | "15m" | "1h" | "4h";

/** ISO-8601 timestamp string, e.g. "2026-12-16T07:31:04.123456+00:00" */
export type IsoDateTime = string;

/** Backend candle row (all numeric fields; `time` may be seconds or ms epoch). */
export interface CandleRow {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume?: number;
}

/* ========================================================================== */
/* Indicators — backend/app/indicators.py :: compute_indicators()             */
/* ========================================================================== */

export type Bias = "BULLISH" | "BEARISH" | "NEUTRAL";

export type SweepState = "NONE" | "BULLISH_SWEEP" | "BEARISH_SWEEP";

export type FvgState = "NONE" | "BULLISH_FVG" | "BEARISH_FVG";

export type Regime =
  | "Trending Up"
  | "Trending Down"
  | "Volatile Reversal"
  | "Ranging / Choppy"
  | "Transitional";

export interface MacdResult {
  macd: number;
  signal: number;
  histogram: number;
}

/** Full indicator snapshot attached to signals, pulse cards and scan results. */
export interface IndicatorSnapshot {
  price: number;
  last_closed_price: number;
  chase_atr: number;
  /** 5 for FX pairs, 2 for metals/crypto, 1 for very large prices. */
  decimals: number;
  ema20: number;
  ema50: number;
  ema200: number;
  ema50_slope: number;
  rsi14: number;
  macd: MacdResult;
  adx14: number;
  atr14: number;
  htf_bias: Bias;
  bias: Bias;
  /** Human text, e.g. "3 of 4 factors agree" or "Factors mixed". */
  agreement: string;
  bull_votes: number;
  bear_votes: number;
  regime: Regime;
  swing_high: number;
  swing_low: number;
  sweep: SweepState;
  fvg: FvgState;
  /** e.g. "London Killzone (10:24 GMT+7)". */
  session_kh: string;
  kh_hour: number;
}

/* ========================================================================== */
/* EA engine — backend/app/ea_strategies.py :: evaluate_all_three_eas()       */
/* ========================================================================== */

export type EaBotName =
  | "SMC_ICT_v8"
  | "Active_Scalper_v8"
  | "SMC_ICT_v6"
  | "Active_Scalper_v6"
  | "M1_Fast_v3";

export interface EaCheck {
  label: string;
  ok: boolean;
}

/** Asian range + previous-day liquidity levels used by the v8 EAs. */
export interface EaLevels {
  asian_high: number;
  asian_low: number;
  pdh: number;
  pdl: number;
}

export interface EaBot {
  bot: EaBotName;
  /** EA chart timeframe: "5m" (SMC v8) or "15m" (Scalper v8). */
  timeframe: string;
  magic: number;
  signal: "BUY" | "SELL" | "WAIT";
  /** H1 EMA50 direction: "BUY" | "SELL". */
  bias: string;
  /** Human-readable state, e.g. "Armed @ 2651.20" or "Waiting for FVG". */
  state: string;
  /** 0–100 pass rate of the bot's checks. */
  score: number;
  entry_price: number;
  stop_loss: number;
  tp1: number;
  tp2: number;
  rr_tp1: number;
  rr_tp2: number;
  levels: EaLevels;
  checks: EaCheck[];
  session_kh: string;
}

export interface EaEngineMatrix {
  symbol: string;
  live_price: number;
  data_source: string;
  /** "N/3 Bots BUY" | "N/3 Bots SELL" | "0/3 Active (Strict WAIT)". */
  consensus: string;
  /** Highest-priority active bot, or null when all three are WAIT. */
  winner: EaBot | null;
  bots: EaBot[];
}

/* ========================================================================== */
/* Ticker / price / candles — market_data.py                                  */
/* ========================================================================== */

export interface TickerItem {
  symbol: string;
  label: string;
  category: string;
  /** null when every source failed for this symbol. */
  price: number | null;
  change_pct: number;
  source: string;
  decimals: number;
}

export interface TickerResponse {
  items: TickerItem[];
  updated_at: IsoDateTime;
}

export interface PriceResponse {
  symbol: string;
  price: number;
  source: string;
  ts: IsoDateTime;
}

export interface CandlesResponse {
  symbol: string;
  timeframe: string;
  data_source: string;
  /** `time` is epoch-seconds shifted to Cambodia GMT+7 by the backend. */
  candles: CandleRow[];
}

/* ========================================================================== */
/* Sessions / news                                                            */
/* ========================================================================== */

export interface SessionWindow {
  /** Start hour (0–23, Cambodia local). */
  start: number;
  /** End hour (exclusive). May wrap past midnight (rollover: 23→1). */
  end: number;
}

export interface SessionsResponse {
  us_dst: boolean;
  mt_server_gmt_offset: number;
  /** Keys: asian_range, asian, london_kz, ny_kz, rollover. */
  windows: Record<string, SessionWindow>;
}

export interface NewsEvent {
  title: string;
  currency: "USD" | "EUR" | "GBP" | string;
  impact: "High" | "Medium" | string;
  forecast: string;
  previous: string;
  /** Formatted "Mon 16 Dec · 19:30 GMT+7", or the raw feed string on parse failure. */
  time_kh: string;
  /** False for events more than 30 minutes in the past. */
  is_upcoming: boolean;
  /** Minutes from now; negative if the event just passed. */
  minutes_until: number | null;
}

export interface NewsResponse {
  source: string;
  events: NewsEvent[];
}

/* ========================================================================== */
/* Market pulse                                                               */
/* ========================================================================== */

/** Full card — present when candles + indicators succeeded for the symbol. */
export interface PulseCard {
  symbol: string;
  label: string;
  category: string;
  timeframe: string;
  data_source: string;
  price: number;
  bias: Bias;
  htf_bias: Bias;
  agreement: string;
  regime: Regime;
  rsi14: number;
  adx14: number;
  atr14: number;
  ema20: number;
  ema50: number;
  swing_high: number;
  swing_low: number;
  sweep: SweepState;
  fvg: FvgState;
  session_kh: string;
}

/** Degraded card — present when data fetching failed for the symbol. */
export interface PulseErrorCard {
  symbol: string;
  label: string;
  category: string;
  error: string;
}

export type PulseCardAny = PulseCard | PulseErrorCard;

export interface PulseResponse {
  timeframe: string;
  updated_at: IsoDateTime;
  cards: PulseCardAny[];
}

/* ========================================================================== */
/* Signals — legacy row shape (what components consume today)                 */
/* ========================================================================== */

/**
 * Legacy signal row, exactly as the monolith's `_row_to_dict` returns it:
 * flat trade fields + JSON-decoded reasons/warnings/indicators.
 */
export interface LegacySignal {
  id: number;
  symbol: string;
  timeframe: string;
  /** Bot name ("SMC_ICT_v8", "Active_Scalper_v8"…) or "AI_Scanner" / "2-EA_Desk". */
  source: string;
  /** e.g. "2-EA v8 Engine (SMC_ICT_v8)" or "Auto-Scan 5m (Active_Scalper_v8)". */
  engine_mode: string;
  data_source: string;
  direction: Direction;
  entry_price: number;
  stop_loss: number;
  tp1: number;
  tp2: number;
  rr_tp1: number;
  rr_tp2: number;
  confidence: number;
  regime: Regime | string;
  session_kh: string;
  summary_en: string;
  summary_kh: string;
  reasons: string[];
  warnings: string[];
  indicators: Partial<IndicatorSnapshot>;
  status: SignalStatus;
  tp1_hit: boolean;
  close_price: number | null;
  result_r: number | null;
  outcome_note: string | null;
  /** MT5 ticket linked via the EA webhook, when present. */
  ea_ticket: string | null;
  opened_at: IsoDateTime;
  closed_at: IsoDateTime | null;
}

export interface SignalsResponse {
  signals: LegacySignal[];
}

export interface LegacySignalResponse {
  signal: LegacySignal;
}

export interface CloseSignalRequestBody {
  status: "TP1_HIT" | "TP2_HIT" | "SL_HIT" | "BREAKEVEN" | "MANUAL_CLOSED" | "CANCELLED";
  close_price?: number;
  note?: string;
}

export interface GradeNowResponse {
  graded_count: number;
  checked_at: IsoDateTime;
}

export interface NotifySignalResponse {
  telegram: TelegramResult;
}

/* ========================================================================== */
/* Scan                                                                       */
/* ========================================================================== */

export interface ScanRequestBody {
  symbol?: string;
  timeframe?: Timeframe;
  strategy?: "ea_3bot" | "general";
  save_signal?: boolean;
  notify_telegram?: boolean;
}

export interface ScanResponse {
  signal: LegacySignal;
  ea_matrix: EaEngineMatrix | null;
  telegram: TelegramResult;
}

/* ========================================================================== */
/* Track record — legacy compute_track_record shape                           */
/* ========================================================================== */

export interface TrackGroupRow {
  /** Present in by_symbol rows. */
  symbol?: string;
  /** Present in by_source rows. */
  source?: string;
  trades: number;
  wins: number;
  total_r: number;
  win_rate: number;
}

export interface KhHourRow {
  /** e.g. "07:00–12:00 (Asia)". */
  bucket: string;
  trades: number;
  wins: number;
  total_r: number;
  win_rate: number;
}

export interface EquityPoint {
  id: number;
  symbol: string;
  /** "YYYY-MM-DDTHH:MM" (closed_at or opened_at, truncated). */
  date: string;
  r: number;
  cum_r: number;
}

export interface TrackRecord {
  total_closed: number;
  open_count: number;
  wins: number;
  losses: number;
  breakevens: number;
  win_rate: number;
  total_r: number;
  avg_r: number;
  /** Capped at 9.99 when there are losses but gross_loss_r rounds to 0. */
  profit_factor: number;
  best_streak: number;
  /** Signed: positive streak = consecutive wins. */
  current_streak: number;
  excluded_trades: number;
  by_symbol: TrackGroupRow[];
  by_source: TrackGroupRow[];
  by_kh_hour: KhHourRow[];
  /** Last 50 closed trades in insertion order. */
  equity_curve: EquityPoint[];
}

/* ========================================================================== */
/* Telegram                                                                   */
/* ========================================================================== */

export interface TelegramResult {
  sent: boolean;
  reason?: string;
}

/* ========================================================================== */
/* Settings — legacy /api/settings GET/POST                                   */
/* ========================================================================== */

export interface SettingsStatus {
  gemini_configured: boolean;
  gemini_model: string;
  telegram_configured: boolean;
  telegram_chat_id: string | null;
  oanda_configured: boolean;
  oanda_account_id: string | null;
  webhook_secret_configured: boolean;
  /** "****" + last 4 chars. */
  webhook_secret_masked: string;
  auto_grader_interval_sec: number;
}

/** POST /api/settings body — only non-empty fields are persisted. */
export interface SettingsUpdateBody {
  gemini_api_key?: string;
  gemini_model?: string;
  telegram_bot_token?: string;
  telegram_chat_id?: string;
  webhook_secret?: string;
  oanda_api_key?: string;
  oanda_account_id?: string;
}

export interface SaveSettingsResponse {
  saved: boolean;
  settings: SettingsStatus;
}

/* ========================================================================== */
/* EA webhook — POST /api/ea-webhook (secret-authenticated)                   */
/* ========================================================================== */

export interface EaWebhookBody {
  secret: string;
  event: "OPEN" | "PARTIAL" | "CLOSE";
  bot_name: string;
  symbol: string;
  /** MT5 timeframe code, e.g. "M5". */
  timeframe: string;
  direction: "BUY" | "SELL";
  entry_price: number;
  stop_loss: number;
  tp1?: number;
  tp2?: number;
  close_price?: number;
  result_r?: number;
  ticket?: string;
  comment?: string;
  run_ai_review?: boolean;
}

export interface EaWebhookResponse {
  status: "updated" | "created";
  signal: LegacySignal;
  telegram?: TelegramResult;
}

/* ========================================================================== */
/* Health / auto-scanner — legacy endpoints                                   */
/* ========================================================================== */

export interface AutoScannerStatus {
  enabled: boolean;
  interval_sec: number;
  symbols: string[];
  notify_telegram: boolean;
  running: boolean;
  scans_count: number;
  signals_saved: number;
  last_run_at: IsoDateTime | null;
  /** Seconds until the next scheduled pass; 0 when disabled/never run. */
  next_run_in_sec: number;
  last_consensus: string;
  last_bots: AutoScannerBotSummary[];
  last_error: string | null;
}

export interface AutoScannerBotSummary {
  symbol: string;
  bot: EaBotName;
  signal: "BUY" | "SELL" | "WAIT";
  score: number;
  state: string;
}

export interface AutoScannerToggleBody {
  enabled?: boolean;
  interval_sec?: number;
  symbols?: string[];
}

export interface AutoScannerRunNowResponse {
  /** true when a scan was already in progress. */
  skipped?: boolean;
  reason?: string;
  saved_signals: LegacySignal[];
  status: AutoScannerStatus;
}

export interface HealthResponse {
  status: string;
  ai_mode: string;
  gemini_configured: boolean;
  telegram_configured: boolean;
  oanda_configured: boolean;
  auto_scanner: AutoScannerStatus;
  symbols: string[];
}

/* ========================================================================== */
/* ========================================================================== */
/*  CURRENT BACKEND — modular FastAPI (backend/app/routes/*)                  */
/*  New endpoints being migrated should adopt these shapes.                   */
/* ========================================================================== */
/* ========================================================================== */

/* --------------------------------------------------------------- signals -- */

/** Pydantic model: app/routes/signals.py :: SignalResponse. */
export interface SignalResponse {
  id: number;
  ticket: string;
  symbol: string;
  direction: Direction;
  entry_price: number;
  stop_loss: number;
  take_profit_1: number;
  take_profit_2: number | null;
  lot_size: number;
  status: Exclude<SignalStatus, "WAIT"> | "OPEN";
  source: string;
  confidence: number;
  timeframe: string;
  ai_reasoning: string | null;
  meta_data: Record<string, unknown> | null;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
  closed_at: IsoDateTime | null;
  /** TP1 | TP2 | SL | BE | OPEN — set by the grader. */
  grade: string | null;
  grade_r: number | null;
  max_favorable_r: number | null;
  max_adverse_r: number | null;
  graded_at: IsoDateTime | null;
}

export interface PaginatedSignals {
  items: SignalResponse[];
  total: number;
  limit: number;
  offset: number;
}

/** GET /signals/stats/summary — counts grouped by status. */
export interface SignalStatsSummary {
  total: number;
  by_status: Record<string, number>;
  open: number;
  closed: number;
}

/** POST /signals body (SignalCreate). */
export interface SignalCreateBody {
  ticket: string;
  symbol: string;
  direction: Direction;
  entry_price: number;
  stop_loss: number;
  take_profit_1: number;
  take_profit_2?: number;
  lot_size?: number;
  source: string;
  confidence?: number;
  timeframe: string;
  ai_reasoning?: string;
  meta_data?: Record<string, unknown>;
}

/** PATCH /signals/{ticket} body (SignalUpdate). */
export interface SignalUpdateBody {
  status?: "OPEN" | "TP1_HIT" | "TP2_HIT" | "SL_HIT" | "CLOSED" | "CANCELLED";
  grade?: "TP1" | "TP2" | "SL" | "BE" | "OPEN";
  grade_r?: number;
  max_favorable_r?: number;
  max_adverse_r?: number;
}

/* ----------------------------------------------------------- track record -- */

export interface BreakdownBucket {
  [key: string]: unknown;
}

/** Pydantic model: app/routes/track_record.py :: TrackRecordResponse. */
export interface TrackRecordResponse {
  total_trades: number;
  wins: number;
  losses: number;
  breakeven: number;
  win_rate: number;
  profit_factor: number | null;
  total_r: number;
  avg_r: number;
  max_drawdown_r: number;
  expectancy: number;
  breakdown_by_symbol: Record<string, unknown>;
  breakdown_by_source: Record<string, unknown>;
  breakdown_by_hour: Record<string, unknown>;
  breakdown_by_grade: Record<string, unknown>;
  /** Cumulative-R series in chronological order. */
  equity_curve: number[];
}

/** Pydantic model: SnapshotResponse. */
export interface TrackRecordSnapshot {
  id: number;
  period: "daily" | "weekly" | "monthly" | "all";
  period_start: IsoDateTime;
  period_end: IsoDateTime;
  total_trades: number;
  wins: number;
  losses: number;
  win_rate: number;
  profit_factor: number | null;
  total_r: number;
  avg_r: number;
  max_drawdown_r: number;
  expectancy: number;
  breakdown_by_symbol: Record<string, unknown> | null;
  breakdown_by_source: Record<string, unknown> | null;
  breakdown_by_hour: Record<string, unknown> | null;
  breakdown_by_grade: Record<string, unknown> | null;
  equity_curve: number[] | null;
  created_at: IsoDateTime;
}

export interface PaginatedSnapshots {
  items: TrackRecordSnapshot[];
  total: number;
  limit: number;
  offset: number;
}

export interface EquityCurveResponse {
  equity_curve: number[];
  total_r: number;
  max_drawdown_r: number;
  period: string;
  start_date: IsoDateTime | null;
  end_date: IsoDateTime | null;
}

/* ------------------------------------------------------------------- MT5 -- */

/** Pydantic model: app/routes/mt5.py :: MT5AccountInfo. */
export interface MT5AccountInfo {
  login: number;
  server: string;
  balance: number;
  equity: number;
  margin: number;
  free_margin: number;
  margin_level: number;
  currency: string;
  leverage: number;
  company: string | null;
}

/** Pydantic model: MT5Position. `type`: 0 = BUY, 1 = SELL. */
export interface MT5Position {
  ticket: number;
  symbol: string;
  type: number;
  volume: number;
  price_open: number;
  sl: number;
  tp: number;
  price_current: number;
  profit: number;
  swap: number;
  comment: string | null;
  magic: number;
  time_setup: IsoDateTime;
  time_update: IsoDateTime | null;
}

export interface MT5WebhookResult {
  success: boolean;
  message: string;
  signal_id: number | null;
}

export interface MT5StrategiesResponse {
  strategies: string[];
  sim_mode: boolean;
}

export interface MT5StatusResponse {
  connected: boolean;
  account_updated: IsoDateTime | null;
  positions_updated: IsoDateTime | null;
  sim_mode: boolean;
  webhook_secret_configured: boolean;
}

/* --------------------------------------------------------------- candles -- */

/** Pydantic model: app/routes/scan.py :: CandleResponse. */
export interface CandleResponse {
  id: number;
  symbol: string;
  timeframe: string;
  open_price: number;
  high_price: number;
  low_price: number;
  close_price: number;
  volume: number;
  timestamp: IsoDateTime;
  source: string;
}

export interface CandleListResponse {
  items: CandleResponse[];
  symbol: string;
  timeframe: string;
  count: number;
}

/* --------------------------------------------------------------- scanner -- */

/** POST /scan/candles body (CandleCreate). */
export interface CandleCreateBody {
  symbol: string;
  timeframe: string;
  timestamp: IsoDateTime;
  open_price: number;
  high_price: number;
  low_price: number;
  close_price: number;
  volume?: number;
  source?: string;
}

export interface ScanTriggerResponse {
  status: string;
  message: string;
  triggered_at: IsoDateTime;
}

export interface ScanStatusResponse {
  running: boolean;
  last_run: IsoDateTime | null;
  next_scheduled: IsoDateTime | null;
  symbols_configured: string[];
  timeframes_configured: string[];
  interval_seconds: number;
}

export interface ScanSymbolsResponse {
  symbols: string[];
  timeframes: string[];
}

/* -------------------------------------------------------------- settings -- */

/** Pydantic model: app/routes/settings.py :: SettingResponse. */
export interface SettingEntry {
  key: string;
  value: string;
  description: string | null;
  updated_at: IsoDateTime;
}

export interface SettingsMapResponse {
  settings: Record<string, string>;
}

/** GET /settings/{key} — value masked when the key looks sensitive. */
export interface SingleSettingResponse {
  key: string;
  value: string;
  masked: boolean;
}

/** POST /settings body (SettingCreate). */
export interface SettingCreateBody {
  key: string;
  value: string;
  description?: string;
}

/** PUT /settings/{key} body (SettingUpdate). */
export interface SettingUpdateBody {
  value: string;
  description?: string;
}

/* ---------------------------------------------------------------- health -- */

export interface AppHealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
}

export interface DbHealthResponse {
  database: string;
  /** Host part only (credentials stripped). */
  database_url: string;
}

export interface ReadinessResponse {
  ready: boolean;
  /** Values are "ready" or "not ready: <reason>". */
  checks: Record<string, string>;
}

/* ========================================================================== */
/* Component prop contracts (the Inertia-equivalent rule: props are a          */
/* contract — when a backend shape changes, update these in the same PR).      */
/* ========================================================================== */

/** Props accepted by HomeOverview.vue (camelCase mapping of API data). */
export interface HomeOverviewProps {
  lang: "kh" | "en";
  t: Record<string, unknown>;
  xauTicker: TickerItem | null;
  signals: LegacySignal[];
  latestScan: LegacySignal | null;
  trackData: TrackRecord | null;
  livePrice: number | null;
  newsEvents: NewsEvent[];
  eaMatrix: EaEngineMatrix | null;
  eaLoading: boolean;
  scanning: boolean;
}

/** Bot row shape HomeOverview derives from eaMatrix.bots. */
export interface EaBotRow {
  name: string;
  state: string;
  signal: "BUY" | "SELL" | "WAIT";
  score: number;
  checks: EaCheck[];
  levels: EaLevels | null;
  ready: boolean;
}
