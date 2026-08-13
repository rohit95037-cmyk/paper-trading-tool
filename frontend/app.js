const state = {
  polling: false,
  scanRunning: false,
  account: null,
  selectedSymbol: null,
  selectedAnalysis: null,
  watchlist: null,
  masterStocks: {},
  tradeHistory: [],
};

const $ = (id) => document.getElementById(id);
const REFRESH_INTERVAL = 300000;

// ---------------------------------------------------------------- helpers

function fmtPrice(v, dec = 2) {
  if (v === null || v === undefined || isNaN(v)) return "—";
  return Number(v).toLocaleString("en-IN", {
    minimumFractionDigits: dec,
    maximumFractionDigits: dec,
  });
}

function fmtMoney(v) {
  if (v === null || v === undefined || isNaN(v)) return "—";
  const sign = v < 0 ? "-" : "";
  return `${sign}₹${fmtPrice(Math.abs(v))}`;
}

function fmtTime(ts) {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleString("en-IN", {
    hour: "2-digit",
    minute: "2-digit",
    day: "2-digit",
    month: "short",
    timeZone: "Asia/Kolkata",
  });
}

function showToast(msg, type = "info") {
  const t = $("toast");
  t.textContent = msg;
  t.className = `toast show ${type}`;
  clearTimeout(t._timer);
  t._timer = setTimeout(() => (t.className = "toast"), 3200);
}

function pnlClass(v) {
  if (v === null || v === undefined || isNaN(v)) return "";
  return v >= 0 ? "chg-pos" : "chg-neg";
}

// ---------------------------------------------------------------- clock

function updateClock() {
  const now = new Date();
  $("clock").textContent = now.toLocaleTimeString("en-IN", {
    hour12: false,
    timeZone: "Asia/Kolkata",
  });
  updateMarketStatus(now);
}

function updateMarketStatus(now) {
  const ist = new Date(now.toLocaleString("en-US", { timeZone: "Asia/Kolkata" }));
  const day = ist.getDay();
  const minutes = ist.getHours() * 60 + ist.getMinutes();
  const open = day >= 1 && day <= 5 && minutes >= 555 && minutes <= 930;
  const el = $("marketStatus");
  const txt = $("marketStatusText");
  if (open) {
    el.className = "market-status open";
    txt.textContent = "Market Open";
  } else if (day === 0 || day === 6) {
    el.className = "market-status closed";
    txt.textContent = "Weekend Closed";
  } else {
    el.className = "market-status closed";
    txt.textContent = "Market Closed";
  }
}

// ---------------------------------------------------------------- tabs

function switchTab(name) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  document.querySelectorAll(".tab-panel").forEach((p) => (p.hidden = p.id !== `tab-${name}`));
  if (name === "movers") {
    loadGainers();
    loadIndices();
  }
  if (name === "portfolio") loadAccount();
  if (name === "orders") loadOrders();
  if (name === "history") loadTrades();
}

// ---------------------------------------------------------------- scanner

function rsiClass(rsi, kind) {
  if (rsi === null || rsi === undefined) return "rsi-neutral";
  if (kind === "daily") return rsi >= 50 && rsi <= 52 ? "rsi-band" : "rsi-neutral";
  return rsi > 60 ? "rsi-high" : "rsi-neutral";
}

function adxClass(adx) {
  if (adx === null || adx === undefined) return "rsi-neutral";
  return adx > 25 ? "rsi-high" : "rsi-neutral";
}

function renderResults(rows) {
  const body = $("resultsBody");
  $("resultCount").textContent = rows.length;
  $("emptyState").hidden = rows.length > 0;
  body.innerHTML = "";

  rows.forEach((r, i) => {
    const tr = document.createElement("tr");
    const chgClass = r.change_pct >= 0 ? "chg-pos" : "chg-neg";
    const chgSign = r.change_pct >= 0 ? "+" : "";
    const rangePos = r.year_high > r.year_low
      ? Math.min(100, Math.max(0, ((r.price - r.year_low) / (r.year_high - r.year_low)) * 100))
      : 0;
    const ai = r.ai || {};
    const outlookCls =
      ai.outlook === "overbought-risk" ? "outlook-overbought" : ai.outlook === "caution" ? "outlook-caution" : "";
    const labelCls =
      ai.label === "Strong Momentum" ? "signal-strong" : ai.label === "Watchlist" ? "signal-watch" : ai.label === "Early Signal" ? "signal-early" : "signal-emerging";

    tr.innerHTML = `
      <td class="rank-cell">${i + 1}</td>
      <td class="symbol-cell">${r.symbol}<div class="watch-name">${r.name || ""}</div></td>
      <td class="num price-cell">₹ ${fmtPrice(r.price)}</td>
      <td class="num ${chgClass}">${chgSign}${fmtPrice(r.change_pct)}%</td>
      <td class="num"><span class="rsi-pill ${rsiClass(r.rsi_daily, "daily")}">${fmtPrice(r.rsi_daily)}</span></td>
      <td class="num"><span class="rsi-pill ${rsiClass(r.rsi_weekly, "weekly")}">${fmtPrice(r.rsi_weekly)}</span></td>
      <td class="num"><span class="rsi-pill ${rsiClass(r.rsi_monthly, "monthly")}">${fmtPrice(r.rsi_monthly)}</span></td>
      <td class="num"><span class="rsi-pill ${adxClass(r.adx)}">${fmtPrice(r.adx)}</span></td>
      <td class="num sma-cell">${fmtPrice(r.sma20)}</td>
      <td class="num sma-cell">${fmtPrice(r.sma50)}</td>
      <td class="range-cell">
        <div>${fmtPrice(r.year_low)} – ${fmtPrice(r.year_high)}</div>
        <div class="range-bar"><div class="fill" style="width:${rangePos}%"></div></div>
      </td>
      <td><span class="signal-badge ${labelCls}">${ai.label || "—"}</span></td>
      <td class="ai-summary ${outlookCls}">${ai.summary || "—"}</td>
      <td><span class="action-link" data-sym="${r.symbol}">Trade</span></td>
    `;
    body.appendChild(tr);
  });

  body.querySelectorAll(".action-link").forEach((el) => {
    el.addEventListener("click", () => openTicket(el.dataset.sym));
  });
}

function updateProgress(status) {
  const pct = status.total ? Math.min(100, Math.round((status.scanned / status.total) * 100)) : 0;
  $("progressFill").style.width = pct + "%";
  if (status.status === "running") {
    $("progressText").textContent = `Scanning ${status.scanned}/${status.total} · ${pct}%`;
  } else if (status.status === "complete") {
    $("progressText").textContent = "Scan complete";
  } else {
    $("progressText").textContent = "Idle — press Refresh to scan";
  }
  const elapsed = status.elapsed ? `${status.elapsed}s` : "";
  $("scanStats").innerHTML = `
    <b>${status.matched}</b> candidates · <b>${status.errors}</b> errors
    · ${status.scanned}/${status.total} scanned${elapsed ? " · " + elapsed : ""}
  `;
  if (status.finished_at) {
    $("lastUpdated").textContent = "Last updated: " + fmtTime(status.finished_at);
  }
}

async function pollStatus() {
  if (state.polling) return;
  state.polling = true;
  try {
    const resp = await fetch("/api/scan/status");
    const status = await resp.json();
    state.scanRunning = status.status === "running";
    updateProgress(status);
    const rows = status.results || [];
    if (rows.length) renderResults(rows);
    $("refreshBtn").disabled = state.scanRunning;
    $("refreshBtn").classList.toggle("loading", state.scanRunning);
  } catch (e) {
    $("progressText").textContent = "Network error — retrying…";
  } finally {
    state.polling = false;
  }
}

async function startScan() {
  try {
    await fetch("/api/scan", { method: "POST" });
  } catch (e) {
    $("progressText").textContent = "Failed to start scan";
  }
}

// ---------------------------------------------------------------- account

async function loadAccount() {
  try {
    const resp = await fetch("/api/account");
    const acc = await resp.json();
    state.account = acc;
    const availCash = acc.available_cash != null ? acc.available_cash : acc.cash;
    $("balanceValue").textContent = fmtMoney(availCash);
    $("pCash").textContent = fmtMoney(availCash);
    $("pInvested").textContent = fmtMoney(acc.invested);
    $("pMv").textContent = fmtMoney(acc.market_value);
    $("pTotal").textContent = fmtMoney(acc.total_value);
    $("pTotalPnl").textContent = fmtMoney(acc.total_pnl);
    $("pTotalPnl").className = `sum-value ${pnlClass(acc.total_pnl)}`;
    $("pRealized").textContent = fmtMoney(acc.realized_pnl);
    $("pRealized").className = `sum-value ${pnlClass(acc.realized_pnl)}`;
    renderHoldings(acc.holdings || []);
    updateTicketOrder();
  } catch (e) {
    /* ignore transient */
  }
}

function renderHoldings(holdings) {
  const body = $("holdingsBody");
  $("holdCount").textContent = holdings.length;
  $("holdEmpty").hidden = holdings.length > 0;
  body.innerHTML = "";
  holdings.forEach((h) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="symbol-cell">${h.symbol}<div class="watch-name">${h.name || ""}</div></td>
      <td class="num">${h.qty}</td>
      <td class="num sma-cell">₹ ${fmtPrice(h.avg_price)}</td>
      <td class="num price-cell">₹ ${fmtPrice(h.last_price)}</td>
      <td class="num sma-cell">₹ ${fmtPrice(h.invested)}</td>
      <td class="num">₹ ${fmtPrice(h.current_value)}</td>
      <td class="num ${pnlClass(h.pnl)}">${h.pnl >= 0 ? "+" : ""}₹ ${fmtPrice(h.pnl)}</td>
      <td class="num ${pnlClass(h.pnl_pct)}">${h.pnl_pct >= 0 ? "+" : ""}${fmtPrice(h.pnl_pct)}%</td>
      <td><span class="action-link" data-sym="${h.symbol}">Trade</span></td>
    `;
    body.appendChild(tr);
  });
  body.querySelectorAll(".action-link").forEach((el) => {
    el.addEventListener("click", () => openTicket(el.dataset.sym));
  });
}

// ---------------------------------------------------------------- history

async function loadTrades() {
  try {
    const resp = await fetch("/api/trades");
    const data = await resp.json();
    state.tradeHistory = data.trades || [];
    $("tradeCount").textContent = state.tradeHistory.length;
    $("tradeEmpty").hidden = state.tradeHistory.length > 0;
    const body = $("tradesBody");
    body.innerHTML = "";
    state.tradeHistory.forEach((t) => {
      const tr = document.createElement("tr");
      const actionCls = t.action === "BUY" ? "chg-pos" : "chg-neg";
      tr.innerHTML = `
        <td>${fmtTime(t.time)}</td>
        <td><span class="signal-badge ${t.action === "BUY" ? "signal-strong" : "signal-watch"}">${t.action}</span></td>
        <td class="symbol-cell">${t.symbol}</td>
        <td class="watch-name">${t.name || ""}</td>
        <td class="num">${t.qty}</td>
        <td class="num price-cell">₹ ${fmtPrice(t.price)}</td>
        <td class="num">₹ ${fmtPrice(t.value)}</td>
        <td class="num sma-cell">₹ ${fmtPrice(t.charges)}</td>
        <td class="num ${t.realized_pl == null ? "sma-cell" : pnlClass(t.realized_pl)}">
          ${t.realized_pl == null ? "—" : (t.realized_pl >= 0 ? "+" : "") + "₹ " + fmtPrice(t.realized_pl)}
        </td>
      `;
      body.appendChild(tr);
    });
  } catch (e) {
    /* ignore */
  }
}

// ---------------------------------------------------------------- watchlist

async function loadWatchlist() {
  try {
    const resp = await fetch("/api/watchlist");
    const data = await resp.json();
    state.masterStocks = data.stocks || {};
    $("watchCount").textContent = data.total || 0;
    searchWatchlist("");
  } catch (e) {
    showToast("Failed to load watchlist", "error");
  }
}

let searchTimer = null;
function onSearch() {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => searchWatchlist($("watchSearch").value), 250);
}

async function searchWatchlist(query) {
  const q = (query || "").trim().toUpperCase();
  const entries = Object.entries(state.masterStocks);
  const filtered = q
    ? entries.filter(([sym, name]) => sym.includes(q) || name.toUpperCase().includes(q))
    : entries;
  const top = filtered.slice(0, 12);
  const symbols = top.map(([sym]) => sym);

  const body = $("watchlistBody");
  const qClean = q.replace(/[^A-Z0-9-]/g, "");
  const noMatch = filtered.length === 0;
  const showCustom = noMatch && qClean.length >= 2;
  const watchEmpty = $("watchEmpty");
  if (watchEmpty) watchEmpty.hidden = !(noMatch && !showCustom);
  if (noMatch && !showCustom) {
    body.innerHTML = "";
    return;
  }

  // render instantly, then refresh prices in background
  body.innerHTML = "";
  top.forEach(([sym, name]) => {
    const item = document.createElement("div");
    item.className = `watch-item ${state.selectedSymbol === sym ? "active" : ""}`;
    item.innerHTML = `
      <div>
        <div class="watch-sym">${sym}</div>
        <div class="watch-name">${name}</div>
      </div>
      <div class="watch-right">
        <div class="watch-price" data-price="${sym}">…</div>
        <div class="watch-chg" data-chg="${sym}"></div>
      </div>
    `;
    item.addEventListener("click", () => openTicket(sym));
    body.appendChild(item);
  });
  if (showCustom) {
    const item = document.createElement("div");
    item.className = "watch-item";
    item.innerHTML = `
      <div>
        <div class="watch-sym">${qClean}</div>
        <div class="watch-name">Not in list — search NSE directly</div>
      </div>
      <div class="watch-right"><span class="action-link">Trade</span></div>
    `;
    item.addEventListener("click", () => openTicket(qClean));
    body.appendChild(item);
  }

  if (!symbols.length) return;
  try {
    const r = await fetch(`/api/quotes?symbols=${symbols.join(",")}`);
    const quotes = (await r.json()).quotes || {};
    symbols.forEach((sym) => {
      const qu = quotes[sym] || {};
      const priceEl = body.querySelector(`[data-price="${sym}"]`);
      const chgEl = body.querySelector(`[data-chg="${sym}"]`);
      if (priceEl) priceEl.textContent = qu.price ? `₹ ${fmtPrice(qu.price)}` : "—";
      if (chgEl && qu.change_pct != null) {
        chgEl.textContent = `${qu.change_pct >= 0 ? "+" : ""}${fmtPrice(qu.change_pct)}%`;
        chgEl.className = `watch-chg ${pnlClass(qu.change_pct)}`;
      }
    });
  } catch (e) {
    body.querySelectorAll(".watch-price").forEach((el) => (el.textContent = "—"));
  }
}

// ---------------------------------------------------------------- trade ticket

async function openTicket(symbol) {
  state.selectedSymbol = symbol;
  switchTab("trade");
  $("ticketEmpty").hidden = true;
  $("ticketContent").hidden = false;
  $("ticketSymbol").textContent = symbol;
  $("ticketName").textContent = state.masterStocks[symbol] || "";
  $("ticketPrice").textContent = "Loading…";
  $("ticketSignal").textContent = "…";
  $("qtyInput").value = "1";
  searchWatchlist($("watchSearch").value);
  try {
    const resp = await fetch(`/api/indicators/${encodeURIComponent(symbol)}`);
    if (!resp.ok) throw new Error("not found");
    state.selectedAnalysis = await resp.json();
    renderTicket(state.selectedAnalysis);
  } catch (e) {
    $("ticketPrice").textContent = "Unavailable";
    $("ticketSignal").textContent = "NO DATA";
    showToast(`No data for ${symbol}`, "error");
  }
}

function renderTicket(a) {
  const chg = a.change_pct;
  $("ticketPrice").textContent = `₹ ${fmtPrice(a.price)}`;
  const chgEl = $("ticketChg");
  chgEl.textContent = `${chg >= 0 ? "+" : ""}${fmtPrice(chg)} (${chg >= 0 ? "+" : ""}${fmtPrice(a.change_pct)}%)`;
  chgEl.className = `ticket-chg ${pnlClass(chg)}`;

  $("tRsiD").textContent = fmtPrice(a.rsi_daily);
  $("tRsiW").textContent = fmtPrice(a.rsi_weekly);
  $("tRsiM").textContent = fmtPrice(a.rsi_monthly);
  $("tAdx").textContent = fmtPrice(a.adx);
  $("tSma20").textContent = fmtPrice(a.sma20);
  $("tSma50").textContent = fmtPrice(a.sma50);
  $("tHigh").textContent = fmtPrice(a.day_high);
  $("tLow").textContent = fmtPrice(a.day_low);

  const strat = a.strategy || {};
  const signalCls =
    strat.signal === "BUY" ? "signal-buy" : strat.signal === "SELL" ? "signal-sell" : "signal-hold";
  $("signalStrip").className = `signal-strip ${signalCls}`;
  $("ticketSignal").textContent = strat.label || "—";
  $("ticketSignalReason").textContent = strat.reason || "";

  $("priceInput").value = a.price ? a.price.toFixed(2) : "0";

  const notice = $("marketNotice");
  if (a.market_open) {
    notice.className = "market-notice open";
    notice.textContent = "Market is open — orders priced at/above LTP (buy) or at/below LTP (sell) fill instantly, others become pending.";
  } else {
    notice.className = "market-notice";
    notice.textContent = "Market is closed — your order will be placed as pending at your price and fill automatically when price hits during next session.";
  }

  updateTicketOrder();
}

function updateTicketOrder() {
  const a = state.selectedAnalysis;
  const acc = state.account;
  if (!a || !acc) return;
  const qty = parseInt($("qtyInput").value, 10) || 0;
  const price = parseFloat($("priceInput").value) || 0;
  const ltp = a.price || 0;
  const value = qty * price;
  $("orderLtp").textContent = `₹ ${fmtPrice(ltp)}`;
  const charges = qty && price ? calcCharges("BUY", value) : 0;
  $("orderCharges").textContent = `₹ ${fmtPrice(charges)}`;
  $("orderTotal").textContent = `₹ ${fmtPrice(value + charges)}`;
  const availCash = acc.available_cash != null ? acc.available_cash : acc.cash;
  $("orderCash").textContent = `₹ ${fmtPrice(availCash)}`;
  $("buyBtn").disabled = !qty || !price || value + charges > availCash;
  $("buyBtn").title = value + charges > availCash ? "Insufficient cash" : "";

  const hold = (acc.holdings || []).find((h) => h.symbol === state.selectedSymbol);
  const availQty = hold ? (hold.available_qty != null ? hold.available_qty : hold.qty) : 0;
  $("sellBtn").disabled = !hold || !qty || !price || qty > availQty;
  $("heldInfo").textContent = hold
    ? `You hold ${hold.qty} shares (${availQty} free) @ avg ₹${fmtPrice(hold.avg_price)}`
    : "No position in this stock";
}

function calcCharges(action, value) {
  return 20 + value * 0.0003 + value * (action === "SELL" ? 0.001 : 0.00025);
}

function renderRecentTrades() {
  const list = state.tradeHistory.filter((t) => t.symbol === state.selectedSymbol).slice(0, 6);
  const el = $("recentTrades");
  if (!list.length) {
    el.innerHTML = `<div class="recent-none">No recent trades for ${state.selectedSymbol}</div>`;
    return;
  }
  el.innerHTML = list
    .map(
      (t) => `
    <div class="recent-item">
      <span class="${t.action === "BUY" ? "chg-pos" : "chg-neg"}" style="font-weight:700">${t.action}</span>
      <span>${t.qty} @ ₹${fmtPrice(t.price)}</span>
      <span class="sma-cell">${fmtTime(t.time)}</span>
    </div>`
    )
    .join("");
}

let orderModalState = { action: "BUY", type: "market" };

function openOrderModal(action) {
  const a = state.selectedAnalysis;
  if (!a) return;
  orderModalState.action = action;
  orderModalState.type = "market";
  $("modalTitle").textContent = `${action} Order`;
  $("modalSymbol").textContent = state.selectedSymbol;
  $("modalName").textContent = state.masterStocks[state.selectedSymbol] || "";
  $("modalQty").value = parseInt($("qtyInput").value, 10) || 1;
  $("modalPrice").value = a.price ? a.price.toFixed(2) : "0";
  $("modalPrice").disabled = true;
  $("segMarket").classList.add("active");
  $("segLimit").classList.remove("active");
  const confirm = $("modalConfirmBtn");
  confirm.textContent = `Confirm ${action}`;
  confirm.className = `modal-confirm ${action === "BUY" ? "buy" : "sell"}`;
  updateOrderModal();
  $("orderModal").hidden = false;
}

function updateOrderModal() {
  const a = state.selectedAnalysis;
  const acc = state.account;
  if (!a || !acc) return;
  const qty = parseInt($("modalQty").value, 10) || 0;
  const price = parseFloat($("modalPrice").value) || 0;
  const ltp = a.price || 0;
  const value = qty * price;
  const charges = qty && price ? calcCharges(orderModalState.action, value) : 0;

  $("modalPriceLabel").textContent =
    orderModalState.type === "market" ? "Current Price (₹)" : "Limit Price (₹)";
  $("modalLtp").textContent = `₹ ${fmtPrice(ltp)}`;
  $("modalCharges").textContent = `₹ ${fmtPrice(charges)}`;
  $("modalTotal").textContent = `₹ ${fmtPrice(value + charges)}`;

  const availCash = acc.available_cash != null ? acc.available_cash : acc.cash;
  const hold = (acc.holdings || []).find((h) => h.symbol === state.selectedSymbol);
  const availQty = hold ? (hold.available_qty != null ? hold.available_qty : hold.qty) : 0;

  const note = $("modalNote");
  if (orderModalState.action === "BUY") {
    const ok = qty > 0 && price > 0 && value + charges <= availCash;
    $("modalConfirmBtn").disabled = !ok;
    if (!ok && value + charges > availCash) {
      note.className = "modal-note";
      note.textContent = `Insufficient cash: need ₹${fmtPrice(value + charges)}, available ₹${fmtPrice(availCash)}`;
    } else if (!a.market_open) {
      note.className = "modal-note";
      note.textContent = "Market closed — order will be pending and fill when price hits.";
    } else if (orderModalState.type === "limit" && price < ltp) {
      note.className = "modal-note";
      note.textContent = "Limit below LTP — order will be pending until price drops to your limit.";
    } else {
      note.className = "modal-note green";
      note.textContent = "Market open — order will fill at current price.";
    }
  } else {
    const ok = qty > 0 && price > 0 && qty <= availQty;
    $("modalConfirmBtn").disabled = !ok;
    if (!ok && qty > availQty) {
      note.className = "modal-note";
      note.textContent = `Insufficient holdings: you have ${availQty} free shares`;
    } else if (!a.market_open) {
      note.className = "modal-note";
      note.textContent = "Market closed — order will be pending and fill when price hits.";
    } else if (orderModalState.type === "limit" && price > ltp) {
      note.className = "modal-note";
      note.textContent = "Limit above LTP — order will be pending until price rises to your limit.";
    } else {
      note.className = "modal-note green";
      note.textContent = "Market open — order will fill at current price.";
    }
  }
}

function closeOrderModal() {
  $("orderModal").hidden = true;
}

async function submitOrder() {
  const symbol = state.selectedSymbol;
  const qty = parseInt($("modalQty").value, 10) || 0;
  const price = parseFloat($("modalPrice").value) || 0;
  const action = orderModalState.action;
  if (!symbol || !qty || !price) {
    showToast("Enter quantity and price", "error");
    return;
  }
  $("modalConfirmBtn").disabled = true;
  try {
    const resp = await fetch("/api/trade", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, symbol, qty, price }),
    });
    const data = await resp.json();
    if (!data.ok) {
      showToast(data.error || "Order failed", "error");
      updateOrderModal();
    } else {
      const o = data.order;
      if (o.status === "filled") {
        showToast(`${o.action} ${o.qty} ${o.symbol} filled @ ₹${fmtPrice(o.filled_price)}`, "success");
      } else {
        showToast(`${o.action} ${o.qty} ${o.symbol} placed @ ₹${fmtPrice(o.limit_price)} — pending`, "success");
      }
      closeOrderModal();
      await loadAccount();
      await loadTrades();
      await loadOrders();
      renderRecentTrades();
      searchWatchlist($("watchSearch").value);
    }
  } catch (e) {
    showToast("Network error placing order", "error");
    updateOrderModal();
  }
}

// ---------------------------------------------------------------- gainers / losers

async function loadGainers() {
  try {
    const resp = await fetch("/api/gainers");
    const data = await resp.json();
    renderGainers($("gainersBody"), data.gainers || []);
    renderGainers($("losersBody"), data.losers || [], true);
    const asOf = data.as_of
      ? `As of ${fmtTime(data.as_of)} · ${data.scanned} NIFTY 100 stocks`
      : "";
    $("glAsOf").textContent = asOf;
  } catch (e) {
    $("gainersBody").innerHTML = `<div class="gl-loading">Failed to load</div>`;
  }
}

function renderGainers(el, rows, isLosers) {
  if (!rows.length) {
    el.innerHTML = `<div class="gl-loading">No data</div>`;
    return;
  }
  el.innerHTML = "";
  rows.forEach((r) => {
    const item = document.createElement("div");
    item.className = "gl-item";
    item.innerHTML = `
      <div>
        <div class="gl-sym">${r.symbol}</div>
        <div class="gl-price">₹ ${fmtPrice(r.price)}</div>
      </div>
      <div class="gl-chg ${isLosers ? "chg-neg" : "chg-pos"}">${r.change_pct >= 0 ? "+" : ""}${fmtPrice(r.change_pct)}%</div>
    `;
    item.addEventListener("click", () => openTicket(r.symbol));
    el.appendChild(item);
  });
}

async function loadIndices() {
  try {
    const resp = await fetch("/api/indices");
    const data = await resp.json();
    const strip = $("indexStrip");
    const cards = (data.indices || []).map((ix) => {
      const chgCls = pnlClass(ix.change_pct);
      const chgTxt = `${ix.change_pct >= 0 ? "+" : ""}${fmtPrice(ix.change_pct)}%  (${ix.change_pct >= 0 ? "+" : ""}${fmtPrice(ix.change)})`;
      return `
        <div class="idx-card">
          <span class="idx-label">${ix.label}</span>
          <span class="idx-val">${fmtPrice(ix.price)}</span>
          <span class="idx-chg ${chgCls}">${chgTxt}</span>
          ${ix.note ? `<span class="idx-note">${ix.note}</span>` : ""}
        </div>
      `;
    });
    strip.innerHTML = cards.join("") || `<div class="idx-card"><span class="idx-label">No index data</span></div>`;
  } catch (e) {
    const strip = $("indexStrip");
    if (strip) strip.innerHTML = `<div class="idx-card"><span class="idx-label">Failed to load indices</span></div>`;
  }
}

// ---------------------------------------------------------------- orders

async function loadOrders() {
  try {
    const resp = await fetch("/api/orders");
    const data = await resp.json();
    const orders = data.orders || [];
    const pending = orders.filter((o) => o.status === "pending").length;
    $("orderCount").textContent = orders.length;
    $("orderEmpty").hidden = orders.length > 0;
    $("ordersBadge").textContent = pending;
    $("ordersBadge").hidden = pending === 0;
    $("ordersUpdated").textContent = orders.length ? `Updated ${fmtTime(Date.now() / 1000)}` : "—";

    const body = $("ordersBody");
    body.innerHTML = "";
    orders.forEach((o) => {
      const tr = document.createElement("tr");
      const statusCls =
        o.status === "pending" ? "status-pending" : o.status === "filled" ? "status-filled" : "status-cancelled";
      tr.innerHTML = `
        <td>${fmtTime(o.time)}</td>
        <td><span class="signal-badge ${o.action === "BUY" ? "signal-strong" : "signal-watch"}">${o.action}</span></td>
        <td class="symbol-cell">${o.symbol}<div class="watch-name">${o.name || ""}</div></td>
        <td class="num">${o.qty}</td>
        <td class="num price-cell">₹ ${fmtPrice(o.limit_price)}</td>
        <td class="num">${o.filled_price != null ? "₹ " + fmtPrice(o.filled_price) : "—"}</td>
        <td><span class="status-pill ${statusCls}">${o.status.toUpperCase()}</span></td>
        <td>${o.status === "pending" ? `<button class="cancel-btn" data-id="${o.id}">Cancel</button>` : ""}</td>
      `;
      body.appendChild(tr);
    });
    body.querySelectorAll(".cancel-btn").forEach((btn) => {
      btn.addEventListener("click", () => cancelOrder(parseInt(btn.dataset.id, 10)));
    });
  } catch (e) {
    /* ignore */
  }
}

async function cancelOrder(id) {
  try {
    const resp = await fetch("/api/orders/cancel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id }),
    });
    const data = await resp.json();
    if (data.ok) {
      showToast("Order cancelled", "success");
      await loadOrders();
      await loadAccount();
    } else {
      showToast(data.error || "Cancel failed", "error");
    }
  } catch (e) {
    showToast("Network error", "error");
  }
}

async function resetAccount() {
  if (!confirm("Reset account back to ₹1,00,000? All holdings, orders and trades will be cleared.")) return;
  try {
    const resp = await fetch("/api/reset", { method: "POST" });
    const data = await resp.json();
    if (data.ok) {
      showToast("Account reset to ₹1,00,000", "success");
      await loadAccount();
      await loadTrades();
      await loadOrders();
      if (state.selectedSymbol) openTicket(state.selectedSymbol);
    }
  } catch (e) {
    showToast("Reset failed", "error");
  }
}

// ---------------------------------------------------------------- init

function init() {
  updateClock();
  setInterval(updateClock, 1000);

  document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => switchTab(t.dataset.tab)));
  $("refreshBtn").addEventListener("click", () => startScan());
  $("qtyMinus").addEventListener("click", () => {
    $("qtyInput").value = Math.max(1, (parseInt($("qtyInput").value, 10) || 1) - 1);
    updateTicketOrder();
  });
  $("qtyPlus").addEventListener("click", () => {
    $("qtyInput").value = (parseInt($("qtyInput").value, 10) || 0) + 1;
    updateTicketOrder();
  });
  $("qtyInput").addEventListener("input", updateTicketOrder);
  $("priceMinus").addEventListener("click", () => {
    const v = (parseFloat($("priceInput").value) || 0) - 0.5;
    $("priceInput").value = v > 0 ? v.toFixed(2) : "0.05";
    updateTicketOrder();
  });
  $("pricePlus").addEventListener("click", () => {
    const v = (parseFloat($("priceInput").value) || 0) + 0.5;
    $("priceInput").value = v.toFixed(2);
    updateTicketOrder();
  });
  $("priceInput").addEventListener("input", updateTicketOrder);
  $("watchSearch").addEventListener("input", onSearch);
  $("watchSearch").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      clearTimeout(searchTimer);
      searchWatchlist($("watchSearch").value);
    }
  });
  $("searchBtn").addEventListener("click", () => {
    clearTimeout(searchTimer);
    searchWatchlist($("watchSearch").value);
  });
  $("buyBtn").addEventListener("click", () => openOrderModal("BUY"));
  $("sellBtn").addEventListener("click", () => openOrderModal("SELL"));
  $("resetBtn").addEventListener("click", resetAccount);

  $("segMarket").addEventListener("click", () => {
    orderModalState.type = "market";
    $("segMarket").classList.add("active");
    $("segLimit").classList.remove("active");
    if (state.selectedAnalysis) {
      $("modalPrice").value = state.selectedAnalysis.price.toFixed(2);
      $("modalPrice").disabled = true;
    }
    updateOrderModal();
  });
  $("segLimit").addEventListener("click", () => {
    orderModalState.type = "limit";
    $("segLimit").classList.add("active");
    $("segMarket").classList.remove("active");
    $("modalPrice").disabled = false;
    updateOrderModal();
  });
  $("modalPrice").addEventListener("input", updateOrderModal);
  $("modalQty").addEventListener("input", updateOrderModal);
  $("modalQtyMinus").addEventListener("click", () => {
    $("modalQty").value = Math.max(1, (parseInt($("modalQty").value, 10) || 1) - 1);
    updateOrderModal();
  });
  $("modalQtyPlus").addEventListener("click", () => {
    $("modalQty").value = (parseInt($("modalQty").value, 10) || 0) + 1;
    updateOrderModal();
  });
  $("modalConfirmBtn").addEventListener("click", submitOrder);
  $("modalCancelBtn").addEventListener("click", closeOrderModal);
  $("modalClose").addEventListener("click", closeOrderModal);
  $("orderModal").addEventListener("click", (e) => {
    if (e.target === $("orderModal")) closeOrderModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeOrderModal();
  });

  loadWatchlist();
  loadGainers();
  loadIndices();
  startScan();
  setInterval(pollStatus, 2000);
  setInterval(loadGainers, 120000);
  setInterval(loadIndices, 60000);
  setInterval(() => {
    if (!state.scanRunning) startScan();
  }, REFRESH_INTERVAL);
  setInterval(loadAccount, 15000);
  setInterval(loadTrades, 30000);
  setInterval(loadOrders, 20000);
}

init();
