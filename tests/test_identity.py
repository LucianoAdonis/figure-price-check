"""Offline checks for release discovery, using fictional shops' page fragments."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

SCRIPTS = (
    Path(__file__).resolve().parents[1]
    / "plugins/figure-price-check/skills/figure-price-check/scripts"
)
sys.path.insert(0, str(SCRIPTS))
import catalog
import compare
import identity as i

JAN = "4573102629968"
SECOND = "4570001514067"
MFC = "https://myfigurecollection.net/item/123"
TITLE = "Orbit Workshop Survey Mech"
S = "https://solarisjapan.com/products/sample"
K = "https://www.kappahobby.com/products/sample"


def product(code=JAN, title=TITLE):
    return json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "Product",
            "name": title,
            "gtin13": code,
        }
    )


def fake_page(url):
    if url == MFC:
        raise HTTPError(url, 403, "Forbidden", {}, None)
    if url in (S, K):
        return product()
    if url.startswith("https://solarisjapan.com/search?"):
        return f'<a class="product-link" href="/products/sample"><h3 class="title">{TITLE}</h3></a>'
    if url.startswith("https://www.kappahobby.com/search?"):
        return f'<a class="product-title" href="/products/sample">{TITLE}</a>'
    raise AssertionError(url)


class Identity(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.offline = Mock(side_effect=AssertionError("unexpected network"))

    def test_mfc_number_and_link(self):
        for value in (
            "123",
            MFC + "/?ref=ignored#top",
            "es.myfigurecollection.net/item/123",
            "http://www.myfigurecollection.net/item/123",
        ):
            self.assertEqual(compare.mfc_id(value), "123")
        for bad in (
            "0",
            "myfigurecollection.net/items/123",
            MFC + "/other",
            "https://other.example/item/123",
        ):
            with self.assertRaises(compare.Unclear):
                compare.mfc_id(bad)

    def test_label_html_and_leading_zeroes(self):
        for label in ("JANコード：", "EAN-13", "UPC", "GTIN", "Barcode"):
            body = f"<h1>Mech</h1><dt>{label}</dt><dd>0000000000017</dd>"
            self.assertEqual(i.extract(body), ("Mech", ["0000000000017"], False))
        self.assertEqual(
            i.extract(f'<h1>Mech</h1><meta itemprop="gtin13" content="{JAN}">')[1],
            [JAN],
        )

    def test_sku_comments_unlabeled_numbers_and_bad_codes_ignored(self):
        body = f"<h1>Sample</h1>SKU {JAN} <script>JAN: {JAN}</script> <!-- JAN {JAN} --> JAN 4573102629969"
        self.assertEqual(i.extract(body)[1], [])
        self.assertEqual(i.extract(product().replace("gtin13", "sku"))[1], [])

    def test_variants_or_multiple_fields_never_choose_first(self):
        for raw in (
            [json.loads(product()), json.loads(product(SECOND))],
            {
                "@type": "Product",
                "name": TITLE,
                "gtin": JAN,
                "offers": [{"gtin": SECOND}],
            },
        ):
            data = i.resolve(urls=[S], fetch=lambda _, raw=raw: json.dumps(raw))
            self.assertEqual(data["state"], "ambiguous")
            self.assertIsNone(data["jan"])

    def test_public_link_drops_tracking(self):
        get = Mock(return_value=product())
        result = i.resolve(urls=[S + "?ref=opaque#details", S], fetch=get)
        get.assert_called_once_with(S)
        self.assertEqual(result["jan"], JAN)
        self.assertNotIn("opaque", str(result))

    def test_refuse_arbitrary_hosts_or_variant_links(self):
        for bad in (
            K + "?variant=2",
            S + "/../../x",
            S + "%2Ftest",
            "https://127.0.0.1/products/x",
            "https://user@ninoma.com/products/x",
            "http://ninoma.com/products/x",
            "https://ninoma.com:443/products/x",
            "https://ninoma.com/search?q=x",
        ):
            with self.assertRaises(compare.Unclear):
                i.resolve(urls=[bad], fetch=self.offline)

    def test_amazon_japan_flag_without_network(self):
        with self.assertRaisesRegex(compare.Unclear, "manual-only"):
            i.resolve(urls=["https://www.amazon.co.jp/dp/EXAMPLE"], fetch=self.offline)

    def test_unverified_id_not_attached_to_offer(self):
        f = self.root / "item.json"
        f.write_text(product())
        with (
            patch.object(sys, "argv", ["compare", "--mfc", MFC, "--page", str(f)]),
            patch.object(compare, "search", return_value={"offers": []}),
            patch("sys.stdout", new_callable=io.StringIO) as output,
        ):
            compare.main()
        data = json.loads(output.getvalue())
        self.assertIsNone(data["mfc"])
        self.assertEqual(data["identity"]["mfc"]["url"], MFC)

    def test_read_public_item(self):
        get = Mock(return_value=f"<h1>{TITLE}</h1><dt>JAN</dt><dd>{JAN}</dd>")
        self.assertEqual(i.resolve(item=MFC + "?token=secret", fetch=get)["jan"], JAN)
        get.assert_called_once_with(MFC)

    def test_mfc_blocked_and_no_title(self):
        r = i.resolve(item=MFC, fetch=fake_page)
        self.assertEqual(
            (r["state"], r["research"], r["jan"]), ("unresolved", MFC, None)
        )
        self.assertIn("myfigurecollection.net", r["blocked"])

    def test_mfc_blocked_then_title_consensus(self):
        data = i.resolve(
            item=MFC, title=TITLE, stores=["solaris", "kappa"], fetch=fake_page, delay=0
        )
        self.assertEqual((data["state"], data["jan"]), ("resolved", JAN))
        self.assertEqual([x["source"] for x in data["evidence"]], [S, K])
        self.assertIn("unverified", str(data["notes"]))

    def test_two_independent_sources_needed(self):
        one = i.resolve(
            title=TITLE, stores=["kappa", "kappa"], fetch=fake_page, delay=0
        )
        self.assertEqual((one["state"], one["jan"]), ("candidate", None))

        def conflict(url):
            return product(SECOND) if url == S else fake_page(url)

        two = i.resolve(
            title=TITLE, stores=["kappa", "solaris"], fetch=conflict, delay=0
        )
        self.assertEqual((two["state"], two["jan"]), ("ambiguous", None))

    def test_multiple_search_hits_and_edition_mismatch(self):
        response = fake_page("https://www.kappahobby.com/search?")
        r = i.resolve(
            title=TITLE,
            stores=["kappa"],
            fetch=lambda _: response + response.replace("/sample", "/other"),
        )
        self.assertEqual(r["state"], "ambiguous")
        for suffix in (
            " DX",
            " Special Edition",
            " option parts set",
            " reissue",
            " bonus",
        ):
            self.assertFalse(i.compatible(TITLE, TITLE + suffix))
        self.assertTrue(i.compatible("Hi-Nu Gundam", "Metal Build Hi-ν Gundam"))
        self.assertFalse(i.compatible("figma 132", "figma 133"))
        r = i.resolve(
            urls=[S, K],
            fetch=lambda url: product(title=TITLE + (" DX" if url == K else "")),
        )
        self.assertEqual(r["state"], "ambiguous")

    def test_stop_on_challenge(self):
        get = Mock(return_value="<title>Just a moment...</title>")
        data = i.resolve(urls=[S, S + "2"], fetch=get)
        get.assert_called_once_with(S)
        self.assertEqual(data["blocked"], ["solarisjapan.com"])

    def test_private_local_lookup(self):
        f = self.root / "private.csv"
        f.write_text(f"ID,Title,Barcode,Notes\n123,{TITLE},{JAN},private text\n")
        r = i.resolve(item=MFC, local=f, fetch=self.offline)
        self.assertEqual(r["jan"], JAN)
        self.assertNotIn("private", str(r))
        self.assertIsNone(
            i.resolve(item=MFC, local=f, title="Other Mech", fetch=self.offline)["jan"]
        )
        self.assertIsNone(
            i.resolve(item=MFC, local=f, urls=[S], fetch=lambda _: product(SECOND))[
                "jan"
            ]
        )
        f.write_text(f.read_text() + f"234,Another,{JAN},\n")
        with self.assertRaises(compare.Unclear):
            i.resolve(item=MFC, local=f, fetch=self.offline)

    def test_index_and_saved_page(self):
        f = self.root / "report.json"
        f.write_text(
            json.dumps(
                {
                    "rows": [
                        {"id": "123", "title": TITLE, "jan": None, "route": "missing"}
                    ]
                }
            )
        )
        self.assertEqual(
            i.resolve(item=MFC, local=f, fetch=self.offline)["state"], "unresolved"
        )
        page = self.root / "product.json"
        page.write_text(product())
        self.assertEqual(
            i.resolve(item=MFC, local=f, page=page, fetch=self.offline)["jan"], JAN
        )
        page.write_text(product(title="Something else"))
        self.assertIsNone(
            i.resolve(item=MFC, local=f, page=page, fetch=self.offline)["jan"]
        )
        f.write_text("{}")
        with self.assertRaises(compare.Unclear):
            i.resolve(item=MFC, local=f, fetch=self.offline)

    def test_catalogue_reuse_and_reissue(self):
        path = self.root / "sample.sqlite3"
        with self.assertRaises(compare.Unclear):
            i.resolve(item=MFC, local=path, fetch=self.offline)
        self.assertFalse(path.exists())
        db = catalog.connect(path)
        self.addCleanup(db.close)
        catalog.add_item(db, JAN, TITLE, "123")
        db.commit()
        self.assertEqual(
            i.resolve(item=MFC, local=path, fetch=self.offline)["jan"], JAN
        )
        catalog.add_item(db, SECOND, TITLE, "123")
        db.commit()
        with self.assertRaises(compare.Unclear):
            i.resolve(item=MFC, local=path, fetch=self.offline)

    def test_entry_point_local_index(self):
        f = self.root / "report.json"
        f.write_text(json.dumps({"rows": [{"id": "123", "title": TITLE, "jan": JAN}]}))
        p = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / "compare.py"),
                "--url",
                MFC,
                "--index",
                str(f),
                "--identify-only",
            ],
            capture_output=True,
            check=True,
        )
        self.assertEqual(json.loads(p.stdout)["jan"], JAN)

    def test_cli_holds_prices_for_ambiguous_release(self):
        f = self.root / "item.html"
        f.write_text(f"<h1>{TITLE}</h1>JAN {JAN} or JAN {SECOND}")
        with (
            patch.object(sys, "argv", ["compare", "--page", str(f)]),
            patch.object(compare, "search", self.offline),
            patch("sys.stdout", new_callable=io.StringIO) as output,
            self.assertRaises(SystemExit) as exit,
        ):
            compare.main()
        self.assertEqual(exit.exception.code, 2)
        self.assertIsNone(json.loads(output.getvalue())["jan"])
