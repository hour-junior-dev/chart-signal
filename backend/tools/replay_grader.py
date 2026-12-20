"""Replay the grader on real PAXG/USDT candles and compare it with a finer 1m reference.

Usage: python tools/replay_grader.py   (run from backend/)
"""

from __future__ import annotations

import sys
import time
from collections import Counter
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.services.grader import evaluate_path  # noqa: E402

BASES = ["https://data-api.binance.vision", "https://api.binance.com"]


def klines(interval: str, start_ms: int, end_ms: int) -> list[tuple[int, float, float, float]]:
    out: list[tuple[int, float, float, float]] = []
    cur = start_ms
    with httpx.Client(timeout=15) as cl:
        while cur < end_ms:
            rows = None
            for b in BASES:
                try:
                    r = cl.get(
                        f"{b}/api/v3/klines",
                        params={"symbol": "PAXGUSDT", "interval": interval, "startTime": cur, "limit": 1000},
                    )
                    if r.status_code == 200:
                        rows = r.json()
                        break
                except Exception:
                    continue
            if not rows:
                break
            out += [(int(x[0]), float(x[2]), float(x[3]), float(x[4])) for x in rows]  # ts, high, low, close
            cur = int(rows[-1][0]) + 1
            if len(rows) < 1000:
                break
    return out


def reference(direction, entry, sl, tp1, tp2, bars):
    """Independent 1m bar-by-bar simulator (SL checked before targets inside a bar)."""
    tp1_hit = False
    for hi, lo in bars:
        if direction == "BUY":
            stop = entry if tp1_hit else sl
            if lo <= stop:
                return "BREAKEVEN" if tp1_hit else "SL_HIT"
            if hi >= tp2:
                return "TP2_HIT"
            if hi >= tp1:
                tp1_hit = True
        else:
            stop = entry if tp1_hit else sl
            if hi >= stop:
                return "BREAKEVEN" if tp1_hit else "SL_HIT"
            if lo <= tp2:
                return "TP2_HIT"
            if lo <= tp1:
                tp1_hit = True
    return "TP1_HIT" if tp1_hit else "OPEN"


def main() -> None:
    end = int(time.time() * 1000)
    start = end - 3 * 24 * 3600 * 1000
    m5 = klines("5m", start, end)
    m1 = klines("1m", start, end)
    print(f"real candles: {len(m5)} x 5m, {len(m1)} x 1m")

    shapes = [(1.5, 3.0), (1.35, 3.5), (1.4, 3.2)]
    stops = [4.0, 8.0, 15.0]
    stats = Counter()
    mism = Counter()
    for i in range(0, len(m5) - 60, 5):
        ts, _, _, close = m5[i]
        bars5 = [(h, low) for (t, h, low, _) in m5[i + 1 :]]
        bars1 = [(h, low) for (t, h, low, _) in m1 if t >= ts + 300_000]
        for direction in ("BUY", "SELL"):
            for d in stops:
                for r1, r2 in shapes:
                    sgn = 1 if direction == "BUY" else -1
                    sl = close - sgn * d
                    tp1 = close + sgn * d * r1
                    tp2 = close + sgn * d * r2
                    sig = {"direction": direction, "entry_price": close, "stop_loss": sl, "tp1": tp1, "tp2": tp2}
                    got = evaluate_path(sig, bars5)
                    got_s = got["status"] if got else "OPEN"
                    ref_s = reference(direction, close, sl, tp1, tp2, bars1)
                    stats[got_s] += 1
                    if got_s != ref_s:
                        mism[(got_s, ref_s)] += 1
    total = sum(stats.values())
    print("trades graded:", total)
    print("grader outcomes:", dict(stats))
    agree = total - sum(mism.values())
    print(f"agree with 1m reference: {agree}/{total} ({agree / total:.1%})")
    for (g, r), n in sorted(mism.items(), key=lambda kv: -kv[1]):
        print(f"  grader={g:<10} 1m-reference={r:<10} count={n}")


if __name__ == "__main__":
    main()
