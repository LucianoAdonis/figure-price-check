"""Offline tests. Synthetic shop snippets only."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
P = ROOT / "plugins/figure-price-check"
SK = P / "skills/figure-price-check"
sys.path.insert(0, str(SK / "scripts"))
import catalog as d
import compare as c

CODE = "4573102629968"
SECOND = "4570001514067"
URL = "https://solarisjapan.com/products/sample"


def page(card="", currency="USD", n=1, code=CODE):
    return (
        f"<title>Search: {n} result{'s' if n != 1 else ''} found for {code}</title>"
        + '<script>Shopify.currency = {"active":"'
        + currency
        + '"}</script>'
        + card
    )


def solar(kind, title, price):
    return (
        '<div class="product-label product-label--' + kind + ' relative">'
        '<span class="product-label__title">' + title + "</span>"
        '<span class="money">' + price + "</span></div>"
    )


def listing(labels):
    return page(
        '<a class="product-link" href="/products/sample?_pos=1"><h3 class="title">Metal Build Hi-Nu Gundam</h3>'
        + labels
        + "</a>"
    )


class Parse(unittest.TestCase):
    def test_distinct_conditions_and_utm(self):
        offers = c.parse_page(
            "solaris",
            CODE,
            listing(
                solar("brand-new", "Brand new", "$300")
                + solar("pre-owned", "Pre owned", "$181.29")
            ),
            ["Gundam"],
        )
        self.assertEqual(offers["url"], URL)
        self.assertEqual(
            [(r["condition"], r["price"]) for r in offers["offers"]],
            [("new", 300), ("preowned", 181.29)],
        )

    def test_unavailable_not_ranked(self):
        rec = c.parse_page(
            "solaris", CODE, listing(solar("sold-out", "Brand new", "$12.00"))
        )
        self.assertIsNone(rec["offers"][0]["price"])
        self.assertEqual(rec["offers"][0]["stock"], "sold_out")

    def test_wrong_title(self):
        rec = c.parse_page(
            "solaris", CODE, listing(solar("brand-new", "Brand new", "$134")), ["Exia"]
        )
        self.assertEqual(rec["state"], "title_mismatch")
        self.assertFalse(rec["offers"])

    def test_zero_and_multiple(self):
        for n, s in [(0, "no_match"), (2, "multiple_results")]:
            self.assertEqual(c.parse_page("solar", CODE, page(n=n))["state"], s)

    def test_ninoma(self):
        card = '<div class="productitem" data-product-item-content><h2 class="productitem--title"><a href="/products/sample">Gundam</a></h2><span data-price-compare>¥60,000</span><span class="money" data-price>¥46,032</span><button aria-label="Add to cart"></button></div>'
        self.assertEqual(
            c.parse_page("ninoma", CODE, page(card, "JPY"))["offers"][0]["price"], 46032
        )
        self.assertIsNone(
            c.parse_page(
                "ninoma",
                CODE,
                page(card + '<div class="productitem__badge--soldout"></div>', "JPY"),
            )["offers"][0]["price"]
        )

    def test_kappa_ignores_banner_and_original_price(self):
        card = '<div class="inner product-item"><a href="/products/banner">Other</a></div><div class="search-page collection-template"><div class="inner product-item on-sale"><div class="product-label">In stock</div><a class="product-title " href="/products/correct">Correct</a><div class="price-box"><span class=money>$500</span><span class="special-price"><span class=money>$350.50</span></span></div></div></div>'
        r = c.parse_page("kappa", CODE, page(card))
        self.assertEqual(r["offers"][0]["price"], 350.5)
        self.assertTrue(r["url"].endswith("/correct"))

    def test_stop_on_429_and_markup_changes(self):
        def limit(url):
            raise HTTPError(url, 429, "Limit", {"Retry-After": "60"}, None)

        self.assertEqual(
            c.search("solaris", CODE, fetch=limit)["state"], "rate_limited"
        )
        self.assertEqual(
            c.search("solaris", CODE, fetch=lambda url: page("new layout"))["state"],
            "review",
        )

    def test_ambiguous_currency(self):
        for value, cur in [
            ("$25", "JPY"),
            ("¥200", "USD"),
            ("€9", "EUR"),
            ("$10 – $40", "USD"),
            ("$0", "USD"),
        ]:
            with self.assertRaises(c.Unclear):
                c.money(value, cur)

    def test_identifiers(self):
        self.assertEqual(c.check_jan(CODE), CODE)
        for wrong in ["1", "0" * 13, "4573102629961", "400|price"]:
            with self.assertRaises(c.Unclear):
                c.check_jan(wrong)

    def test_mfc_csv(self):
        with tempfile.TemporaryDirectory() as path:
            f = Path(path) / "export.csv"
            f.write_text(
                "ID,Title,Barcode\n1,Alpha," + CODE + "\n2,Beta,\n",
                encoding="utf-8-sig",
            )
            self.assertEqual(
                c.lookup(f, "https://myfigurecollection.net/item/1")[0], CODE
            )
            with self.assertRaises(c.Unclear):
                c.lookup(f, "2")
            with f.open("a") as s:
                s.write("3,Alpha DX," + CODE + "\n")
            with self.assertRaises(c.Unclear):
                c.lookup(f, "1")

    def test_optional_cost_kept_separate(self):
        import io

        with (
            patch.object(
                sys,
                "argv",
                [
                    "compare",
                    "--jan",
                    CODE,
                    "--store",
                    "solaris",
                    "--extra-percent",
                    "30",
                ],
            ),
            patch.object(
                c, "search", return_value={"offers": [{"price": 80, "currency": "USD"}]}
            ),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            c.main()
            p = json.loads(out.getvalue())["results"][0]["offers"][0]
            self.assertEqual((p["price"], p["scenario"]), (80, 104))


class Catalog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = d.connect(Path(self.tmp.name) / "test.db")
        d.add_item(self.db, CODE, "Figure", "100")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_same_item_distinct_release(self):
        self.assertTrue(d.add_item(self.db, SECOND, "Reissue", "100")["added"])
        self.assertFalse(d.add_item(self.db, CODE, "Figure", "100")["added"])
        with self.assertRaises(c.Unclear):
            d.add_item(self.db, CODE, "Different figure")

    def test_price_upgrade_and_no_downgrade(self):
        args = (self.db, CODE, URL, "offer", "new")
        d.record(*args, 12, "USD", "search_candidate")
        self.assertTrue(d.record(*args, "12.00", "USD", "reviewed")["promoted"])
        self.assertEqual(
            d.record(*args, 12, "USD", "search_candidate")["source"], "reviewed"
        )
        with self.assertRaises(c.Unclear):
            d.record(*args, 13, "USD")
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM observations").fetchone()[0], 1
        )

    def test_separate_sale(self):
        d.record(self.db, CODE, URL, "offer", "new", 12, "USD")
        d.record(self.db, CODE, URL, "sold", "new", 13, "USD")
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM observations").fetchone()[0], 2
        )
        with self.assertRaises(c.Unclear):
            d.record(self.db, CODE, URL, "offer", "new", "NaN", "USD")

    def test_stores_require_evidence(self):
        t = "https://shop.example/search?searchkey={query}"
        d.register(self.db, "shop.example", t)
        self.assertEqual(len(d.links(self.db, "hi nu")), 3)
        u = "https://shop.example/item"
        with self.assertRaises(c.Unclear):
            d.verify_site(self.db, u, CODE, observed=SECOND, listing="Figure")
        with self.assertRaises(c.Unclear):
            d.record(self.db, CODE, u, "offer", "new", 10, "USD")
        d.verify_site(self.db, u, CODE, observed=CODE, listing="Figure")
        self.assertEqual(
            d.links(self.db, "hi nu")[-1]["url"],
            "https://shop.example/search?searchkey=hi+nu",
        )
        self.assertTrue(
            d.record(self.db, CODE, u, "offer", "new", 12, "USD")["recorded"]
        )

    def test_jsonld(self):
        f = Path(self.tmp.name) / "fixture.html"
        f.write_text(
            '<script type="application/ld+json">'
            + json.dumps(
                {"@graph": [{"@type": "Product", "name": "Correct", "gtin13": CODE}]}
            )
            + "</script>"
        )
        self.assertEqual(d.evidence(f, CODE), "Correct")
        with self.assertRaises(c.Unclear):
            d.evidence(f, SECOND)

    def test_no_private_paths_or_hosts(self):
        for u in [
            "http://shop.example",
            "https://127.0.0.1/",
            "https://shop.example@other.example/",
            "https://shop.example/search?token=XYZ",
            "https://other.example/",
        ]:
            with self.assertRaises(c.Unclear):
                d.public_link(u, "shop.example")

    def test_manifests(self):
        p = json.loads((P / "plugin.json").read_text())
        alt = json.loads((P / ".claude-plugin/plugin.json").read_text())
        for field in ["name", "version", "description"]:
            self.assertEqual(p[field], alt[field])
        for name in [
            ".claude-plugin/marketplace.json",
            ".agents/plugins/marketplace.json",
        ]:
            m = json.loads((ROOT / name).read_text())
            self.assertEqual(m["plugins"][0]["name"], p["name"])
            src = m["plugins"][0]["source"]
            self.assertEqual(
                (ROOT / (src if isinstance(src, str) else src["path"])).resolve(),
                P.resolve(),
            )
        self.assertTrue((SK / "SKILL.md").exists())


if __name__ == "__main__":
    unittest.main()
