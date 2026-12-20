from __future__ import annotations

import json
import time
from typing import Any

import httpx

from app.config import settings
from app.database import archive_candles

# Supported pairs for Trading Desk
SUPPORTED_SYMBOLS: dict[str, dict[str, Any]] = {
    "XAUUSD": {
        "label": "Gold / USD",
        "category": "Gold",
        "binance_proxy": "PAXGUSDT",
        "swissquote_pair": "XAU/USD",
        "oanda_instrument": "XAU_USD",
        "decimals": 2,
    },
    "BTCUSDT": {
        "label": "Bitcoin / USDT",
        "category": "Crypto",
        "binance_proxy": "BTCUSDT",
        "swissquote_pair": None,
        "oanda_instrument": None,
        "decimals": 2,
    },
    "ETHUSDT": {
        "label": "Ethereum / USDT",
        "category": "Crypto",
        "binance_proxy": "ETHUSDT",
        "swissquote_pair": None,
        "oanda_instrument": None,
        "decimals": 2,
    },
    "SOLUSDT": {
        "label": "Solana / USDT",
        "category": "Crypto",
        "binance_proxy": "SOLUSDT",
        "swissquote_pair": None,
        "oanda_instrument": None,
        "decimals": 2,
    },
    "EURUSD": {
        "label": "Euro / USD",
        "category": "Forex",
        "binance_proxy": "EURUSDT",
        "swissquote_pair": "EUR/USD",
        "oanda_instrument": "EUR_USD",
        "decimals": 5,
    },
}

BINANCE_BASES = ["https://data-api.binance.vision", "https://api.binance.com"]
OANDA_GRANULARITY = {"5m": "M5", "15m": "M15", "1h": "H1", "4h": "H4"}
HTF_MAP = {"5m": "1h", "15m": "1h", "1h": "4h", "4h": "4h"}

_ticker_cache: dict[str, Any] = {"ts": 0.0, "items": []}
_TickerItem = dict[str, Any]
_spot_cache: dict[str, tuple[float, float]] = {}  # pair -> (ts, mid_price)
_mt5_ticks: dict[str, dict[str, Any]] = {}  # symbol -> {ts, bid, ask, mid, broker}
_mt5_candles: dict[tuple[str, str], dict[str, Any]] = {}  # (symbol, tf) -> {ts, broker, candles}

MT5_TICK_TTL_SEC = 45.0
MT5_CANDLE_TTL_SEC = 180.0
ARCHIVE_MIN_INTERVAL_SEC = 20.0
_last_archive_ts: dict[str, float] = {}


def normalize_mt5_symbol(raw_symbol: str) -> str:
    s = raw_symbol.upper().strip()
    for base in ("XAUUSD", "EURUSD", "GBPUSD", "BTCUSD", "ETHUSD", "SOLUSD"):
        if s.startswith(base):
            if base in ("BTCUSD", "ETHUSD", "SOLUSD"):
                return base + "T"
            return base
    return s


async def ingest_mt5_feed(
    raw_symbol: str,
    broker: str,
    bid: float,
    ask: float,
    timeframe: str | None = None,
    candles: list[dict[str, float]] | None = None,
) -> dict[str, Any]:
    sym = normalize_mt5_symbol(raw_symbol)
    meta = SUPPORTED_SYMBOLS.get(sym)
    dec = meta["decimals"] if meta else 2
    now = time.time()
    mid = round((bid + ask) / 2.0, dec)

    _mt5_ticks[sym] = {
        "ts": now,
        "bid": round(bid, dec),
        "ask": round(ask, dec),
        "mid": mid,
        "broker": broker or "MT5 Live",
    }
    # Invalidate ticker cache so next poll immediately reflects fresh MT5 tick
    _ticker_cache["ts"] = 0.0

    stored_candles = 0
    if timeframe and candles and len(candles) >= 30:
        tf_norm = timeframe.lower()
        tf_map = {"m5": "5m", "m15": "15m", "h1": "1h", "h4": "4h"}
        tf_key = tf_map.get(tf_norm, tf_norm)
        if tf_key in ("5m", "15m", "1h", "4h"):
            cleaned = [
                {
                    "time": int(c["time"]) * 1000 if int(c["time"]) < 10_000_000_000 else int(c["time"]),
                    "open": round(float(c["open"]), dec),
                    "high": round(float(c["high"]), dec),
                    "low": round(float(c["low"]), dec),
                    "close": round(float(c["close"]), dec),
                    "volume": float(c.get("volume", 0.0)),
                }
                for c in candles
            ]
            cleaned.sort(key=lambda x: x["time"])
            _mt5_candles[(sym, tf_key)] = {
                "ts": now,
                "broker": broker or "MT5 Live",
                "candles": cleaned,
            }
            stored_candles = len(cleaned)
            if tf_key == "5m" and now - _last_archive_ts.get(sym, 0.0) >= ARCHIVE_MIN_INTERVAL_SEC:
                try:
                    await archive_candles(sym, "5m", cleaned)
                    _last_archive_ts[sym] = now
                except Exception:
                    pass

    return {"symbol": sym, "mid": mid, "stored_candles": stored_candles}


def get_fresh_mt5_tick(symbol: str) -> dict[str, Any] | None:
    item = _mt5_ticks.get(symbol.upper())
    if item and (time.time() - item["ts"]) <= MT5_TICK_TTL_SEC:
        return item
    return None


def get_fresh_mt5_candles(symbol: str, timeframe: str) -> tuple[list[dict[str, float]], str] | None:
    item = _mt5_candles.get((symbol.upper(), timeframe))
    if item and (time.time() - item["ts"]) <= MT5_CANDLE_TTL_SEC:
        # Return shallow copy and patch last candle close with freshest MT5 tick if available
        bars = [dict(b) for b in item["candles"]]
        tick = get_fresh_mt5_tick(symbol)
        if tick and bars:
            p = tick["mid"]
            bars[-1]["close"] = p
            bars[-1]["high"] = max(bars[-1]["high"], p)
            bars[-1]["low"] = min(bars[-1]["low"], p)
        return bars, f"{item['broker']} Live (0-delay)"
    return None


async def _binance_get(path: str, params: dict[str, Any], timeout: float = 8.0) -> Any:
    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=timeout) as client:
        for base in BINANCE_BASES:
            try:
                resp = await client.get(f"{base}{path}", params=params)
                if resp.status_code == 200:
                    return resp.json()
            except Exception as exc:
                last_err = exc
    if last_err:
        raise last_err
    raise RuntimeError("Binance market data unavailable")


async def _fetch_swissquote_spot(pair: str, decimals: int = 2) -> float | None:
    """Fetch 0-delay institutional live spot bid/ask mid from Swissquote (XAU/USD, EUR/USD)."""
    now = time.time()
    cached = _spot_cache.get(pair)
    if cached and (now - cached[0]) < 2.0:
        return cached[1]

    url = f"https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/{pair}"
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(url)
            if resp.status_code == 200:
                data = resp.json()
                if data and data[0].get("spreadProfilePrices"):
                    sp = data[0]["spreadProfilePrices"][0]
                    mid = round((float(sp["bid"]) + float(sp["ask"])) / 2.0, decimals)
                    _spot_cache[pair] = (now, mid)
                    return mid
    except Exception:
        pass
    return cached[1] if cached else None


async def _fetch_oanda_candles(instrument: str, timeframe: str, limit: int = 200) -> list[dict[str, float]] | None:
    if not settings.oanda_api_key:
        return None
    host = "https://api-fxpractice.oanda.com" if settings.oanda_env != "live" else "https://api-fxtrade.oanda.com"
    gran = OANDA_GRANULARITY.get(timeframe, "M15")
    url = f"{host}/v3/instruments/{instrument}/candles"
    headers = {"Authorization": f"Bearer {settings.oanda_api_key}"}
    params = {"granularity": gran, "count": str(limit), "price": "M"}
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(url, headers=headers, params=params)
            if resp.status_code != 200:
                return None
            data = resp.json()
            candles: list[dict[str, float]] = []
            for c in data.get("candles", []):
                mid = c.get("mid", {})
                candles.append(
                    {
                        "time": c.get("time", ""),
                        "open": float(mid["o"]),
                        "high": float(mid["h"]),
                        "low": float(mid["l"]),
                        "close": float(mid["c"]),
                        "volume": float(c.get("volume", 0)),
                    }
                )
            return candles if len(candles) >= 30 else None
    except Exception:
        return None


async def _fetch_binance_candles(binance_symbol: str, timeframe: str, limit: int = 220) -> list[dict[str, float]]:
    rows = await _binance_get(
        "/api/v3/klines",
        {"symbol": binance_symbol, "interval": timeframe, "limit": str(limit)},
        timeout=10.0,
    )
    return [
        {
            "time": int(r[0]),
            "open": float(r[1]),
            "high": float(r[2]),
            "low": float(r[3]),
            "close": float(r[4]),
            "volume": float(r[5]),
        }
        for r in rows
    ]


async def fetch_candles(symbol: str, timeframe: str = "15m", limit: int = 220) -> tuple[list[dict[str, float]], str]:
    sym = symbol.upper()

    # 0. Priority #1: Direct live candles pushed from your Exness MT5 bridge (100% exact broker match!)
    mt5_data = get_fresh_mt5_candles(sym, timeframe)
    if mt5_data:
        bars, src = mt5_data
        return bars[-limit:], src

    meta = SUPPORTED_SYMBOLS.get(sym)
    if not meta:
        candles = await _fetch_binance_candles(sym, timeframe, limit)
        return candles, "Binance Spot (0-delay)"

    # 1. OANDA Practice API (if configured)
    if meta["oanda_instrument"] and settings.oanda_api_key:
        oanda_candles = await _fetch_oanda_candles(meta["oanda_instrument"], timeframe, limit)
        if oanda_candles:
            return oanda_candles, "OANDA Live (TradingView Match)"

    # 2. Fetch 0-delay intraday candles from Binance Vision
    candles = await _fetch_binance_candles(meta["binance_proxy"], timeframe, limit)

    # 3. For Spot Gold (XAUUSD) & Forex (EURUSD), align candle prices to exact live Swissquote Spot mid!
    if meta.get("swissquote_pair") and candles:
        dec = meta["decimals"]
        spot_mid = await _fetch_swissquote_spot(meta["swissquote_pair"], dec)
        if spot_mid is not None:
            basis = spot_mid - candles[-1]["close"]
            # Sanity guard: only apply basis if within 3% of spot
            if abs(basis) <= spot_mid * 0.03:
                for c in candles:
                    c["open"] = round(c["open"] + basis, dec)
                    c["high"] = round(c["high"] + basis, dec)
                    c["low"] = round(c["low"] + basis, dec)
                    c["close"] = round(c["close"] + basis, dec)
                return candles, "Swissquote Spot Live (0-delay)"

    return candles, "Binance Spot Live (0-delay)"


async def fetch_live_price(symbol: str) -> tuple[float | None, str]:
    sym = symbol.upper()

    # 0. Priority #1: Direct live tick from Exness MT5 Bridge
    mt5_tick = get_fresh_mt5_tick(sym)
    if mt5_tick:
        return mt5_tick["mid"], f"{mt5_tick['broker']} Live"

    meta = SUPPORTED_SYMBOLS.get(sym)

    # 1. OANDA if configured
    if meta and meta["oanda_instrument"] and settings.oanda_api_key and settings.oanda_account_id:
        host = "https://api-fxpractice.oanda.com" if settings.oanda_env != "live" else "https://api-fxtrade.oanda.com"
        url = f"{host}/v3/accounts/{settings.oanda_account_id}/pricing"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(
                    url,
                    headers={"Authorization": f"Bearer {settings.oanda_api_key}"},
                    params={"instruments": meta["oanda_instrument"]},
                )
                if resp.status_code == 200:
                    prices = resp.json().get("prices", [])
                    if prices:
                        bid = float(prices[0]["bids"][0]["price"])
                        ask = float(prices[0]["asks"][0]["price"])
                        return round((bid + ask) / 2.0, meta["decimals"]), "OANDA Live"
        except Exception:
            pass

    # 2. Swissquote 0-delay Spot for Gold & Forex (matches MT5 / TradingView XAUUSD!)
    if meta and meta.get("swissquote_pair"):
        spot = await _fetch_swissquote_spot(meta["swissquote_pair"], meta["decimals"])
        if spot is not None:
            return spot, "Swissquote Spot Live"

    # 3. Binance 0-delay Spot for Crypto
    proxy = meta["binance_proxy"] if meta else sym
    try:
        data = await _binance_get("/api/v3/ticker/price", {"symbol": proxy}, timeout=6.0)
        price = float(data["price"])
        dec = meta["decimals"] if meta else 2
        return round(price, dec), "Binance Live"
    except Exception:
        pass
    return None, "Unavailable"


async def fetch_all_tickers() -> list[dict[str, Any]]:
    now = time.time()
    if now - _ticker_cache["ts"] < 2.5 and _ticker_cache["items"]:
        cached: list[dict[str, Any]] = _ticker_cache["items"]
        return cached

    binance_syms = [m["binance_proxy"] for m in SUPPORTED_SYMBOLS.values()]
    by_proxy: dict[str, dict[str, Any]] = {}
    try:
        rows = await _binance_get(
            "/api/v3/ticker/24hr",
            {"symbols": json.dumps(binance_syms, separators=(",", ":"))},
            timeout=6.0,
        )
        for row in rows:
            by_proxy[row["symbol"]] = row
    except Exception:
        pass

    items: list[dict[str, Any]] = []
    for sym, meta in SUPPORTED_SYMBOLS.items():
        row = by_proxy.get(meta["binance_proxy"])
        price = round(float(row["lastPrice"]), meta["decimals"]) if row else None
        change_pct = round(float(row["priceChangePercent"]), 2) if row else 0.0
        source = "Binance Live"

        # Priority #1: Direct live tick from Exness MT5 Bridge
        mt5_tick = get_fresh_mt5_tick(sym)
        if mt5_tick:
            price = mt5_tick["mid"]
            source = f"{mt5_tick['broker']} Live"
        # Priority #2: Real Swissquote Spot price for Gold (XAUUSD) & Forex (EURUSD)
        elif meta.get("swissquote_pair"):
            spot = await _fetch_swissquote_spot(meta["swissquote_pair"], meta["decimals"])
            if spot is not None:
                price = spot
                source = "Swissquote Spot Live"

        # OANDA override if configured
        if meta["oanda_instrument"] and settings.oanda_api_key and settings.oanda_account_id:
            o_price, o_src = await fetch_live_price(sym)
            if o_price is not None:
                price = o_price
                source = o_src

        items.append(
            {
                "symbol": sym,
                "label": meta["label"],
                "category": meta["category"],
                "price": price,
                "change_pct": change_pct,
                "source": source,
                "decimals": meta["decimals"],
            }
        )

    _ticker_cache["ts"] = now
    _ticker_cache["items"] = items
    return items
