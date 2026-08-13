import json
import os
import threading
import time

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
PORTFOLIO_FILE = os.path.join(BACKEND_DIR, "portfolio.json")

INITIAL_CASH = 100000.0
BROKERAGE = 20.0
EXCHANGE_FEE_RATE = 0.0003
STT_BUY_RATE = 0.00025
STT_SELL_RATE = 0.001

LOCK = threading.Lock()


def _new_portfolio():
    return {
        "cash": INITIAL_CASH,
        "holdings": {},
        "orders": [],
        "trades": [],
        "created_at": int(time.time()),
    }


def _load():
    if os.path.exists(PORTFOLIO_FILE):
        try:
            with open(PORTFOLIO_FILE, "r") as fh:
                pf = json.load(fh)
            if "orders" not in pf:
                pf["orders"] = []
            return pf
        except Exception:  # noqa: BLE001
            pass
    return _new_portfolio()


def _save(pf):
    with open(PORTFOLIO_FILE, "w") as fh:
        json.dump(pf, fh, indent=2)


def get_account():
    return _load()


def get_orders():
    return _load().get("orders", [])


def compute_charges(action, value):
    brokerage = BROKERAGE
    exchange = value * EXCHANGE_FEE_RATE
    stt = value * (STT_SELL_RATE if action == "SELL" else STT_BUY_RATE)
    return round(brokerage + exchange + stt, 2)


def _next_id(items):
    return (items[-1]["id"] + 1) if items else 1


def _apply_fill(pf, order, fill_price):
    value = round(order["qty"] * fill_price, 2)
    charges = compute_charges(order["action"], value)

    if order["action"] == "BUY":
        actual_cost = round(value + charges, 2)
        refund = round(order.get("escrow", actual_cost) - actual_cost, 2)
        if refund > 0:
            pf["cash"] = round(pf["cash"] + refund, 2)
        holding = pf["holdings"].get(order["symbol"])
        if holding:
            total_qty = holding["qty"] + order["qty"]
            holding["avg_price"] = round(
                (holding["avg_price"] * holding["qty"] + value) / total_qty, 2
            )
            holding["qty"] = total_qty
            holding["last_price"] = round(fill_price, 2)
        else:
            pf["holdings"][order["symbol"]] = {
                "qty": order["qty"],
                "avg_price": round(fill_price, 2),
                "last_price": round(fill_price, 2),
            }
        realized_pl = None
    else:
        proceeds = round(value - charges, 2)
        holding = pf["holdings"].get(order["symbol"])
        realized_pl = None
        if holding:
            realized_pl = round((fill_price - holding["avg_price"]) * order["qty"], 2)
            holding["qty"] -= order["qty"]
            holding["last_price"] = round(fill_price, 2)
            if holding["qty"] == 0:
                del pf["holdings"][order["symbol"]]
        pf["cash"] = round(pf["cash"] + proceeds, 2)

    order["status"] = "filled"
    order["filled_price"] = round(fill_price, 2)
    order["filled_time"] = int(time.time())
    order["charges"] = charges

    pf["trades"].append(
        {
            "id": _next_id(pf["trades"]),
            "time": order["filled_time"],
            "action": order["action"],
            "symbol": order["symbol"],
            "qty": order["qty"],
            "price": order["filled_price"],
            "value": value,
            "charges": charges,
            "realized_pl": realized_pl,
        }
    )


def place_order(action, symbol, qty, limit_price, last_price, market_open):
    action = action.upper()
    if action not in ("BUY", "SELL"):
        return None, "Invalid action"
    if qty <= 0:
        return None, "Quantity must be positive"
    if limit_price <= 0:
        return None, "Price must be positive"

    with LOCK:
        pf = _load()

        if action == "BUY":
            escrow = round(qty * limit_price + compute_charges("BUY", qty * limit_price), 2)
            blocked = sum(
                o["qty"] * o["limit_price"] + compute_charges("BUY", o["qty"] * o["limit_price"])
                for o in pf["orders"]
                if o["symbol"] == symbol and o["action"] == "BUY" and o["status"] == "pending"
            )
            if escrow + blocked > pf["cash"]:
                return None, (
                    f"Insufficient cash. Needed ₹{escrow:,.2f}, "
                    f"available ₹{max(pf['cash'] - blocked, 0):,.2f}"
                )
        else:
            holding = pf["holdings"].get(symbol)
            blocked_qty = sum(
                o["qty"]
                for o in pf["orders"]
                if o["symbol"] == symbol and o["action"] == "SELL" and o["status"] == "pending"
            )
            available = (holding["qty"] if holding else 0) - blocked_qty
            if qty > available:
                return None, f"Insufficient holdings. Available {available} qty"

        order = {
            "id": _next_id(pf["orders"]),
            "time": int(time.time()),
            "action": action,
            "symbol": symbol,
            "qty": qty,
            "limit_price": round(limit_price, 2),
            "status": "pending",
            "filled_price": None,
            "filled_time": None,
            "charges": None,
        }

        if action == "BUY":
            pf["cash"] = round(pf["cash"] - escrow, 2)
            order["escrow"] = escrow

        immediate = (
            market_open
            and last_price is not None
            and (
                (action == "BUY" and last_price <= limit_price)
                or (action == "SELL" and last_price >= limit_price)
            )
        )
        if immediate:
            fill_price = last_price if last_price > 0 else limit_price
            _apply_fill(pf, order, fill_price)
            order["filled_at_open"] = True
        else:
            order["filled_at_open"] = False

        pf["orders"].append(order)
        _save(pf)
        return order, None


def cancel_order(order_id):
    with LOCK:
        pf = _load()
        for order in pf["orders"]:
            if order["id"] == order_id:
                if order["status"] != "pending":
                    return None, "Only pending orders can be cancelled"
                order["status"] = "cancelled"
                order["cancelled_time"] = int(time.time())
                if order["action"] == "BUY":
                    pf["cash"] = round(pf["cash"] + order.get("escrow", 0), 2)
                _save(pf)
                return order, None
        return None, "Order not found"


def process_pending_orders(price_map):
    filled = []
    with LOCK:
        pf = _load()
        for order in pf["orders"]:
            if order["status"] != "pending":
                continue
            price = price_map.get(order["symbol"], {}).get("price")
            if price is None:
                continue
            if order["action"] == "BUY" and price <= order["limit_price"]:
                _apply_fill(pf, order, price)
                filled.append(order)
            elif order["action"] == "SELL" and price >= order["limit_price"]:
                _apply_fill(pf, order, price)
                filled.append(order)
        if filled:
            _save(pf)
    return filled


def reset_account():
    with LOCK:
        _save(_new_portfolio())
    return get_account()
