import os
import threading
import time

from flask import Flask, jsonify, request, send_from_directory

from scanner import start_scan, get_state
import portfolio
from market_data import (
    fetch_quotes_batch,
    fetch_analysis,
    rsi_strategy_signal,
    is_market_open,
)
from nse_master import NSE_STOCKS
from symbols import NIFTY_100

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.join(os.path.dirname(BACKEND_DIR), "frontend")

app = Flask(__name__, static_folder=None)

PORT = int(os.environ.get("PORT", 5000))

GAINERS_CACHE = {"data": None, "ts": 0}
GAINERS_LOCK = threading.Lock()
GAINERS_TTL = 90

INDICES_CACHE = {"data": None, "ts": 0}
INDICES_LOCK = threading.Lock()
INDICES_TTL = 60


# ------------------------------------------------------------------ scanner


@app.route("/api/scan", methods=["POST"])
def trigger_scan():
    started = start_scan()
    return jsonify({"ok": True, "started": started})


@app.route("/api/scan/status", methods=["GET"])
def scan_status():
    state = get_state()
    elapsed = None
    if state.get("started_at"):
        elapsed = round(time.time() - state["started_at"], 1)
    state["elapsed"] = elapsed
    for r in state.get("results", []):
        r.setdefault("name", NSE_STOCKS.get(r.get("symbol"), ""))
    return jsonify(state)


@app.route("/api/filters", methods=["GET"])
def filters():
    return jsonify(
        {
            "daily_rsi": [50, 52],
            "daily_rsi_note": "pivot zone around 50-52",
            "weekly_rsi_min": 60,
            "monthly_rsi_min": 60,
            "adx_min": 25,
            "period": 14,
        }
    )


# ------------------------------------------------------------------ market


@app.route("/api/watchlist", methods=["GET"])
def watchlist():
    return jsonify({"total": len(NSE_STOCKS), "stocks": NSE_STOCKS})


@app.route("/api/quotes", methods=["GET"])
def quotes():
    symbols = request.args.get("symbols", "")
    symbol_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    symbol_list = symbol_list[:15]
    result = fetch_quotes_batch(symbol_list)
    return jsonify({"quotes": result})


@app.route("/api/indicators/<symbol>", methods=["GET"])
def indicators(symbol):
    symbol = symbol.upper()
    try:
        analysis = fetch_analysis(symbol)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 404
    analysis["name"] = NSE_STOCKS.get(symbol, "")
    analysis["strategy"] = rsi_strategy_signal(analysis["rsi_daily"])
    analysis["market_open"] = is_market_open()
    return jsonify(analysis)


@app.route("/api/gainers", methods=["GET"])
def gainers():
    with GAINERS_LOCK:
        if GAINERS_CACHE["data"] and time.time() - GAINERS_CACHE["ts"] < GAINERS_TTL:
            return jsonify(GAINERS_CACHE["data"])

    quotes = fetch_quotes_batch(NIFTY_100, max_workers=12)
    rows = []
    for sym, q in quotes.items():
        rows.append(
            {
                "symbol": sym,
                "name": NSE_STOCKS.get(sym, ""),
                "price": q["price"],
                "change": q["change"],
                "change_pct": q["change_pct"],
            }
        )
    rows.sort(key=lambda r: r["change_pct"], reverse=True)
    data = {
        "gainers": rows[:7],
        "losers": sorted(rows, key=lambda r: r["change_pct"])[:7],
        "as_of": int(time.time()),
        "scanned": len(rows),
        "market_open": is_market_open(),
    }
    with GAINERS_LOCK:
        GAINERS_CACHE["data"] = data
        GAINERS_CACHE["ts"] = time.time()
    return jsonify(data)


@app.route("/api/indices", methods=["GET"])
def indices():
    with INDICES_LOCK:
        if INDICES_CACHE["data"] and time.time() - INDICES_CACHE["ts"] < INDICES_TTL:
            return jsonify(INDICES_CACHE["data"])

    quotes = fetch_quotes_batch(["^NSEI", "^NSEBANK"])
    items = []
    nifty = quotes.get("^NSEI")
    bank = quotes.get("^NSEBANK")
    if nifty:
        items.append(
            {
                "key": "nifty",
                "label": "NIFTY 50",
                "price": nifty["price"],
                "change": nifty["change"],
                "change_pct": nifty["change_pct"],
                "note": None,
            }
        )
        items.append(
            {
                "key": "nifty_fut",
                "label": "NIFTY FUTURES",
                "price": nifty["price"],
                "change": nifty["change"],
                "change_pct": nifty["change_pct"],
                "note": "≈ NIFTY spot · futures feed unavailable",
            }
        )
    if bank:
        items.append(
            {
                "key": "banknifty",
                "label": "BANK NIFTY",
                "price": bank["price"],
                "change": bank["change"],
                "change_pct": bank["change_pct"],
                "note": None,
            }
        )
    data = {
        "indices": items,
        "as_of": int(time.time()),
        "market_open": is_market_open(),
    }
    with INDICES_LOCK:
        INDICES_CACHE["data"] = data
        INDICES_CACHE["ts"] = time.time()
    return jsonify(data)


# ------------------------------------------------------------------ trading


@app.route("/api/account", methods=["GET"])
def account():
    pf = portfolio.get_account()
    holdings = pf.get("holdings", {})
    orders = pf.get("orders", [])
    held_symbols = list(holdings.keys())
    quotes = fetch_quotes_batch(held_symbols) if held_symbols else {}

    blocked_by_symbol = {}
    for o in orders:
        if o["action"] == "SELL" and o["status"] == "pending":
            blocked_by_symbol[o["symbol"]] = blocked_by_symbol.get(o["symbol"], 0) + o["qty"]

    holdings_out = []
    invested = 0.0
    market_value = 0.0
    for sym in held_symbols:
        h = holdings[sym]
        q = quotes.get(sym)
        last = q["price"] if q else h.get("last_price", h["avg_price"])
        invest = h["avg_price"] * h["qty"]
        mv = last * h["qty"]
        invested += invest
        market_value += mv
        holdings_out.append(
            {
                "symbol": sym,
                "name": NSE_STOCKS.get(sym, ""),
                "qty": h["qty"],
                "available_qty": h["qty"] - blocked_by_symbol.get(sym, 0),
                "avg_price": h["avg_price"],
                "last_price": round(last, 2),
                "invested": round(invest, 2),
                "current_value": round(mv, 2),
                "pnl": round(mv - invest, 2),
                "pnl_pct": round((mv - invest) / invest * 100, 2) if invest else 0,
                "day_change_pct": q["change_pct"] if q else None,
            }
        )

    holdings_out.sort(key=lambda x: x["current_value"], reverse=True)
    realized = round(sum((t.get("realized_pl") or 0) for t in pf.get("trades", [])), 2)
    pending_buy_escrow = round(
        sum(o.get("escrow", 0) for o in orders if o["action"] == "BUY" and o["status"] == "pending"),
        2,
    )
    cash = pf.get("cash", portfolio.INITIAL_CASH)
    available_cash = round(cash - pending_buy_escrow, 2)
    total_value = round(cash + market_value, 2)

    return jsonify(
        {
            "cash": round(cash, 2),
            "available_cash": available_cash,
            "blocked_cash": pending_buy_escrow,
            "invested": round(invested, 2),
            "market_value": round(market_value, 2),
            "total_value": total_value,
            "total_pnl": round(total_value - portfolio.INITIAL_CASH, 2),
            "total_pnl_pct": round(
                (total_value - portfolio.INITIAL_CASH) / portfolio.INITIAL_CASH * 100, 2
            ),
            "realized_pnl": realized,
            "unrealized_pnl": round(market_value - invested, 2),
            "initial_cash": portfolio.INITIAL_CASH,
            "pending_orders": len(
                [o for o in orders if o["status"] == "pending"]
            ),
            "holdings": holdings_out,
        }
    )


@app.route("/api/trade", methods=["POST"])
def trade():
    data = request.get_json(force=True) or {}
    action = str(data.get("action", "")).upper()
    symbol = str(data.get("symbol", "")).upper()
    qty = int(data.get("qty", 0) or 0)
    limit_price = float(data.get("price", 0) or 0)

    try:
        analysis = fetch_analysis(symbol)
        last_price = analysis["price"]
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": f"Could not fetch live price for {symbol}: {exc}"}), 502

    market_open = is_market_open()
    order, error = portfolio.place_order(action, symbol, qty, limit_price, last_price, market_open)
    if error:
        return jsonify({"ok": False, "error": error}), 400

    return jsonify(
        {
            "ok": True,
            "order": order,
            "executed_price": order.get("filled_price"),
            "market_open": market_open,
            "filled": order["status"] == "filled",
            "account": portfolio.get_account(),
        }
    )


@app.route("/api/orders", methods=["GET"])
def orders():
    order_list = list(reversed(portfolio.get_orders()))
    for o in order_list:
        o["name"] = NSE_STOCKS.get(o["symbol"], "")
    return jsonify({"orders": order_list})


@app.route("/api/orders/cancel", methods=["POST"])
def cancel_order():
    data = request.get_json(force=True) or {}
    order_id = int(data.get("id", 0) or 0)
    order, error = portfolio.cancel_order(order_id)
    if error:
        return jsonify({"ok": False, "error": error}), 400
    return jsonify({"ok": True, "order": order, "account": portfolio.get_account()})


@app.route("/api/trades", methods=["GET"])
def trades():
    pf = portfolio.get_account()
    trade_list = list(reversed(pf.get("trades", [])))
    for t in trade_list:
        t["name"] = NSE_STOCKS.get(t["symbol"], "")
    return jsonify({"trades": trade_list})


@app.route("/api/reset", methods=["POST"])
def reset():
    pf = portfolio.reset_account()
    return jsonify({"ok": True, "account": pf})


# ------------------------------------------------------------------ order fill worker


def _order_worker():
    while True:
        time.sleep(15)
        try:
            if not is_market_open():
                continue
            pending = [o for o in portfolio.get_orders() if o["status"] == "pending"]
            if not pending:
                continue
            symbols = list({o["symbol"] for o in pending})
            quotes = fetch_quotes_batch(symbols, max_workers=8)
            portfolio.process_pending_orders(quotes)
        except Exception:  # noqa: BLE001
            continue


threading.Thread(target=_order_worker, daemon=True).start()


# ------------------------------------------------------------------ static


@app.route("/")
def index():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/<path:filename>")
def assets(filename):
    return send_from_directory(FRONTEND_DIR, filename)


if __name__ == "__main__":
    print(f" * India Stock Market Trading AI listening on http://0.0.0.0:{PORT}")
    app.run(host="0.0.0.0", port=PORT, threaded=True)
