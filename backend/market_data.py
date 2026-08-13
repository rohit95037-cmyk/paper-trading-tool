import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
import pandas as pd

YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}

MAX_RETRIES = 3
RETRY_BACKOFF = 1.5
TIMEOUT = 15


def nse_symbol(symbol):
    if "." in symbol or symbol.startswith("^"):
        return symbol
    return f"{symbol}.NS"


IST = ZoneInfo("Asia/Kolkata")


def is_market_open(now=None):
    if now is None:
        now = datetime.now(IST)
    if now.weekday() >= 5:
        return False
    minutes = now.hour * 60 + now.minute
    return 555 <= minutes <= 930


def _get_chart_json(symbol, range_, interval):
    url = YAHOO_CHART_URL.format(symbol=nse_symbol(symbol))
    params = {
        "range": range_,
        "interval": interval,
        "includePrePost": "false",
        "events": "div,splits",
        "useYfid": "true",
    }
    last_err = None
    for attempt in range(MAX_RETRIES):
        try:
            resp = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
            if resp.status_code == 200:
                data = resp.json()
                if data.get("chart") and data["chart"].get("result"):
                    return data["chart"]["result"][0]
                if data.get("chart") and data["chart"].get("error"):
                    raise ValueError(str(data["chart"]["error"].get("description", "chart error")))
            elif resp.status_code in (401, 403):
                raise PermissionError("blocked by provider")
            else:
                last_err = RuntimeError(f"HTTP {resp.status_code}")
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        time.sleep(RETRY_BACKOFF * (attempt + 1))
    raise last_err or RuntimeError("failed to fetch chart")


def _df_from_chart(result):
    if not result or "timestamp" not in result:
        raise ValueError("no data returned")
    ts = result["timestamp"]
    quote = result["indicators"]["quote"][0]
    adjclose = None
    if result["indicators"].get("adjclose"):
        adjclose = result["indicators"]["adjclose"][0].get("adjclose")
    df = pd.DataFrame(
        {
            "timestamp": ts,
            "open": quote.get("open"),
            "high": quote.get("high"),
            "low": quote.get("low"),
            "close": quote.get("close"),
            "volume": quote.get("volume"),
            "adjclose": adjclose if adjclose else quote.get("close"),
        }
    )
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="s", utc=True)
    df = df.set_index("timestamp")
    df = df.dropna(subset=["close"])
    return df


def fetch_daily_history(symbol, years=1):
    range_map = {1: "1y", 2: "2y", 3: "3y"}
    range_ = range_map.get(years, "1y")
    result = _get_chart_json(symbol, range_, "1d")
    return _df_from_chart(result)


def fetch_daily_package(symbol, years=2):
    range_map = {1: "1y", 2: "2y", 3: "3y"}
    range_ = range_map.get(years, "1y")
    result = _get_chart_json(symbol, range_, "1d")
    df = _df_from_chart(result)
    meta = result.get("meta", {})
    close = float(meta.get("regularMarketPrice") or df["close"].iloc[-1])
    prev_close = float(df["close"].iloc[-2]) if len(df) > 1 else float(meta.get("chartPreviousClose") or close)
    change = close - prev_close
    change_pct = (change / prev_close * 100.0) if prev_close else 0.0
    quote = {
        "price": round(close, 2),
        "prev_close": round(prev_close, 2),
        "change": round(change, 2),
        "change_pct": round(change_pct, 2),
        "day_high": round(float(meta.get("regularMarketDayHigh") or df["high"].max()), 2),
        "day_low": round(float(meta.get("regularMarketDayLow") or df["low"].min()), 2),
        "last_price_time": int(meta.get("regularMarketTime") or int(df.index[-1].timestamp())),
    }
    return df, quote


def fetch_live_quote(symbol):
    result = _get_chart_json(symbol, "1d", "1m")
    meta = result.get("meta", {})
    df = _df_from_chart(result)
    df_min = df[df.index >= (df.index.max() - pd.Timedelta(minutes=5))]
    close = float(meta.get("regularMarketPrice") or df["close"].iloc[-1])
    prev_close = float(meta.get("chartPreviousClose") or meta.get("previousClose") or 0.0)
    ts = meta.get("regularMarketTime") or int(df.index[-1].timestamp())
    change = close - prev_close
    change_pct = (change / prev_close * 100.0) if prev_close else 0.0
    day_high = float(meta.get("regularMarketDayHigh") or df["high"].max())
    day_low = float(meta.get("regularMarketDayLow") or df["low"].min())
    return {
        "price": round(close, 2),
        "prev_close": round(prev_close, 2),
        "change": round(change, 2),
        "change_pct": round(change_pct, 2),
        "day_high": round(day_high, 2),
        "day_low": round(day_low, 2),
        "last_price_time": int(ts),
        "last_min_price": round(float(df_min["close"].iloc[-1]), 2) if not df_min.empty else round(close, 2),
    }


def compute_rsi_series(closes, period=14):
    closes = pd.Series(closes, dtype="float64")
    if len(closes) < period + 1:
        return None
    delta = closes.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, 1e-12)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi


def last_rsi(closes, period=14):
    rsi = compute_rsi_series(closes, period)
    if rsi is None or len(rsi) == 0:
        return None
    return round(float(rsi.iloc[-1]), 2)


def resample_daily(df, rule):
    ohlc = df["close"].resample(rule).agg(["first", "last", "min", "max"])
    return ohlc["last"].dropna()


def compute_timeframe_rsis(df):
    daily_rsi = last_rsi(df["close"])
    weekly = resample_daily(df, "W-FRI")
    weekly_rsi = last_rsi(weekly) if len(weekly) > 14 else None
    monthly = resample_daily(df, "ME")
    monthly_rsi = last_rsi(monthly) if len(monthly) > 14 else None
    return daily_rsi, weekly_rsi, monthly_rsi


def compute_adx_series(df, period=14):
    high = df["high"].astype("float64")
    low = df["low"].astype("float64")
    close = df["close"].astype("float64")

    tr = pd.concat(
        [
            high - low,
            (high - close.shift()).abs(),
            (low - close.shift()).abs(),
        ],
        axis=1,
    ).max(axis=1)

    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(
        ((up_move > down_move) & (up_move > 0)) * up_move, index=df.index
    ).fillna(0.0)
    minus_dm = pd.Series(
        ((down_move > up_move) & (down_move > 0)) * down_move, index=df.index
    ).fillna(0.0)

    def wilder(series):
        return series.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()

    atr = wilder(tr)
    plus_di = 100.0 * wilder(plus_dm) / atr.replace(0, 1e-12)
    minus_di = 100.0 * wilder(minus_dm) / atr.replace(0, 1e-12)
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, 1e-12)
    adx = wilder(dx)
    return adx


def last_adx(df, period=14):
    adx = compute_adx_series(df, period)
    if adx is None or len(adx.dropna()) == 0:
        return None
    return round(float(adx.dropna().iloc[-1]), 2)


def sma(closes, period):
    s = pd.Series(closes, dtype="float64")
    if len(s) < period:
        return None
    return round(float(s.rolling(period).mean().iloc[-1]), 2)


def high_low_range(df):
    year_high = round(float(df["high"].max()), 2)
    year_low = round(float(df["low"].min()), 2)
    close = float(df["close"].iloc[-1])
    return year_high, year_low, round(close, 2)


def fetch_quotes_batch(symbols, max_workers=10):
    out = {}
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(fetch_live_quote, s): s for s in symbols}
        for future in as_completed(futures):
            sym = futures[future]
            try:
                out[sym] = future.result()
            except Exception:  # noqa: BLE001
                continue
    return out


def fetch_analysis(symbol, years=2):
    df, quote = fetch_daily_package(symbol, years=years)
    daily_rsi, weekly_rsi, monthly_rsi = compute_timeframe_rsis(df)
    adx = last_adx(df)
    return {
        "symbol": symbol,
        **quote,
        "rsi_daily": daily_rsi,
        "rsi_weekly": weekly_rsi,
        "rsi_monthly": monthly_rsi,
        "adx": adx,
        "sma20": sma(df["close"], 20),
        "sma50": sma(df["close"], 50),
        "year_high": round(float(df["high"].max()), 2),
        "year_low": round(float(df["low"].min()), 2),
        "name": None,
    }


def rsi_strategy_signal(daily_rsi):
    if daily_rsi is None:
        return {"signal": "NEUTRAL", "label": "No Data", "reason": "Insufficient history"}
    if daily_rsi < 35:
        return {
            "signal": "BUY",
            "label": "Buy Zone",
            "reason": f"Daily RSI {daily_rsi} below 35 — oversold, potential reversal entry",
        }
    if daily_rsi < 50:
        return {
            "signal": "BUY",
            "label": "Accumulate",
            "reason": f"Daily RSI {daily_rsi} in 35-50 — early accumulation area",
        }
    if daily_rsi <= 60:
        return {
            "signal": "HOLD",
            "label": "Hold / Watch",
            "reason": f"Daily RSI {daily_rsi} in 50-60 — momentum building, wait for pullback",
        }
    if daily_rsi < 70:
        return {
            "signal": "HOLD",
            "label": "Hold / Trim",
            "reason": f"Daily RSI {daily_rsi} in 60-70 — strong but watch for exhaustion",
        }
    return {
        "signal": "SELL",
        "label": "Sell / Book Profit",
        "reason": f"Daily RSI {daily_rsi} above 70 — overbought, book profits",
    }
