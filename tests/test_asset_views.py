"""No network, no changes to the shared dataset or the real switches."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from starlette.requests import Request
import api_server as api
from src import notifications as mail
from src.config.settings import AppConfig
from src.strategy.adapters import FuzzyMAAdapter


class Views(unittest.IsolatedAsyncioTestCase):
    async def test_switches(self):
        with TemporaryDirectory() as tmp, patch.object(mail, "SETTINGS", Path(tmp)/"notifications.json"):
            origin = "http://local.test"
            async def write(body, source=origin):
                headers=[(b"origin",source.encode()),(b"x-quant-ui",b"preferences"),(b"content-type",b"application/json")]
                async def receive():
                    return {"type":"http.request","body":json.dumps(body).encode()}
                req=Request({"type":"http","method":"POST","headers":headers}, receive)
                with patch("src.config.settings.get_config", return_value=AppConfig(notification_origin=origin)):
                    return (await mail.notifications(req)).status_code
            obj=dict(strategy="fuzzy_ma",kind="stock",enabled=False)
            self.assertEqual(await write(obj,"https://unrelated.example"),403)
            self.assertEqual(await write(dict(obj,enabled="true")),400)
            self.assertEqual(await write(dict(obj,kind="all")),400)
            self.assertFalse(mail.SETTINGS.exists())
            self.assertEqual(await write(obj),200)
            self.assertEqual(await write(dict(obj,strategy="tea_radical_nature",kind="etf")),200)
            self.assertEqual(mail.read_preferences(),{"fuzzy_ma":dict(etf=True,stock=False),
                                                      "tea_radical_nature":dict(etf=False,stock=True)})
            self.assertEqual(mail.SETTINGS.stat().st_mode & 0o777,0o600)

    async def test_empty_then_new(self):
        with TemporaryDirectory() as tmp:
            strategy="fuzzy_ma"
            cfg=AppConfig(signal_root_dir=tmp,price_root_dir=tmp,stock_name_csv_path="")
            adapter=FuzzyMAAdapter(cfg)
            directory=Path(tmp)/("trade_point_live_inference_"+strategy)
            directory.mkdir()
            async def rows(asset=None):
                req=SimpleNamespace(query_params={} if not asset else {"asset":asset},path_params={"name":strategy})
                result=await api.strategy_stocks(req)
                return [r["code"] for r in json.loads(result.body)["stocks"]]
            with patch.object(api,"config",cfg), patch.object(api.registry,"get",return_value=adapter), \
                    patch.object(api.registry,"list_names",return_value=[strategy]), patch.object(api,"_overviews",{}):
                self.assertEqual(await rows(),[])
                self.assertEqual(await rows("stock"),[])
                for c in ["510300","002738"]:
                    (directory/f"A_{c}_d.csv").write_text("2026-12-15,4,buy,1,0.7\n")
                    (Path(tmp)/f"live_bar_A_{c}_d.csv").write_text("time,open,high,low,close,volume\n2026-12-15,4,5,3,4,500\n")
                self.assertEqual(await rows("stock"),["002738"])
                self.assertEqual(await rows(),["510300"])
                self.assertEqual(await rows("etf"),["510300"])
                self.assertEqual(await rows("stock"),["002738"])
