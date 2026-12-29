"""Full collection checks with synthetic listings and no live requests."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError

sys.path.insert(
    0,
    str(
        Path(__file__).resolve().parents[1]
        / "plugins/figure-price-check/skills/figure-price-check/scripts"
    ),
)
import batch
import compare
from test_figure import CODE, SECOND, URL, listing, page, solar


def product(code=CODE, amount=20, stock="InStock", **extra):
    obj = {
        "@type": "Product",
        "name": "Demo",
        "gtin13": code,
        "url": URL,
        "offers": [
            {
                "@type": "Offer",
                "url": URL + "?variant=123",
                "itemCondition": "https://schema.org/NewCondition",
                "availability": "https://schema.org/" + stock,
                "priceCurrency": "USD",
                "price": amount,
            }
        ],
        **extra,
    }
    return (
        '<script type="application/ld+json">'
        + json.dumps({"@graph": [obj]})
        + "</script>"
    )


class TestBatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.file = self.folder / "input.csv"
        self.file.write_text(
            "ID,Title,Status,Count,Barcode,Note,Price,Price\n"
            f"12,Sample,Owned,2,{CODE},private,1,2\n"
            f"13,Deluxe,Wished,1,{CODE},private,1,2\n"
            f"14,Other,Ordered,1,{SECOND},private,1,2\n"
            "15,Missing,Owned,1,,private,1,2\n"
            "16,Invalid,Owned,1,1000,private,1,2\n",
            encoding="utf-8-sig",
        )
        self.card = compare.parse_page(
            "solaris", CODE, listing(solar("brand-new", "Brand new", "$20"))
        )

    def test_replay_deduplicates_and_drops_notes(self):
        urls = []

        def fetch(url):
            urls.append(url)
            return page(n=0, code=CODE if CODE in url else SECOND)

        rows = batch.manifest(self.file)
        self.assertEqual(
            [r["route"] for r in rows],
            ["shared", "shared", "barcode", "missing", "invalid"],
        )
        for _ in range(2):
            a = batch.run(rows, self.folder, ["solaris"], delay=0, fetch=fetch)
        self.assertEqual(len(urls), 2)
        self.assertEqual(a["status"], {"Owned": 3, "Wished": 1, "Ordered": 1})
        self.assertEqual(
            sum(r["count"] for r in a["rows"] if r["status"] == "Owned"), 4
        )
        self.assertNotIn("private", json.dumps(a) + str(urls))
        self.assertNotIn("Sample", str(urls))
        self.assertEqual(json.loads((self.folder / "report.json").read_text()), a)

    def test_invalid_counts(self):
        self.file.write_text(self.file.read_text().replace("Owned,2", "Owned,-2"))
        with self.assertRaises(compare.Unclear):
            batch.manifest(self.file)

    def test_rate_limit_stops_per_store(self):
        def fetch(url):
            if "ninoma" in url:
                return page(n=0, code=CODE if CODE in url else SECOND)
            raise HTTPError(url, 429, "Limit", {}, None)

        a = batch.run(
            batch.manifest(self.file),
            self.folder,
            ["solaris", "ninoma"],
            delay=0,
            fetch=fetch,
        )["stores"]
        self.assertEqual(a["solaris"][SECOND]["state"], "skipped_after_stop")
        self.assertEqual(a["ninoma"][SECOND]["state"], "no_match")

    def test_blocked_product_stops(self):
        def fetch(url):
            return (
                "<title>Just a moment</title>"
                if url == URL
                else listing(solar("brand-new", "Brand new", "$20"))
            )

        a = batch.scan("solaris", [CODE, SECOND], self.folder, delay=0, fetch=fetch)
        self.assertTrue(a[CODE]["stop"])
        self.assertEqual(a[SECOND]["state"], "skipped_after_stop")

    def test_bad_or_ambiguous_product(self):
        for html in (
            product(SECOND),
            product() + product(),
            product(amount="NaN"),
            product(amount=-1),
            product(url="https://other.example/x"),
            product(offers=[]),
        ):
            with self.assertRaises(compare.Unclear):
                batch.read_product("solaris", CODE, URL, html)

    def test_reconcile_price_and_stock(self):
        for args, label in [
            ({}, "consistent"),
            ({"amount": 25}, "price_changed"),
            ({"stock": "OutOfStock"}, "stock_or_variant_conflict"),
        ]:
            p = batch.reconcile("solaris", CODE, self.card, product(**args))
            self.assertEqual(p["basis"], "gtin")
            self.assertEqual(p["offers"][0]["agreement"], label)
            if "stock" in args:
                self.assertIsNone(p["offers"][0]["price"])

    def test_sku_is_not_gtin(self):
        url = "https://ninoma.com/products/sample"
        html = product(code="", sku=CODE).replace(URL, url)
        self.assertEqual(batch.read_product("ninoma", CODE, url, html)["basis"], "sku")
        with self.assertRaises(compare.Unclear):
            batch.read_product("solaris", CODE, URL, product(code="", sku=CODE))

    def test_preorders(self):
        card = listing(
            solar("pre-order", "Pre Order", "$50")
            + solar("release", "Release", "15 Dec 2030")
        )
        r = compare.parse_page("solaris", CODE, card)
        self.assertEqual([o["stock"] for o in r["offers"]], ["preorder"])
        for tag, expected in [
            ("Pre-Order", "preorder"),
            ("Pre-Order Closed", "preorder_closed"),
        ]:
            k = page(
                '<div class="search-page"><div class="inner product-item"><div class="product-label">'
                + tag
                + '</div><a class="product-title" href="/products/demo">Demo</a></div></div>'
            )
            offer = compare.parse_page("kappa", CODE, k)["offers"][0]
            self.assertEqual(offer["stock"], expected)
            self.assertIsNone(offer["price"])

    def test_edition_flags(self):
        self.assertEqual(
            batch.edition_flags("Figma (#SP-122)", "figFIX #EX-020"),
            ["number", "line", "mixed_line"],
        )
        self.assertEqual(
            batch.edition_flags("Figma (#123)", "Figma #123-DX"), ["variant"]
        )
        self.assertEqual(batch.edition_flags("figma (#123)", "figma #123"), [])
        self.assertIn(
            "bundle", batch.edition_flags("Figma (#SP-102)", "Game Collector's Edition")
        )

    def test_annotate_each_shared_row_separately(self):
        rows = [
            {"title": "Figma (#100)", "jan": CODE},
            {"title": "Figma (#100-DX)", "jan": CODE},
        ]
        batch.annotate(rows, {"solaris": {CODE: {"title": "Figma #100 DX"}}})
        self.assertEqual(rows[0]["flags"], {"solaris": ["variant"]})
        self.assertEqual(rows[1]["flags"], {})

    def test_number_padding_and_sets(self):
        self.assertEqual(batch.edition_flags("Figma (42)", "Figma #042"), [])
        self.assertEqual(batch.edition_flags("figma plus", "figmaPLUS"), [])
        self.assertIn(
            "mixed_line", batch.edition_flags("Figma (42)", "Figma #042 & figFIX")
        )
