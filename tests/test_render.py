"""Offline presentation checks with fictional data."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SK = (
    Path(__file__).resolve().parents[1]
    / "plugins/figure-price-check/skills/figure-price-check"
)
sys.path.insert(0, str(SK / "scripts"))
import batch
import render


class TestReports(unittest.TestCase):
    def setUp(self):
        self.example = SK / "assets/example.json"
        self.input = json.loads(self.example.read_text())

    def test_single_card_is_provisional(self):
        m = render.prepare(
            {
                "jan": "0000000000017",
                "checked_at": "2026-01-15",
                "results": [
                    {
                        "state": "candidate",
                        "store": "Sample",
                        "url": "https://shop.example/a",
                        "title": "Demo",
                        "offers": [
                            {
                                "price": 18,
                                "currency": "USD",
                                "stock": "in_stock",
                                "condition": "new",
                            }
                        ],
                    }
                ],
            }
        )
        self.assertEqual(m["items"][0]["checks"][0]["stock"], "candidate")

    def test_shared_prices_cannot_enter_subtotals(self):
        self.input["items"].append(self.input["items"][0])
        out = render.prepare(self.input)
        self.assertTrue(
            all(i["route"] == "shared" for i in (out["items"][0], out["items"][-1]))
        )
        self.assertFalse(
            any(x["quality"] == "matched" for i in out["items"] for x in i["checks"])
        )

    def test_listing_text_inert(self):
        self.input["items"][0]["title"] = "</script><img src=x onerror=alert(1)>"
        body = render.html_view(render.prepare(self.input))
        self.assertNotIn("<img src=x", body)
        self.assertIn(r"\u003c/script", body)
        self.assertNotIn("__DATA__", body)

    def test_reject_bad_links_and_dates(self):
        for k, v in [
            ("url", "javascript:alert(1)"),
            ("date", "2026-02-30"),
            ("price", float("nan")),
            ("url", ""),
        ]:
            o = {**self.input["items"][0]["checks"][0], k: v}
            with self.assertRaises(ValueError):
                render.clean_check(o)

    def test_unavailable_is_never_priced(self):
        for stock in ("sold_out", "preorder", "review", "preorder_closed"):
            o = render.clean_check(
                {**self.input["items"][0]["checks"][0], "stock": stock}
            )
            self.assertIsNone(o["price"])
            self.assertNotEqual(o["quality"], "matched")

    def test_future_release_flag(self):
        rows = [{"title": "Demo", "release": "2030-01-00", "jan": "0000000000017"}]
        batch.annotate(
            rows,
            {"store": {"0000000000017": {"title": "Demo", "checked_at": "2026-01-01"}}},
        )
        self.assertIn("future_release", rows[0]["flags"]["store"])

    def test_html_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "view.html"
            with patch.object(
                sys,
                "argv",
                [
                    "render.py",
                    str(self.example),
                    "--output",
                    str(out),
                    "--extra-percent",
                    "30",
                ],
            ):
                render.main()
            self.assertEqual(list(Path(tmp).iterdir()), [out])
            self.assertIn("Orbit Workshop", out.read_text())
            self.assertIn('"extra": 30', out.read_text())
