"""Regression coverage for the ETF-only strategy views."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.config.settings import AppConfig
from src.data_loader.signal_loader import SignalLoader
from src.data_loader.price_loader import PriceLoader
from src.trade_engine.risk import trades_for


class EtfScopeTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.strategy = "fuzzy_ma"
        self.folder = self.root / ("trade_point_live_inference_" + self.strategy)
        self.folder.mkdir()
        self.cfg = AppConfig(signal_root_dir=str(self.root), price_root_dir=str(self.root),
                             etf_only=True)
        self.loader = SignalLoader(self.cfg)
        self.price = PriceLoader(self.cfg)
        self.add("A", "510300")

    def add(self, market, code):
        filename = f"{market}_{code}_d.csv"
        (self.folder / filename).write_text("2026-12-15,3,buy,1,0.8\n2026-12-16,3,sell,4,0.2\n")
        (self.root / ("live_bar_" + filename)).write_text("time,open,high,low,close,volume\n2026-12-15,3,4,2,3,120\n")

    def test_new_signals(self):
        self.assertEqual(self.loader.get_signal_stocks(self.strategy), ["510300"])
        self.add("A", "002738")
        self.add("A", "599999")
        self.add("HK", "510300")
        self.add("A", "159915")
        with patch.object(self.loader, "_read_signal_csv", wraps=self.loader._read_signal_csv) as read:
            valid = self.loader.load_strategy_signals(self.strategy)
            self.assertEqual({a.args[0].name for a in read.call_args_list},
                             {"A_510300_d.csv", "A_159915_d.csv"})
        self.assertEqual(len(valid), 2)
        self.assertTrue(all(r.market == "A" for r in valid))
        self.assertEqual(len(self.loader.load_strategy_signals_all(self.strategy)), 4)
        self.assertEqual(self.loader.load_stock_signals(self.strategy, "002738"), [])
        self.assertEqual(self.price.get_available_stocks(), ["159915", "510300"])
        with self.assertRaises(FileNotFoundError):
            self.price.load_price_bars("002738")
        self.assertEqual(len(self.price.load_price_bars("510300")), 1)

    def test_position_book_and_normal_mode(self):
        self.add("A", "002738")
        p = self.root / "position_risk" / (self.strategy + ".json")
        p.parent.mkdir()
        p.write_text(json.dumps(dict(version=1, strategy=self.strategy,
                                     trades={"510300": [1], "002738": [2]})))
        cfg = AppConfig(signal_root_dir=str(self.root), price_root_dir=str(self.root))
        signals = SignalLoader(cfg).load_strategy_signals(self.strategy)
        self.assertEqual(len(signals), 2)
        for s in signals:
            self.assertEqual(trades_for(cfg, s), [1] if s.stock_code == "510300" else [2])
            self.assertEqual(trades_for(self.cfg, s), [1] if s.stock_code == "510300" else [])


if __name__ == "__main__":
    unittest.main()

