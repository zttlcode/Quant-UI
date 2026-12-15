"""Read THS daily snapshots. Amounts stay in yuan, rates in percentage points."""
import csv
import logging
import math
import re
from pathlib import Path
from datetime import datetime

log = logging.getLogger(__name__)
PATTERN = re.compile(r"stock_fund_flow_individual(\d{8})\.csv")
REQUIRED = {"股票代码", "净额", "成交额", "流入资金", "流出资金", "最新价", "涨跌幅"}


def number(raw):
    text = str(raw).strip().replace(",", "").removesuffix("元").removesuffix("%")
    scale = {"亿": 1e8, "万": 1e4}.get(text[-1:], 1)
    try:
        val = float(text[:-1] if scale != 1 else text) * scale
        return val if math.isfinite(val) else None
    except ValueError:
        return None


def snapshot(path, codes):
    """Keep the configured universe. Conflicting duplicates are never summed."""
    rows, conflicts = {}, set()
    total = duplicates = 0
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not REQUIRED.issubset(reader.fieldnames or ()):
            raise ValueError("缺少资金字段")
        for item in reader:
            total += 1
            raw = (item.get("股票代码") or "").strip()
            if not raw.isdigit() or len(raw) > 6:
                continue
            code = raw.zfill(6)
            if code not in codes:
                continue
            vals = tuple(number(item[k]) for k in ("净额", "成交额", "流入资金", "流出资金", "最新价", "涨跌幅"))
            if code in rows:
                duplicates += 1
                if rows[code] != vals:
                    conflicts.add(code)
            rows[code] = vals
    clean = {}
    for code, vals in rows.items():
        net, amount, incoming, outgoing, price, pct = vals
        if (code in conflicts or None in vals[:4] or amount <= 0 or incoming < 0
                or outgoing < 0 or abs(net) > 1.01 * amount):
            continue
        clean[code] = vals
    return clean, (total, len(rows), duplicates, len(conflicts), len(clean))


def dated_files(root):
    for path in sorted((Path(root) / "stock_fund_flow").glob("stock_fund_flow_individual*.csv")):
        m = PATTERN.fullmatch(path.name)
        if m:
            try:
                yield datetime.strptime(m[1], "%Y%m%d").date().isoformat(), path
            except ValueError:
                continue


def universe(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return {r["code"].split(".")[-1].zfill(6): r["code_name"] for r in csv.DictReader(stream)}


class FlowStore:
    """Cache one day's filtered rows per file. Never infer that a missing day was flat."""
    def __init__(self, config):
        self.config = config
        self.days = {}
        self.pool = None

    def clear(self):
        self.days.clear()
        self.pool = None

    @staticmethod
    def _key(path):
        s = path.stat()
        return s.st_ino, s.st_mtime_ns, s.st_size

    def series(self, code, dates):
        root = Path(self.config.signal_root_dir)
        if not re.fullmatch(r"\d{6}", code):
            return []
        pool = Path(self.config.stock_name_csv_path)
        version = self._key(pool)
        if self.pool is None or self.pool[0] != version:
            self.pool = (version, universe(pool))
            self.days.clear()
        if code not in self.pool[1]:
            return []
        files = {d: p for d, p in dated_files(root) if d in dates}
        for old in set(self.days) - set(files):
            if not self.days[old][2].exists():
                self.days.pop(old, None)
        result = []
        for day, path in files.items():
            try:
                key = self._key(path)
                if day not in self.days or self.days[day][0] != key:
                    self.days[day] = (key, snapshot(path, self.pool[1])[0], path)
                vals = self.days[day][1].get(code)
                if vals:
                    net, amount, incoming, outgoing, price, _ = vals
                    result.append(dict(time=day, net=net, amount=amount, inflow=incoming,
                                       outflow=outgoing, price=price, ratio=net / amount * 100))
            except (OSError, ValueError, KeyError, csv.Error) as e:
                log.warning("Cannot read %s: %s", path.name, e)
        return result

    def panel(self, code, bars, signals):
        """Use the exchange calendar, never the previous N available files."""
        if not bars:
            return None
        try:
            dates = {x["time"][:10]: x["close"] for x in bars}
            root = Path(self.config.signal_root_dir)
            with (root/"workday_list.csv").open(encoding="utf-8-sig", newline="") as stream:
                days = sorted({r["workday"][:10] for r in csv.DictReader(stream)})
            offset = {d:i for i,d in enumerate(days)}
            series = self.series(code, dates)
            by_date = {v["time"]: v for v in series}
            for row in series:
                row["mismatch"] = row["price"] is not None and abs(row["price"]-dates[row["time"]])>.011
            for signal in signals:
                date = signal["time"][:10]
                if date not in offset:
                    continue
                end = offset[date]
                signal["before"] = {}
                for w in (5, 10, 20):
                    prior = [by_date[d] for d in days[max(0,end-w):end] if d in by_date]
                    summary = {"count": len(prior)}
                    if len(prior) == w:
                        net = sum(v["net"] for v in prior)
                        summary.update(net=net, positive=sum(v["net"]>0 for v in prior),
                                       mismatch=sum(v["mismatch"] for v in prior),
                                       ratio=100*net/sum(v["amount"] for v in prior))
                    signal["before"][str(w)] = summary
            return series
        except (OSError, ValueError, KeyError, csv.Error):
            log.exception("Fund flow unavailable for %s", code)
            return None
