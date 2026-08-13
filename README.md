# India Stock Market Trading AI

A web-based **stock scanner + paper trading platform** for the Indian equity market (NSE). It scans the NIFTY 100 universe for momentum candidates using RSI and ADX, tracks the market's top gainers/losers along with live index prices, and lets you paper trade any NSE stock with a virtual ₹1,00,000 deposit.

All market data comes from **Yahoo Finance** (NSE spot prices, `.NS` symbols). No real money is involved.

---

## Features

- **NIFTY 100 Momentum Scanner** — scans 119 large-cap stocks and flags candidates that are pulling back to a daily RSI pivot zone while the longer-term trend stays strong.
- **Gainers & Losers** — top 7 gainers and top 7 losers of the NIFTY 100, updated live.
- **Index Prices** — NIFTY 50, BANK NIFTY and NIFTY Futures cards with price and % change.
- **Paper Trading** — buy / sell any NSE stock (searchable list of 591 stocks, plus arbitrary NSE symbols).
- **Market & Limit Orders** — market orders fill at the current price during market hours; limit orders fill immediately when the price condition is met or stay **pending** (even when the market is closed) and fill automatically when price hits.
- **Portfolio Tracking** — cash balance, holdings, invested value, market value, total equity and realized/unrealized P&L.
- **Realistic Charges** — brokerage, exchange fee, and STT are applied to every trade.
- **Strategy Signals** — each stock's ticket shows an RSI-based buy/hold/sell signal with reasons.

---

## Scanner Criteria

The scanner is built around a **"pullback in an uptrend"** setup. A stock qualifies only if **all** of these are true:

| Timeframe | RSI Filter | Meaning |
|---|---|---|
| **Daily RSI** | **50 – 52** | Stock is pulling back to a neutral pivot zone (not overbought, not broken down) |
| **Weekly RSI** | **> 60** | Intermediate trend is strong |
| **Monthly RSI** | **> 60** | Long-term trend is bullish |
| **ADX (14)** | **> 25** | A strong trend is in force (not a sideways market) |

RSI is computed with **Wilder's smoothing** over a **14-period** window on daily, weekly (Friday-resampled) and monthly (month-end-resampled) closes.

Each qualifying stock also gets an **AI-style signal summary** that combines momentum (RSI levels), trend (price vs SMA 20/50) and strength (distance from 52-week high/low), plus an outlook label (`Strong Momentum`, `Watchlist`, `Early Signal`, `Emerging`).

> The exact thresholds live in `backend/scanner.py` (`DAILY_RSI_MIN`, `DAILY_RSI_MAX`, `WEEKLY_RSI_MIN`, `MONTHLY_RSI_MIN`, `ADX_MIN`) and are exposed via `GET /api/filters`.

---

## How Trading Works

### Order types

- **Market order** — during market hours (Mon–Fri 09:15–15:30 IST) it fills at the current price. Outside market hours it is placed as a pending order.
- **Limit order** — fills immediately if the limit price is satisfied by the current price; otherwise it stays pending.
  - A buy limit **below** the LTP stays pending until price drops to your limit.
  - A sell limit **above** the LTP stays pending until price rises to your limit.

Pending orders are re-checked every **15 seconds** by a background worker **during market hours** and fill automatically when the market price hits the limit.

### Charges applied per trade

| Charge | Rate |
|---|---|
| Brokerage | ₹20 per order |
| Exchange fee | 0.03% of trade value |
| STT (buy) | 0.025% |
| STT (sell) | 0.10% |

### Safety rules

- Pending **buy** orders escrow the worst-case cost (limit × qty + charges) so you can't overspend.
- Pending **sell** orders block those shares so you can't oversell.
- Orders can be cancelled (refunds escrow); pending orders are released/cancelled on account reset.
- Trading is validated against real NSE prices — an invalid ticker is rejected with a clear error.

### Account

- Virtual deposit of **₹1,00,000** (`INITIAL_CASH` in `backend/portfolio.py`).
- State is persisted to `backend/portfolio.json` so it survives server restarts.
- The **Reset Account** button restores the full ₹1,00,000.

---

## Architecture

```
┌─────────────────────┐     HTTP (same origin)     ┌──────────────────────┐
│      Frontend       │ ─────────────────────────▶ │       Backend        │
│  (index.html + app) │ ◀───────────────────────── │   Flask (app.py)     │
│  plain JS + CSS     │        /api/* JSON         │      port 5000       │
└─────────────────────┘                            └──────────┬───────────┘
                                                               │
                                          ┌────────────────────┼────────────────────┐
                                          ▼                    ▼                    ▼
                                   ┌────────────┐      ┌──────────────┐     ┌──────────────┐
                                   │  scanner   │      │ market_data  │     │  portfolio   │
                                   │  RSI/ADX   │      │ Yahoo Finance│     │ orders/trades│
                                   │  filters   │      │ RSI/ADX/SMA  │     │ charges      │
                                   └────────────┘      └──────────────┘     └──────────────┘
```

- **`backend/app.py`** — Flask server: REST API, gainers/indices cache, and the background order-fill worker thread.
- **`backend/market_data.py`** — Yahoo Finance client (`.NS` symbols, browser User-Agent, retry/backoff), Wilder RSI (D/W/M), ADX, SMA, quote batching.
- **`backend/scanner.py`** — parallel NIFTY 100 scanner (10 threads) that applies the RSI/ADX filters and generates AI summaries.
- **`backend/portfolio.py`** — paper-trading engine: cash, holdings, orders, trades, escrow, charges, P&L, reset.
- **`backend/symbols.py`** — the NIFTY 100 symbol list (119 symbols).
- **`backend/nse_master.py`** — 591 NSE stocks with company names (searchable universe).
- **`frontend/`** — single-page UI (plain HTML/CSS/JS, no build step) with tabs: Scanner, Gainers & Losers, Trade, Portfolio, Orders, History.

---

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/scan` | Start a scan of the NIFTY 100 |
| `GET` | `/api/scan/status` | Scan progress, matched candidates, results |
| `GET` | `/api/filters` | Current scanner criteria |
| `GET` | `/api/watchlist` | 591 NSE stocks + names |
| `GET` | `/api/quotes?symbols=A,B` | Live quotes (price, change, day high/low) |
| `GET` | `/api/indicators/<symbol>` | RSI D/W/M, ADX, SMAs, 52-week range, strategy signal |
| `GET` | `/api/gainers` | Top 7 gainers & losers of NIFTY 100 |
| `GET` | `/api/indices` | NIFTY 50, BANK NIFTY, NIFTY futures prices |
| `GET` | `/api/account` | Cash, holdings, market value, P&L |
| `POST` | `/api/trade` | Place a buy/sell order `{action, symbol, qty, price}` |
| `GET` | `/api/orders` | Order book |
| `POST` | `/api/orders/cancel` | Cancel a pending order `{id}` |
| `GET` | `/api/trades` | Trade history |
| `POST` | `/api/reset` | Reset account to ₹1,00,000 |

---

## Setup & Run

Requirements: **Python 3.10+**.

```bash
# 1. Install dependencies
pip install -r backend/requirements.txt

# 2. Start the app (serves frontend + API on port 5000)
./start.sh
# or
cd backend && python3 app.py
```

Open **http://localhost:5000** in your browser.

> The frontend is served directly by Flask (no Node.js build step). In the online preview environment the frontend and backend share the same origin, so no CORS configuration is needed.

---

## Project Structure

```
.
├── backend/
│   ├── app.py            # Flask server + API routes + order-fill worker
│   ├── market_data.py    # Yahoo Finance client, RSI/ADX/SMA indicators
│   ├── scanner.py        # NIFTY 100 momentum scanner
│   ├── portfolio.py      # Paper-trading engine
│   ├── symbols.py        # NIFTY 100 symbols
│   ├── nse_master.py     # 591 NSE stocks with names
│   ├── requirements.txt
│   └── portfolio.json    # Runtime account state (auto-generated)
├── frontend/
│   ├── index.html        # Single-page UI (6 tabs, order modal)
│   ├── app.js            # All frontend logic
│   └── style.css         # Dark theme
├── start.sh              # Launcher script
└── README.md
```

---

## Notes & Disclaimer

- **NIFTY Futures** on the index strip is displayed as the NIFTY spot value — Yahoo Finance has delisted the NIFTY futures feed, so a spot proxy is shown with an "≈ spot" note.
- Data is from Yahoo Finance and can be delayed; the scanner is best used as a screening aid, not an investment recommendation.
- **Paper trading only** — virtual money, educational use. Not investment advice.
