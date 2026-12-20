"""Business-logic services for the AI Signal Desk.

Domain modules grouped by concern (not by generic type):

- ``ai_analyzer``      Gemini-powered market analysis / AI reviews
- ``auto_scanner``     multi-bot consensus scan loop (legacy port)
- ``ea_strategies``    the MT5 EA strategies (SMC/ICT v8, Active Scalper v8; legacy M1 Fast v3)
- ``grader``           signal grading engine (R-multiples from candle paths)
- ``indicators``       technical indicator computation (EMA/RSI/ADX/ATR/MACD, SMC checks)
- ``market_data``      candle/price ingestion from MT5, Oanda, Swissquote, Binance
- ``news_calendar``    macro-economic news events (Forexfactory)
- ``sessions``         MT5/Cambodia trading-session windows
- ``telegram_service`` Telegram notifications
"""

from app.services import (
    ai_analyzer,
    auto_scanner,
    ea_strategies,
    grader,
    indicators,
    market_data,
    news_calendar,
    sessions,
    telegram_service,
)

__all__ = [
    "ai_analyzer",
    "auto_scanner",
    "ea_strategies",
    "grader",
    "indicators",
    "market_data",
    "news_calendar",
    "sessions",
    "telegram_service",
]
