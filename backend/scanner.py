import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from market_data import (
    fetch_daily_package,
    compute_timeframe_rsis,
    last_adx,
    sma,
    high_low_range,
)
from symbols import NIFTY_100

MAX_WORKERS = 10
DAILY_RSI_MIN = 50.0
DAILY_RSI_MAX = 52.0
WEEKLY_RSI_MIN = 60.0
MONTHLY_RSI_MIN = 60.0
ADX_MIN = 25.0

SCAN_STATE = {
    "status": "idle",
    "total": 0,
    "scanned": 0,
    "matched": 0,
    "errors": 0,
    "error_symbols": [],
    "results": [],
    "started_at": None,
    "finished_at": None,
}
STATE_LOCK = threading.Lock()


def reset_state():
    with STATE_LOCK:
        SCAN_STATE.update(
            {
                "status": "idle",
                "total": 0,
                "scanned": 0,
                "matched": 0,
                "errors": 0,
                "error_symbols": [],
                "results": [],
                "started_at": None,
                "finished_at": None,
            }
        )


def _rsi_score(daily, weekly, monthly, adx):
    score = 0
    if daily is not None and daily >= DAILY_RSI_MIN:
        score += 1
    if weekly is not None and weekly >= 60:
        score += 1
    if monthly is not None and monthly >= 60:
        score += 1
    if adx is not None and adx >= ADX_MIN:
        score += 1
    return score


def _ai_signal(row):
    daily = row.get("rsi_daily")
    weekly = row.get("rsi_weekly")
    monthly = row.get("rsi_monthly")
    adx = row.get("adx")
    price = row.get("price")
    sma20 = row.get("sma20")
    sma50 = row.get("sma50")
    year_high = row.get("year_high")
    year_low = row.get("year_low")

    momentum = []
    trend = []
    strength = []

    if daily is not None:
        momentum.append(f"Daily RSI {daily} around the 50-52 pivot zone")
    if weekly is not None:
        momentum.append(f"Weekly RSI {weekly} shows strong uptrend momentum")
    if monthly is not None:
        momentum.append(f"Monthly RSI {monthly} confirms long-term bullish trend")
    if adx is not None:
        momentum.append(f"ADX {adx} confirms strong trending market")

    if sma20 and sma50:
        if price > sma20 > sma50:
            trend.append("price above rising short & long term averages")
        elif price > sma20:
            trend.append("price above short-term average")
        else:
            trend.append("price below short-term average, pullback phase")

    dist_high = ((year_high - price) / year_high * 100) if year_high else None
    dist_low = ((price - year_low) / year_low * 100) if year_low else None
    if dist_high is not None:
        strength.append(f"{dist_high:.0f}% below 52-week high")
    if dist_low is not None:
        strength.append(f"{dist_low:.0f}% above 52-week low")

    outlook = "bullish"
    if daily is not None and daily >= 60:
        outlook = "overbought-risk"
    if monthly is not None and monthly < 50:
        outlook = "caution"

    label_map = {
        4: "Strong Momentum",
        3: "Watchlist",
        2: "Early Signal",
        1: "Emerging",
    }

    return {
        "score": _rsi_score(daily, weekly, monthly, adx),
        "label": label_map.get(_rsi_score(daily, weekly, monthly, adx), "—"),
        "outlook": outlook,
        "summary": " | ".join(momentum + trend + strength) or "No clear signal",
    }


def analyze_symbol(symbol):
    result = {"symbol": symbol}
    try:
        df, quote = fetch_daily_package(symbol, years=2)
        if df is None or len(df) < 30:
            raise ValueError("insufficient history")
        daily_rsi, weekly_rsi, monthly_rsi = compute_timeframe_rsis(df)
        adx = last_adx(df)

        result["rsi_daily"] = daily_rsi
        result["rsi_weekly"] = weekly_rsi
        result["rsi_monthly"] = monthly_rsi
        result["adx"] = adx

        passes = (
            daily_rsi is not None
            and weekly_rsi is not None
            and monthly_rsi is not None
            and adx is not None
            and DAILY_RSI_MIN <= daily_rsi <= DAILY_RSI_MAX
            and weekly_rsi >= WEEKLY_RSI_MIN
            and monthly_rsi >= MONTHLY_RSI_MIN
            and adx >= ADX_MIN
        )
        if not passes:
            return None

        closes = df["close"]
        sma20 = sma(closes, 20)
        sma50 = sma(closes, 50)
        year_high, year_low, close = high_low_range(df)

        result.update(quote)
        result["sma20"] = sma20
        result["sma50"] = sma50
        result["year_high"] = year_high
        result["year_low"] = year_low
        result["ai"] = _ai_signal(result)
        result["quality"] = _rsi_score(daily_rsi, weekly_rsi, monthly_rsi, adx)
        return result
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
        return result


def start_scan():
    with STATE_LOCK:
        if SCAN_STATE["status"] == "running":
            return False
        SCAN_STATE["status"] = "running"
        SCAN_STATE["total"] = len(NIFTY_100)
        SCAN_STATE["results"] = []
        SCAN_STATE["error_symbols"] = []
        SCAN_STATE["scanned"] = 0
        SCAN_STATE["matched"] = 0
        SCAN_STATE["errors"] = 0
        SCAN_STATE["started_at"] = time.time()
        SCAN_STATE["finished_at"] = None
    thread = threading.Thread(target=_scan_worker, daemon=True)
    thread.start()
    return True


def _scan_worker():
    try:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            futures = {pool.submit(analyze_symbol, sym): sym for sym in NIFTY_100}
            for future in as_completed(futures):
                out = future.result()
                with STATE_LOCK:
                    if out is None:
                        SCAN_STATE["scanned"] += 1
                        continue
                    if "error" in out and out.get("error"):
                        SCAN_STATE["errors"] += 1
                        SCAN_STATE["error_symbols"].append(out["symbol"])
                    else:
                        SCAN_STATE["matched"] += 1
                        SCAN_STATE["results"].append(out)
                    SCAN_STATE["scanned"] += 1
    finally:
        with STATE_LOCK:
            SCAN_STATE["status"] = "complete"
            SCAN_STATE["finished_at"] = time.time()


def get_state():
    with STATE_LOCK:
        return {
            "status": SCAN_STATE["status"],
            "total": SCAN_STATE["total"],
            "scanned": SCAN_STATE["scanned"],
            "matched": SCAN_STATE["matched"],
            "errors": SCAN_STATE["errors"],
            "error_symbols": list(SCAN_STATE["error_symbols"]),
            "started_at": SCAN_STATE["started_at"],
            "finished_at": SCAN_STATE["finished_at"],
            "results": sorted(
                SCAN_STATE["results"], key=lambda r: (r.get("ai", {}).get("score", 0), r.get("change_pct", 0)), reverse=True
            ),
        }
