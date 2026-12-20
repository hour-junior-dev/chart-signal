from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ScanRequest(BaseModel):
    symbol: str = Field(default="XAUUSD", description="Trading pair, e.g. XAUUSD, BTCUSDT, ETHUSDT, SOLUSDT, EURUSD")
    timeframe: Literal["5m", "15m", "1h", "4h"] = "15m"
    strategy: Literal["ea_3bot", "general"] = "ea_3bot"
    save_signal: bool = True
    notify_telegram: bool = True


class CloseSignalRequest(BaseModel):
    status: Literal["TP1_HIT", "TP2_HIT", "SL_HIT", "BREAKEVEN", "MANUAL_CLOSED", "CANCELLED"]
    close_price: float | None = None
    note: str | None = None


class EAWebhookPayload(BaseModel):
    secret: str = ""
    event: Literal["OPEN", "PARTIAL", "CLOSE"] = "OPEN"
    bot_name: str = Field(default="SMC_ICT_v8", description="e.g. SMC_ICT_v8, Active_Scalper_v8")
    symbol: str = "XAUUSD"
    timeframe: str = "M5"
    direction: Literal["BUY", "SELL"] = "BUY"
    entry_price: float
    stop_loss: float
    tp1: float | None = None
    tp2: float | None = None
    close_price: float | None = None
    result_r: float | None = None
    ticket: str | None = None
    comment: str | None = None
    run_ai_review: bool = True


class SettingsUpdateRequest(BaseModel):
    gemini_api_key: str | None = None
    gemini_model: str | None = None
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    webhook_secret: str | None = None
    oanda_api_key: str | None = None
    oanda_account_id: str | None = None


class MT5CandleItem(BaseModel):
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


class MT5FeedPayload(BaseModel):
    secret: str = ""
    symbol: str = "XAUUSD"
    broker: str = "Exness MT5"
    bid: float
    ask: float
    timeframe: str | None = None
    candles: list[MT5CandleItem] | None = None
    balance: float | None = None
    equity: float | None = None
    floating_pnl: float | None = None
    daily_pnl: float | None = None
    margin_level: float | None = None
