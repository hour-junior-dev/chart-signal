# AI Signal Desk — Personal Gold & Crypto Intelligence

Personal Zoqira-style AI trading signal & verified track-record dashboard built to run alongside your **MT5 Gold 2-Bot Desk (`SMC v8`, `Scalper v8`)** without touching your live AWS VPS bots.

## Features

1. **Real-Time Live Ticker (0-Delay):** `XAUUSD` (Gold), `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `EURUSD`.
2. **On-Demand AI Scanner:** Computes `EMA(20/50/200)`, `RSI(14)`, `MACD`, `ADX(14)`, `ATR(14)`, `HTF Bias`, `SMC Liquidity Sweep`, and `FVG`, then pairs with **Gemini AI** (or the built-in deterministic SMC + Triple-TF Rule Engine if no API key is set yet).
3. **Signals Desk & Auto-Grader:** Background worker checks open signals every 30s against live prices to auto-grade `TP1_HIT`, `TP2_HIT`, `SL_HIT`, and `BREAKEVEN`.
4. **Market Pulse & Macro Calendar:** Multi-asset directional bias + live high-impact macro news in **Cambodia Time (`GMT+7`)**.
5. **100% Honest Track Record:** Zero deleted trades — Win Rate, Total R, Profit Factor, Equity Curve, and breakdowns by Market, Bot/Engine, and Cambodia Hour.
6. **MT5 EA Webhook Bridge:** Ready for Dec 19–21 Exness switch via `mt5_bridge/AI_Signal_Webhook_Helper.mqh`.

## Quick Start

1. Double-click `start.bat`, or run manually:
   - Backend: `cd backend && python -m uvicorn app.main:app --host 127.0.0.1 --port 8088 --reload`
   - Frontend: `cd frontend && npm run dev`
2. Open `http://127.0.0.1:5173`
3. Optional: Open **EA Bridge & Keys** tab to paste your free **Gemini API Key** and **Telegram Bot Token + Chat ID**.

## Development

Backend (from `backend/`):

```bash
python -m pip install -r requirements.txt   # install dependencies (Python 3.11+)
alembic upgrade head                        # apply database migrations
python -m pytest tests/ -v                  # run the test suite (46 tests)
python -m ruff check .                      # lint
python -m ruff format .                     # format
python -m mypy app/                         # strict type check
```

Frontend (from `frontend/`):

```bash
npm install    # install dependencies (Node 22)
npm run dev    # dev server on :5173
npm run build  # production build
```

### CI

`.github/workflows/ci.yml` runs on every push/PR to `main` and blocks merge on failure:

- **Backend** — ruff lint, ruff format check, mypy strict, pytest suite
- **Frontend** — `npm ci` + production build

### Environment

Copy `backend/.env.example` to `backend/.env` — every variable has a working default, so the app runs with no configuration. Secrets (Gemini key, Telegram token) can also be set at runtime via the **EA Bridge & Keys** tab and are never stored in the repo.
