"""
Quant-UI API Server — serves strategy, trade, and market data as JSON.

Uses Starlette + Uvicorn — install via `pip install starlette uvicorn`.

Start:
    python api_server.py
    # Runs on http://localhost:8765

Endpoints:
    GET /api/health                    — health check
    GET /api/strategies                — list all registered strategies
    GET /api/strategies/{name}/stocks  — stock list for a strategy
    GET /api/strategies/{name}/stocks/{code} — asset detail (price, signals, trades)
    GET /api/market-condition          — index market condition data
    GET /api/chart/{strategy}/{code}   — Plotly chart JSON
"""

import sys
import json
import math
import os
from functools import wraps
from pathlib import Path
from datetime import datetime, date

sys.path.insert(0, str(Path(__file__).parent))

from starlette.applications import Starlette
from starlette.routing import Route
from starlette.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware
import uvicorn
import pandas as pd

from src.config.settings import get_config
from src.config.etfs import ETF_NAMES
from src.notifications import notifications
from src.utils.file_utils import parse_filename
from src.strategy.registry import init_registry
from src.data_loader.price_loader import PriceLoader
from src.data_loader.fund_flow import FlowStore
from src.trade_engine.pairer import TradePairer
from src.trade_engine.pnl import PnLCalculator
from src.visualizer.chart_builder import ChartBuilder
from src.indicators.risk import get_indicator_at_entry, classify_risk_level

# ------------------------------------------------
# Init
# ------------------------------------------------
config = get_config()
registry = init_registry(config)
price_loader = PriceLoader(config)
flow_store = FlowStore(config)
pairer = TradePairer(config)
pnl_calc = PnLCalculator(config.commission, config.slippage)
chart_builder = ChartBuilder(ma_periods=config.ma_periods)

# The daily job snapshots the same asset map into its private working copy.
_asset_map = Path(config.signal_root_dir) / "asset_code/quant_etf.json"
FUNDS = json.loads(_asset_map.read_text(encoding="utf-8")) if _asset_map.is_file() else ETF_NAMES


def in_view(signal, request):
    return (signal.stock_code in FUNDS) == (request.query_params.get("asset", "etf") == "etf")


MARKET = config.default_market
LEVEL = config.default_level


# ------------------------------------------------
# Helpers
# ------------------------------------------------
def _serialize(obj):
    """Recursively convert numpy/pandas types to plain Python for JSON."""
    if isinstance(obj, (pd.Timestamp, datetime, date)):
        return obj.isoformat()
    if isinstance(obj, (pd.Series,)):
        return obj.to_dict()
    if isinstance(obj, (pd.DataFrame,)):
        return obj.to_dict(orient="records")
    if hasattr(obj, "item"):  # numpy scalars
        return obj.item()
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
        return None
    if isinstance(obj, dict):
        return {k: _serialize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_serialize(v) for v in obj]
    return obj


def _load_stock_name_map():
    """Load stock names from CSV, falling back to hardcoded ETF names."""
    if config.etf_only:
        return dict(ETF_NAMES)
    csv_path = config.stock_name_csv_path
    mapping: dict[str, str] = {}

    if csv_path and Path(csv_path).exists():
        try:
            df = pd.read_csv(csv_path)
            for _, row in df.iterrows():
                raw_code = str(row["code"]).strip()
                if "." in raw_code:
                    raw_code = raw_code.split(".", 1)[1]
                mapping[raw_code] = str(row["code_name"]).strip()
        except Exception:
            pass  # keep going — fallback names may still help

    # Merge fallback ETF/index names (CSV values take precedence)
    for code, name in FUNDS.items():
        mapping.setdefault(code, name)

    return mapping


# Known index name mapping. Key is the bare code (without market prefix).
_INDEX_NAME_MAP: dict[str, str] = {
    "000001": "上证指数",
    "399006": "创业板指",
    "NDX": "纳斯达克",
}


# ------------------------------------------------
# Endpoints
# ------------------------------------------------
async def health(_request):
    return JSONResponse({"status": "ok", "strategies": registry.list_names()})


# The navigation bar and pages request the same aggregates concurrently.
# Keep one result per overview, invalidating it on a change to any source CSV.
_overviews = {}


def _overview_version():
    folders = [Path(config.price_root_dir)]
    folders.extend(Path(config.signal_root_dir) / f"trade_point_live_inference_{name}"
                   for name in registry.list_names())
    versions = {}
    for folder in folders:
        kind = "live_bar" if folder == Path(config.price_root_dir) else "signal"
        with os.scandir(folder) as files:
            for entry in files:
                if entry.name.endswith(".csv"):
                    if config.etf_only:
                        meta = parse_filename(entry.name, kind)
                        if not meta or not config.allows_instrument(meta["market"], meta["code"]):
                            continue
                    st = entry.stat()
                    versions[entry.path] = (st.st_ino, st.st_mtime_ns, st.st_size)
    for book in (Path(config.signal_root_dir) / "position_risk").glob("*.json"):
        st = book.stat()
        versions[str(book)] = (st.st_ino, st.st_mtime_ns, st.st_size)
    if not config.etf_only and config.stock_name_csv_path:
        st = Path(config.stock_name_csv_path).stat()
        versions[config.stock_name_csv_path] = (st.st_ino, st.st_mtime_ns, st.st_size)
    return versions


def cached_overview(handler):
    @wraps(handler)
    async def serve(request):
        kind = request.query_params.get("asset", "etf")
        if kind not in ("etf", "stock"):
            return JSONResponse({"error": "Expected etf or stock"}, status_code=400)
        key = (handler.__name__, request.path_params.get("name"), kind)
        try:
            version = _overview_version()
        except OSError:
            return await handler(request)
        hit = _overviews.get(key)
        if hit is not None and hit[0] == version:
            return hit[1]
        result = await handler(request)
        if result.status_code == 200:
            _overviews[key] = (version, result)
        return result
    return serve


@cached_overview
async def list_strategies(request):
    """Return all registered strategies with summary stats."""
    strategies = []
    stock_name_map = _load_stock_name_map()

    for name in registry.list_names():
        adapter = registry.get(name)
        try:
            signals = [s for s in adapter.load_signals() if in_view(s, request)]
        except Exception:
            signals = []

        stocks = sorted(set(s.stock_code for s in signals))
        total_trades = 0
        total_pnl_sum = 0.0
        wins = closed_count = 0
        trade_count = 0

        for stock_code in stocks:
            stock_signals = [s for s in signals if s.stock_code == stock_code]
            stock_signals.sort(key=lambda s: s.time)
            try:
                price_df = adapter.load_price_data(stock_code, MARKET, LEVEL)
            except Exception:
                price_df = pd.DataFrame()
            closed_trades, open_pos = pairer.pair_signals(stock_signals, price_df)
            closed_trades = [t for t in closed_trades if not t.historical]
            closed_count += len(closed_trades)
            wins += sum(1 for t in closed_trades if (t.pnl_pct or 0) > 0)
            total_trades += len(closed_trades) + (1 if open_pos else 0)
            for t in closed_trades:
                if t.pnl_pct is not None:
                    total_pnl_sum += t.pnl_pct
                    trade_count += 1
            if open_pos and open_pos.pnl_pct is not None:
                total_pnl_sum += open_pos.pnl_pct
                trade_count += 1

        strategies.append({
            "id": name,
            "name": adapter.display_name,
            "description": adapter.description,
            "markets": [MARKET],
            "pnl": round(total_pnl_sum / max(trade_count, 1) * 100, 1),
            "maxDrawdown": 0,  # placeholder
            "sharpe": 0,        # placeholder
            "winRate": round(wins * 100 / closed_count, 1) if closed_count else 0,
            "status": "running",
            "totalTrades": total_trades,
            "profitTrades": wins,
            "lossTrades": closed_count - wins,
            "avgProfit": 0,
            "avgLoss": 0,
            "profitFactor": 0,
            "stockCount": len(stocks),
        })

    return JSONResponse({"strategies": strategies})


@cached_overview
async def strategy_stocks(request):
    """Return stock list for a strategy with metrics."""
    strategy_name = request.path_params["name"]
    adapter = registry.get(strategy_name)
    if adapter is None:
        return JSONResponse({"error": f"Strategy not found: {strategy_name}"}, status_code=404)

    try:
        signals = [s for s in adapter.load_signals() if in_view(s, request)]
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

    stocks = sorted(set(s.stock_code for s in signals))
    stock_name_map = _load_stock_name_map()

    stock_data = []
    for stock_code in stocks:
        stock_signals = [s for s in signals if s.stock_code == stock_code]
        stock_signals.sort(key=lambda s: s.time)

        try:
            price_df = adapter.load_price_data(stock_code, MARKET, LEVEL)
        except Exception:
            price_df = pd.DataFrame()

        closed_trades, open_pos = pairer.pair_signals(stock_signals, price_df)
        is_holding = open_pos is not None

        pnl = None
        if is_holding and open_pos.pnl_pct is not None:
            pnl = round(open_pos.pnl_pct * 100, 2)
        elif closed_trades and closed_trades[-1].pnl_pct is not None:
            pnl = round(closed_trades[-1].pnl_pct * 100, 2)

        entry_price = open_pos.entry_price if is_holding else (
            closed_trades[-1].entry_price if closed_trades else None
        )
        current_price = open_pos.exit_price if is_holding else (
            closed_trades[-1].exit_price if closed_trades else None
        )
        last_date = stock_signals[-1].date_str if stock_signals else "—"

        trade = open_pos or (closed_trades[-1] if closed_trades else None)
        stop_loss_price = trade.stop_loss if trade else None
        stop_loss_date = trade.entry_signal.date_str if trade and trade.stop_loss else None
        if trade and trade.exit_signal:
            last_date = trade.exit_signal.date_str
        if trade and trade.is_open:
            last_date = trade.entry_signal.date_str

        stock_data.append({
            "code": stock_code,
            "name": stock_name_map.get(stock_code, ""),
            "isHolding": is_holding,
            "historical": trade.historical if trade else False,
            "quantity": trade.quantity if trade else None,
            "pnlPct": pnl,
            "entryPrice": float(entry_price) if entry_price else None,
            "currentPrice": float(current_price) if current_price else None,
            "signalCount": len(stock_signals),
            "tradeCount": len(closed_trades) + (1 if is_holding else 0),
            "lastDate": last_date,
            "stopLossPrice": float(stop_loss_price) if stop_loss_price else None,
            "stopLossDate": stop_loss_date,
            "exitReason": trade.exit_reason if trade else None,
            "trailPrice": trade.trail_price if is_holding else None,
            "pendingExit": trade.pending_exit if trade else False,
        })

    return JSONResponse({"stocks": _serialize(stock_data)})


async def stock_detail(request):
    """Return full detail for one stock: price, signals, trades."""
    strategy_name = request.path_params["name"]
    stock_code = request.path_params["code"]
    if not config.allows_instrument(MARKET, stock_code):
        return JSONResponse({"error": "Instrument not found"}, status_code=404)

    adapter = registry.get(strategy_name)
    if adapter is None:
        return JSONResponse({"error": f"Strategy not found: {strategy_name}"}, status_code=404)

    try:
        signals = adapter.load_stock_signals(stock_code)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

    if not signals:
        return JSONResponse({"error": "No signals"}, status_code=404)

    try:
        price_df = adapter.load_price_data(stock_code, MARKET, LEVEL)
    except Exception as e:
        return JSONResponse({"error": f"No price data: {e}"}, status_code=404)

    closed_trades, open_pos = pairer.pair_signals(signals, price_df)

    # Serialize signals
    signal_list = []
    for s in signals:
        signal_list.append({
            "time": s.time.isoformat() if hasattr(s.time, 'isoformat') else str(s.time),
            "type": "buy" if s.is_buy else "sell",
            "price": float(s.price),
            "label": s.label,
            "prob": s.prob if s.prob is not None and math.isfinite(s.prob) else None,
        })

    # Serialize trades
    trade_list = []
    for t in closed_trades:
        trade_list.append({
            "entryTime": t.entry_time.isoformat() if hasattr(t.entry_time, 'isoformat') else str(t.entry_time),
            "exitTime": t.exit_time.isoformat() if hasattr(t.exit_time, 'isoformat') else str(t.exit_time),
            "entryPrice": float(t.entry_price),
            "exitPrice": float(t.exit_price),
            "pnlPct": round(float(t.pnl_pct) * 100, 2) if t.pnl_pct is not None else None,
            "isHolding": False,
            "historical": t.historical,
            "quantity": t.quantity,
            "stopLossPrice": t.stop_loss,
            "exitReason": t.exit_reason,
            "trailPrice": t.trail_price,
            "peakPrice": t.peak_price,
            "pendingExit": t.pending_exit,
        })

    if open_pos:
        trade_list.append({
            "entryTime": open_pos.entry_time.isoformat() if hasattr(open_pos.entry_time, 'isoformat') else str(open_pos.entry_time),
            "exitTime": None,
            "entryPrice": float(open_pos.entry_price),
            "exitPrice": float(open_pos.exit_price) if open_pos.exit_price else None,
            "pnlPct": round(float(open_pos.pnl_pct) * 100, 2) if open_pos.pnl_pct is not None else None,
            "isHolding": True,
            "historical": False,
            "quantity": open_pos.quantity,
            "stopLossPrice": open_pos.stop_loss,
            "exitReason": open_pos.exit_reason,
            "trailPrice": open_pos.trail_price,
            "peakPrice": open_pos.peak_price,
            "pendingExit": open_pos.pending_exit,
        })

    # Price data summary (last 200 bars)
    if not price_df.empty:
        price_data = []
        numeric = price_df[["open", "high", "low", "close", "volume"]]
        traded = (numeric.gt(0) & numeric.lt(float("inf"))).all(axis=1)
        df_tail = price_df[traded].tail(200)
        for _, row in df_tail.iterrows():
            price_data.append({
                "time": str(row.get("time", row.name)),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row.get("volume", 0)),
            })
    else:
        price_data = []

    # Extra data (avmood for fuzzy_ma strategy)
    avmood_data = None
    if adapter.has_extra_data:
        try:
            extra_df = adapter.load_extra_data(stock_code, price_df, MARKET, LEVEL)
            if extra_df is not None and "avmood" in extra_df.columns:
                avmood_data = []
                for idx, row in extra_df.iterrows():
                    avmood_val = row.get("avmood")
                    if avmood_val is not None and not (isinstance(avmood_val, float) and math.isnan(avmood_val)):
                        avmood_data.append({
                            "time": str(idx),
                            "value": float(avmood_val),
                        })
        except Exception:
            pass

    fund_flow = None
    if stock_code not in FUNDS and MARKET == "A" and LEVEL == "d":
        fund_flow = flow_store.panel(stock_code, price_data, signal_list)

    # Computed stats
    closed_stats = pnl_calc.get_closed_trade_stats(
        [t for t in closed_trades if not t.historical], stock_code)

    return JSONResponse(_serialize({
        "stockCode": stock_code,
        "strategyName": strategy_name,
        "priceData": price_data,
        "fundFlow": fund_flow,
        "signals": signal_list,
        "avmoodData": avmood_data,
        "trades": trade_list,
        "hasOpenPosition": open_pos is not None,
        "stats": {
            "totalTrades": closed_stats.get("total_trades", 0),
            "winCount": closed_stats.get("win_count", 0),
            "winRate": round(closed_stats.get("win_rate", 0) * 100, 1),
            "totalPnlPct": round(closed_stats.get("total_pnl_pct", 0), 2),
            "latestPrice": float(price_df["close"].iloc[-1]) if not price_df.empty else 0,
        },
    }))


async def market_condition(request):
    """Return index market condition data + avmood trend data.

    Query params:
        code (str): index code, e.g. 000001 (default), NDX, …
        market (str): market, e.g. A (default), USA, …
    """
    try:
        import csv
        from src.data_loader.extra_data import FuzzyMAExtraDataLoader

        # ── Resolve index code ──
        code = request.query_params.get("code", "000001")
        market = request.query_params.get("market", "A")

        index_name = _INDEX_NAME_MAP.get(code, code)

        DATA_ROOT = str(Path(config.index_price_csv_path).parent.parent)

        price_path = str(Path(DATA_ROOT) / "live_index" / f"live_bar_{market}_{code}_d.csv")
        condition_path = str(Path(DATA_ROOT) / "market_condition_live" / f"{market}_{code}_d.csv")

        bars = []
        price_map = {}
        if price_path and Path(price_path).exists():
            with open(price_path, newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    time_str = str(row.get("time", "")).strip()[:10]
                    if not time_str:
                        continue
                    price_map[time_str] = {
                        "time": time_str,
                        "open": float(row.get("open", 0)),
                        "high": float(row.get("high", 0)),
                        "low": float(row.get("low", 0)),
                        "close": float(row.get("close", 0)),
                        "volume": float(row.get("volume", 0)),
                    }

        condition_map = {}
        if condition_path and Path(condition_path).exists():
            with open(condition_path, newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    date_str = str(row.get("date", row.get("time", ""))).strip()[:10]
                    if not date_str:
                        continue
                    condition_map[date_str] = {
                        "marketCondition": str(row.get("market_condition", row.get("condition", ""))).strip(),
                        "probability": float(row.get("probability", 0)),
                    }

        for date_str in sorted(price_map.keys()):
            bar = dict(price_map[date_str])
            cond = condition_map.get(date_str, {})
            bar["marketCondition"] = cond.get("marketCondition") or None
            bar["probability"] = cond.get("probability") or None
            bars.append(bar)

        condition_counts = {"trend_up": 0, "trend_down": 0, "range": 0}
        for b in bars:
            mc = b.get("marketCondition")
            if mc in condition_counts:
                condition_counts[mc] += 1

        bars_with_condition = [b for b in bars if b.get("marketCondition")]

        # ── avmood computation (same as stock detail) ──
        avmood_data = None
        try:
            # Build price DataFrame for avmood computation
            price_df = pd.DataFrame(bars)
            if not price_df.empty and "time" in price_df.columns:
                price_df["time"] = pd.to_datetime(price_df["time"])
                price_df = price_df.set_index("time").sort_index()
                if "close" in price_df.columns and len(price_df) >= 10:
                    loader = FuzzyMAExtraDataLoader(config)
                    avmood_df = loader._compute_avmood(price_df)
                    if not avmood_df.empty and "avmood" in avmood_df.columns:
                        avmood_data = []
                        for idx, row in avmood_df.iterrows():
                            v = row.get("avmood")
                            if v is not None and not (isinstance(v, float) and math.isnan(v)):
                                avmood_data.append({"time": str(idx)[:10], "value": float(v)})
        except Exception:
            pass

        return JSONResponse({
            "indexCode": code,
            "indexName": index_name,
            "totalBars": len(bars),
            "barsWithCondition": len(bars_with_condition),
            "conditionCounts": condition_counts,
            "latestBar": bars[-1] if bars else None,
            "bars": bars,
            "avmoodData": avmood_data,
        })
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


async def market_overview(_request):
    """Return overview for all tracked market indices (latest price + condition + avmood)."""
    import csv

    # Detect data root: live_index/ may be a child of price_root_dir
    # (Docker: price_root_dir=/data, live_index at /data/live_index)
    # or a sibling (local dev: price_root_dir=.../QuantData/live).
    DATA_ROOT = config.price_root_dir
    if not (Path(DATA_ROOT) / "live_index").exists():
        DATA_ROOT = str(Path(DATA_ROOT).parent)

    # Scan live_index/ for all available index CSV files.
    # Filename: live_bar_{market}_{code}_{level}.csv
    import re
    _live_idx_dir = Path(DATA_ROOT) / "live_index"
    _idx_entries: list[tuple[str, str]] = []  # (market, code)
    if _live_idx_dir.exists():
        _pat = re.compile(r"^live_bar_([^_]+)_(.+)_([^_]+)\.csv$")
        for _f in _live_idx_dir.iterdir():
            _m = _pat.match(_f.name)
            if _m:
                _idx_entries.append((_m.group(1), _m.group(2)))
    # Sort: known indices first, then by code
    _idx_entries.sort(key=lambda mc: (mc[1] not in _INDEX_NAME_MAP, mc[1]))

    results = []
    for market, code in _idx_entries:
        name = _INDEX_NAME_MAP.get(code, f"{market}:{code}")

        price_path = Path(DATA_ROOT) / "live_index" / f"live_bar_{market}_{code}_d.csv"
        condition_path = Path(DATA_ROOT) / "market_condition_live" / f"{market}_{code}_d.csv"

        latest_close = 0.0
        prev_close = 0.0
        latest_date = ""

        # Read last two price rows
        if price_path.exists():
            try:
                with open(price_path, newline="", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    rows = list(reader)
                    if rows:
                        last_row = rows[-1]
                        latest_close = float(last_row.get("close", 0))
                        latest_date = str(last_row.get("time", "")).strip()[:10]
                    if len(rows) >= 2:
                        prev_row = rows[-2]
                        prev_close = float(prev_row.get("close", 0))
            except Exception:
                pass

        change = latest_close - prev_close
        change_pct = (change / prev_close * 100) if prev_close != 0 else 0.0

        # Read last condition row
        market_condition_val = None
        probability = None
        if condition_path.exists():
            try:
                with open(condition_path, newline="", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    rows = list(reader)
                    if rows:
                        last_row = rows[-1]
                        mc = str(last_row.get("market_condition", last_row.get("condition", ""))).strip()
                        if mc in ("trend_up", "trend_down", "range"):
                            market_condition_val = mc
                        prob_str = last_row.get("probability", "")
                        if prob_str:
                            try:
                                probability = float(prob_str)
                            except (ValueError, TypeError):
                                pass
            except Exception:
                pass

        # avmood trend
        avmood_trend = None
        avmood_latest = None
        try:
            if price_path.exists():
                avmood_df_raw = pd.read_csv(price_path)
                if not avmood_df_raw.empty and "close" in avmood_df_raw.columns:
                    if "time" in avmood_df_raw.columns:
                        avmood_df_raw["time"] = pd.to_datetime(avmood_df_raw["time"])
                        avmood_df_raw = avmood_df_raw.set_index("time").sort_index()
                    loader = FuzzyMAExtraDataLoader(config)
                    avmood_df = loader._compute_avmood(avmood_df_raw)
                    if not avmood_df.empty and "avmood" in avmood_df.columns:
                        avmood_vals = avmood_df["avmood"].dropna()
                        if len(avmood_vals) >= 4:
                            latest_val = float(avmood_vals.iloc[-1])
                            prev_val = float(avmood_vals.iloc[-4])
                            slope = latest_val - prev_val
                            if slope > 0.005:
                                avmood_trend = "↑ Strengthening"
                            elif slope < -0.005:
                                avmood_trend = "↓ Weakening"
                            else:
                                avmood_trend = "→ Flat"
                            avmood_latest = round(latest_val, 4)
        except Exception:
            pass

        results.append({
            "code": code,
            "market": market,
            "name": name,
            "latestClose": latest_close,
            "prevClose": prev_close,
            "change": round(change, 2),
            "changePct": round(change_pct, 2),
            "latestDate": latest_date,
            "marketCondition": market_condition_val,
            "probability": probability,
            "avmoodTrend": avmood_trend,
            "avmoodLatest": avmood_latest,
        })

    return JSONResponse({"indices": results})


async def clear_server_cache(_request):
    """Clear all strategy price data caches.

    Call this after syncing new CSV data files to the server
    to force re-reading from disk on the next request.
    """
    adapter_names = []
    _overviews.clear()
    flow_store.clear()
    for adapter in registry:
        adapter.clear_cache()
        adapter_names.append(adapter.strategy_name)
    return JSONResponse({
        "status": "ok",
        "message": f"Price cache cleared for {len(adapter_names)} strategies: {', '.join(adapter_names)}",
    })


async def chart_json(request):
    """Return Plotly chart JSON for a stock."""
    strategy_name = request.path_params["strategy"]
    stock_code = request.path_params["code"]
    if not config.allows_instrument(MARKET, stock_code):
        return JSONResponse({"error": "Instrument not found"}, status_code=404)

    adapter = registry.get(strategy_name)
    if adapter is None:
        return JSONResponse({"error": f"Strategy not found: {strategy_name}"}, status_code=404)

    try:
        signals = adapter.load_stock_signals(stock_code)
        if not signals:
            return JSONResponse({"error": "No signals"}, status_code=404)
        price_df = adapter.load_price_data(stock_code, MARKET, LEVEL)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

    closed_trades, open_pos = pairer.pair_signals(signals, price_df)

    extra_data = None
    extra_label = ""
    if adapter.has_extra_data:
        try:
            extra_data = adapter.load_extra_data(stock_code, price_df, MARKET, LEVEL)
            extra_label = adapter.get_extra_loader().get_description()
        except Exception:
            pass

    title = f"{stock_code} — {adapter.display_name}"
    fig = chart_builder.build_chart(
        price_df=price_df,
        signals=signals,
        trades=closed_trades,
        open_position=open_pos,
        extra_data=extra_data,
        extra_label=extra_label,
        title=title,
    )

    import plotly.io as pio
    chart_json_str = pio.to_json(fig)
    return JSONResponse(json.loads(chart_json_str))


# ------------------------------------------------
# App
# ------------------------------------------------
routes = [
    Route("/api/health", health),
    Route("/api/notifications", notifications, methods=["GET", "POST"]),
    Route("/api/strategies", list_strategies),
    Route("/api/strategies/{name}/stocks", strategy_stocks),
    Route("/api/strategies/{name}/stocks/{code}", stock_detail),
    Route("/api/market-condition", market_condition),
    Route("/api/clear-cache", clear_server_cache),
    Route("/api/market-overview", market_overview),
    Route("/api/chart/{strategy}/{code}", chart_json),
]

app = Starlette(debug=False, routes=routes)
app.add_middleware(CORSMiddleware, allow_origins=[config.notification_origin] if config.notification_origin else [],
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type", "X-Quant-UI"])


if __name__ == "__main__":
    print(f"🚀 Quant-UI API Server starting on http://{config.app_host}:{config.app_port}")
    print(f"   Strategies: {registry.list_names()}")
    uvicorn.run(app, host=config.app_host, port=config.app_port, log_level="info")
