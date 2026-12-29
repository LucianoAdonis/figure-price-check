"""Read-only, on-demand public search for one figure. Python 3.9+ stdlib."""

import argparse
import csv
import datetime as dt
import html
import json
import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from urllib import error, parse, request

STORES = {
    "solaris": ("Solaris Japan", "solarisjapan.com"),
    "ninoma": ("Ninoma", "ninoma.com"),
    "kappa": ("Kappa Hobby", "www.kappahobby.com"),
}


class Unclear(ValueError):
    pass


def check_jan(code):
    if not re.fullmatch(r"(?:[0-9]{8}|[0-9]{12,14})", code):
        raise Unclear("Enter a JAN/EAN/UPC/GTIN as digits, retaining initial zeroes.")
    if (
        len(set(code)) == 1
        or sum(int(v) * (3 if i % 2 else 1) for i, v in enumerate(code[::-1])) % 10
    ):
        raise Unclear(
            "Invalid barcode check digit. Verify the edition with the manufacturer."
        )
    return code


def mfc_id(item):
    """Reduce an item link to digits. Never pass the original URL to a client."""
    match = re.fullmatch(
        r"(?:(?:https?://)?(?:(?:www|[a-z]{2})\.)?myfigurecollection\.net/item/)?"
        r"([1-9][0-9]{0,14})/?(?:[?#][^\s]*)?",
        item.strip(),
        re.IGNORECASE,
    )
    if not match:
        raise Unclear("Expected an MFC item number or public /item/ URL.")
    return match[1]


def lookup(path, item):
    ident = mfc_id(item)
    with open(path, encoding="utf-8-sig", newline="") as src:
        rows = list(csv.DictReader(src))
    found = [r for r in rows if r.get("ID") == ident]
    if len(found) != 1:
        raise Unclear("Missing or ambiguous MFC ID in the selected export.")
    row = found[0]
    code = row.get("Barcode", "").strip()
    if not code:
        raise Unclear(
            "No barcode. Resolve the exact release by title and manufacturer."
        )
    if len([r for r in rows if r.get("Barcode", "").strip() == code]) != 1:
        raise Unclear(
            "Shared barcode. Verify standard, DX or other variants individually."
        )
    return check_jan(code), {
        "id": ident,
        "title": row.get("Title", ""),
        "url": "https://myfigurecollection.net/item/" + ident,
    }


def plain(s):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", s)).split())


def take(pattern, s):
    m = re.search(pattern, s, re.IGNORECASE | re.DOTALL)
    if not m:
        raise Unclear("Store markup changed or expected field absent.")
    return m[1]


def money(s, currency):
    s = plain(s).replace("\u00a0", " ").strip()
    prefix = {"USD": r"(?:US\$|\$)", "JPY": r"[¥￥]"}.get(currency)
    if not prefix:
        raise Unclear("Unsupported display currency.")
    m = re.fullmatch(
        prefix
        + r"\s*((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?)(?:\s+"
        + currency
        + ")?",
        s,
    )
    if not m:
        raise Unclear("Could not isolate a single current price.")
    n = Decimal(m[1].replace(",", ""))
    if n <= 0 or (currency == "JPY" and n != int(n)):
        raise Unclear("Price missing or inconsistent.")
    return int(n) if n == int(n) else float(n)


def normalize(s):
    s = unicodedata.normalize("NFKD", s.casefold()).replace("ν", "v")
    return " ".join(
        re.findall(
            r"[a-z0-9]+|[^\x00-\x7F]+",
            "".join(c for c in s if not unicodedata.combining(c)),
        )
    )


def product_url(fragment, store):
    path = take(r"""href=["'](/products/[^"'?#]+)(?:[?#][^"']*)?["']""", fragment)
    if not re.fullmatch("/products/[a-zA-Z0-9_%.-]+", path) or ".." in path:
        raise Unclear("Unexpected product path.")
    return "https://" + STORES[store][1] + path


def parse_page(store, code, body, expect=()):
    head = plain(take(r"<title[^>]*>(.*?)</title>", body))
    if code not in head:
        raise Unclear("Unexpected search response.")
    total = int(take(r"Search:\s*(\d+) results? found", head))
    if total == 0:
        return {"state": "no_match", "offers": []}
    if total != 1:
        return {"state": "multiple_results", "count": total, "offers": []}
    cur = take(r'Shopify\.currency\s*=\s*\{\s*"active"\s*:\s*"([A-Z]{3})"', body)
    offers = []

    def add(condition, status, price=None):
        offers.append(
            {
                "condition": condition,
                "stock": status,
                "currency": cur,
                "price": money(price, cur) if status == "in_stock" and price else None,
            }
        )

    if store == "solaris":
        card = take(r'<a\b[^>]*class="product-link"([^>]*>.*?</a>)', body)
        title = plain(take(r'<h3 class="title">(.*?)</h3>', card))
        for kind, block in re.findall(
            r'<div class="product-label product-label--([\w-]+)[^"]*">(.*?)</div>',
            card,
            re.DOTALL,
        ):
            label = plain(
                take(r'<span class="product-label__title">(.*?)</span>', block)
            ).lower()
            cond = {
                "brand new": "new",
                "pre owned": "preowned",
                "pre-owned": "preowned",
            }.get(label, "unspecified")
            if kind == "release":
                continue  # Release date badge, not a second offer.
            if kind == "pre-order":
                add("unspecified", "preorder")
            elif kind == "sold-out":
                add(cond, "sold_out")
            elif (kind, cond) in [("brand-new", "new"), ("pre-owned", "preowned")]:
                prices = re.findall(
                    r'<span class="money">(.*?)</span>', block, re.DOTALL
                )
                if len(prices) != 1 or re.search(
                    r"pre[\s-]?order|back[\s-]?order", plain(block), re.IGNORECASE
                ):
                    add(cond, "review")
                else:
                    add(cond, "in_stock", prices[0])
            else:
                add(cond, "review")
    elif store == "ninoma":
        card = take(
            r'(<div\s+class="productitem"\s+data-product-item-content.*?)(?:</main>|</section>|<footer|$)',
            body,
        )[:22000]
        title = plain(take(r'<h2 class="productitem--title">(.*?)</h2>', card))
        condition = (
            "preowned"
            if re.search("pre[- ]?owned|used", title, re.IGNORECASE)
            else "unspecified"
        )
        if "productitem__badge--soldout" in card:
            add(condition, "sold_out")
        elif re.search(
            r"pre[\s-]?order|back[\s-]?order", plain(card[:11500]), re.IGNORECASE
        ):
            add(condition, "review")
        elif 'aria-label="Add to cart"' in card:
            ps = {
                plain(x)
                for x in re.findall(
                    r'<span class="money" data-price\s*>(.*?)</span>', card, re.DOTALL
                )
                if plain(x)
            }
            if len(ps) != 1:
                raise Unclear("No unique display price.")
            add(condition, "in_stock", ps.pop())
        else:
            add(condition, "review")
    else:
        body = take(r'(<div class="search-page[^>]*>.*)', body)
        card = take(
            r'(<div class="inner product-item[^"]*".*?)(?:</main>|<footer|$)', body
        )[:12500]
        title = plain(take(r'<a class="product-title[^"]*"[^>]*>(.*?)</a>', card))
        tag = plain(take(r'<div class="product-label">(.*?)</div>', card)).lower()
        if tag == "in stock":
            box = take(r'<div class="price-box">(.*?)</div>', card)
            if "special-price" in box:
                box = box.split("special-price", 1)[1]
            ps = re.findall(r'<span class="?money"?\s*>(.*?)</span>', box, re.DOTALL)
            if len(ps) != 1:
                raise Unclear("No unique current price.")
            add("unspecified", "in_stock", ps[0])
        elif tag in ("pre-order", "preorder", "pre-order closed", "preorder closed"):
            add(
                "unspecified",
                "preorder_closed" if tag.endswith("closed") else "preorder",
            )
        elif tag in ("sold out", "out of stock"):
            add("unspecified", "sold_out")
        else:
            add("unspecified", "review")
    if not offers or not title or len(title) > 360:
        raise Unclear("No safe product match.")
    if any(
        not normalize(t) or " " + normalize(t) + " " not in " " + normalize(title) + " "
        for t in expect
    ):
        return {
            "state": "title_mismatch",
            "title": title,
            "url": product_url(card, store),
            "offers": [],
        }
    if re.search(r"\bpre[- ]?order\b|\bback[- ]?order\b", title, re.IGNORECASE):
        for offer in offers:
            if offer["stock"] == "in_stock":
                offer.update(stock="review", price=None)
    return {
        "state": "candidate",
        "title": title,
        "url": product_url(card, store),
        "identity": "single barcode search result, check edition",
        "offers": offers,
    }


class SameStore(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old = parse.urlsplit(req.full_url)
        new = parse.urlsplit(newurl)
        if new.netloc != old.netloc or new.scheme != "https" or new.path != old.path:
            raise Unclear("Unexpected redirect.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def get_page(url):
    req = request.Request(
        url,
        headers={
            "User-Agent": "FigurePriceCheck/1.0 (personal catalog price check)",
            "Accept": "text/html",
        },
    )
    with request.build_opener(SameStore).open(req, timeout=14) as res:
        if res.headers.get_content_type() != "text/html":
            raise Unclear("Expected HTML.")
        raw = res.read(3000001)
        if len(raw) > 3000000:
            raise Unclear("Response too large.")
        return raw.decode("utf-8", "replace")


def search(store, code, expect=(), fetch=get_page):
    check_jan(code)
    name, host = STORES[store]
    url = (
        "https://" + host + "/search?" + parse.urlencode({"q": code, "type": "product"})
    )
    out = {"store": name, "search": url, "offers": []}
    try:
        out.update(parse_page(store, code, fetch(url), expect))
    except error.HTTPError as e:
        out.update(state="rate_limited" if e.code == 429 else "http_error", http=e.code)
        if e.headers and e.headers.get("Retry-After"):
            out["retry_after"] = e.headers.get("Retry-After")
    except (OSError, ValueError) as e:
        out.update(state="review", reason=str(e)[:128])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--jan", help="Public JAN/EAN/UPC/GTIN")
    ap.add_argument("--mfc", help="MFC number or item URL")
    ap.add_argument("--csv", help="Local MFC export, not uploaded")
    ap.add_argument("--index", help="Local batch report.json or catalogue .sqlite3")
    ap.add_argument(
        "--url",
        "--product",
        action="append",
        default=[],
        help="MFC item or supported HTTPS product link",
    )
    ap.add_argument("--page", help="Saved public product HTML or JSON-LD file")
    ap.add_argument("--title", help="Public title and edition for store discovery")
    ap.add_argument(
        "--identify-only",
        action="store_true",
        help="Return barcode evidence without checking prices",
    )
    ap.add_argument(
        "--store",
        action="append",
        choices=list(STORES),
        help="Limit sources, repeatable",
    )
    ap.add_argument(
        "--expect", action="append", default=[], help="Require title phrase, repeatable"
    )
    ap.add_argument(
        "--extra-percent",
        type=Decimal,
        help="Optional replacement allowance, never a resale price",
    )
    args = ap.parse_args()
    try:
        from identity import resolve

        if args.csv and args.index:
            raise Unclear("Select either --csv or --index.")
        if not any((args.jan, args.mfc, args.url, args.page, args.title)):
            raise Unclear("Supply --jan, --mfc, --url, --page or --title.")
        if args.jan and any(
            (args.mfc, args.url, args.csv, args.index, args.page, args.title)
        ):
            raise Unclear("Use --jan alone or resolve the release by source.")
        urls = []
        for url in args.url:
            try:
                ident = mfc_id(url)
            except Unclear:
                urls.append(url)
            else:
                if args.mfc and mfc_id(args.mfc) != ident:
                    raise Unclear("Supply one MFC item at a time.")
                args.mfc = ident
        if args.extra_percent is not None and (
            not args.extra_percent.is_finite() or not 0 <= args.extra_percent <= 1000
        ):
            raise Unclear("Allowance must be between 0 and 1000 percent.")
        if args.jan:
            identity = {
                "state": "supplied",
                "jan": check_jan(args.jan),
                "mfc": None,
                "blocked": [],
            }
        else:
            identity = resolve(
                item=args.mfc,
                local=args.csv or args.index,
                urls=urls,
                page=args.page,
                title=args.title,
                stores=args.store,
            )
        code, meta = identity["jan"], identity["mfc"]
        # Preserve the requested ID as context in identity, but don't attach
        # unverified associations to product rows in HTML or Excel.
        if meta and not meta["title"] and code:
            meta = None
        if args.identify_only or not code:
            print(json.dumps(identity, ensure_ascii=False, indent=2))
            if not code:
                raise SystemExit(2)
            return
    except (OSError, ValueError, csv.Error) as err:
        ap.error(str(err))
    rows = [
        search(store, code, args.expect)
        if STORES[store][1] not in identity["blocked"]
        else {"store": STORES[store][0], "state": "skipped_after_stop", "offers": []}
        for store in dict.fromkeys(args.store or STORES)
    ]
    markup = args.extra_percent
    if markup is not None:
        for row in rows:
            for offer in row["offers"]:
                if offer["price"] is not None:
                    unit = Decimal(1) if offer["currency"] == "JPY" else Decimal("0.01")
                    v = Decimal(str(offer["price"])) * (1 + markup / 100)
                    offer["scenario"] = float(v.quantize(unit, rounding=ROUND_HALF_UP))
    print(
        json.dumps(
            {
                "jan": code,
                "mfc": meta,
                "identity": identity,
                "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(
                    timespec="seconds"
                ),
                "extra_percent": str(markup) if markup is not None else None,
                "results": rows,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
