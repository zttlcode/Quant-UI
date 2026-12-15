"""Read immutable entry levels and exits published by the close job."""
import json
from functools import lru_cache
from pathlib import Path
from datetime import datetime
import math

import pandas as pd

from ..config.etfs import ETF_NAMES
from ..data_model.enums import SignalType
from ..data_model.schemas import TradeSignal


@lru_cache(maxsize=6)
def _read(path, inode, stamp, size, etf_only):
    data = json.loads(path.read_text(encoding='utf-8'))
    if data['version'] != 1 or data['strategy'] != path.stem:
        raise ValueError(f"Wrong risk book: {path.name}")
    if etf_only:
        return {c: rows for c, rows in data['trades'].items() if c in ETF_NAMES}
    return data['trades']


def trades_for(config, signal):
    if (signal.market != 'A' or signal.level != 'd' or not config.signal_root_dir
            or signal.strategy_name not in ('fuzzy_ma', 'tea_radical_nature')):
        return None
    path = Path(config.signal_root_dir) / 'position_risk' / (signal.strategy_name + '.json')
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return _read(path, st.st_ino, st.st_mtime_ns, st.st_size, config.etf_only).get(signal.stock_code, [])


def as_of(entry_time, df, count):
    """Fallback for standalone archives without a published book. Never use later bars."""
    if df.empty or count < 2 or not isinstance(df.index, pd.DatetimeIndex):
        return None
    day = pd.Timestamp(entry_time).date()
    good = []
    for row in reversed(list(df.itertuples())):
        if row.Index.date() > day:
            continue
        o,h,l,c = row.open,row.high,row.low,row.close
        if (not all(math.isfinite(v) and v > 0 for v in (o,h,l,c,row.volume))
                or h < max(o,c) or l > min(o,c)):
            continue
        if not good and row.Index.date() != day:
            return None
        good.append(row)
        if len(good) == count:
            return sum(max(r.high,p.close)-min(r.low,p.close)
                       for r,p in zip(good,good[1:])) / (count-1)
    return None


def recorded_signals(first, records):
    """The book decides fills. Repeated divergences still appear on the signal chart."""
    for rec in records:
        common = dict(stock_code=first.stock_code,market=first.market,
                      level=first.level,strategy_name=first.strategy_name)
        yield TradeSignal(time=datetime.fromisoformat(rec['entryDate']),
                          price=rec['entryPrice'],signal=SignalType.BUY,**common)
        if rec.get('exitDate'):
            yield TradeSignal(time=datetime.fromisoformat(rec['exitDate']),
                              price=rec['exitPrice'],signal=SignalType.SELL,**common)
