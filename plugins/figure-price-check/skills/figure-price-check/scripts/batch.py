"""Check an entire MFC CSV. Only validated public barcodes leave the machine."""

import argparse
import csv
import datetime as dt
import json
import os
import re
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib import error, parse

from compare import STORES, Unclear, check_jan, get_page, plain, search


def manifest(path):
    """Retain row identity and status. Never propagate free-form notes or payments."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        src = csv.DictReader(f)
        if not {"ID", "Title", "Barcode", "Count", "Status"}.issubset(
            src.fieldnames or []
        ):
            raise Unclear("Expected MFC columns ID, Title, Barcode, Count and Status.")
        rows = []
        for n, row in enumerate(src, 2):
            ident = (row.get("ID") or "").strip()
            qty = (row.get("Count") or "").strip()
            if not re.fullmatch("[0-9]{1,15}", ident) or not re.fullmatch(
                "[1-9][0-9]{0,6}", qty
            ):
                raise Unclear(f"Check MFC ID and count at record {n}.")
            raw = (row.get("Barcode") or "").strip()
            try:
                code = check_jan(raw)
                route = "barcode"
            except Unclear:
                code = None
                route = "invalid" if raw else "missing"
            rows.append(
                {
                    "id": ident,
                    "title": (row.get("Title") or "").strip(),
                    "count": int(qty),
                    "status": (row.get("Status") or "").strip(),
                    "jan": code,
                    "route": route,
                    "category": (row.get("Category") or "").strip(),
                    "release": (row.get("Release Date") or "").strip(),
                }
            )
    codes = Counter(r["jan"] for r in rows)
    ids = Counter(r["id"] for r in rows)
    for r in rows:
        if r["jan"] and codes[r["jan"]] > 1:
            r["route"] = "shared"
        if ids[r["id"]] > 1:
            r["route"] = "repeated_id"
    return rows


def products(body):
    for block in re.findall(
        r"""<script\b[^>]*type\s*=\s*["']application/ld\+json["'][^>]*>(.*?)</script>""",
        body,
        re.DOTALL | re.IGNORECASE,
    ):
        try:
            stack = [json.loads(block)]
        except (ValueError, RecursionError):
            continue
        while stack:
            obj = stack.pop()
            if isinstance(obj, list):
                stack.extend(obj)
            if not isinstance(obj, dict):
                continue
            if obj.get("@type") in (
                "Product",
                "https://schema.org/Product",
                "http://schema.org/Product",
            ):
                yield obj
            for k in ("@graph", "mainEntity", "hasVariant"):
                if k in obj:
                    stack.append(obj[k])


def gtins(obj):
    return {
        str(obj[k]).strip()
        for k in ("gtin", "gtin8", "gtin12", "gtin13", "gtin14")
        if obj.get(k)
    }


def read_product(store, code, url, body):
    """Check the linked page independently of the search card."""
    check_jan(code)
    base = "https://" + STORES[store][1]
    if (
        not re.fullmatch(re.escape(base) + r"/products/[a-zA-Z0-9_%.-]+", url)
        or ".." in url
    ):
        raise Unclear("Unexpected product URL.")
    found = list(products(body))
    if len(found) != 1:
        raise Unclear("Expected one product on the listing page.")
    prod = found[0]
    name = plain(str(prod.get("name") or ""))
    if not name or len(name) > 380:
        raise Unclear("Missing or unclear listing name.")
    if gtins(prod):
        if gtins(prod) != {code}:
            raise Unclear("Listing GTIN differs from search.")
        basis = "gtin"
    elif store == "ninoma" and str(prod.get("sku")) == code:
        basis = "sku"
    else:
        raise Unclear("No matching identifier on the listing.")
    raw = prod.get("offers")
    offers = []
    for item in raw if isinstance(raw, list) else [raw]:
        if not isinstance(item, dict) or item.get("@type") != "Offer":
            raise Unclear("Expected individual offers.")
        if gtins(item) and gtins(item) != {code}:
            raise Unclear("Offer GTIN does not match product.")
        for obj in (prod, item):
            if (
                obj.get("url")
                and parse.urljoin(url, str(obj["url"])).split("?")[0] != url
            ):
                raise Unclear("Different product on the listing.")
        cond = {"NewCondition": "new", "UsedCondition": "preowned"}.get(
            str(item.get("itemCondition")).rsplit("/", 1)[-1], "unspecified"
        )
        status = {
            "InStock": "in_stock",
            "OutOfStock": "sold_out",
            "SoldOut": "sold_out",
            "PreOrder": "preorder",
            "BackOrder": "backorder",
        }.get(str(item.get("availability")).rsplit("/", 1)[-1], "review")
        if status == "in_stock" and re.search(
            r"\b(?:pre|back)[ -]?order\b", name, re.IGNORECASE
        ):
            status = "review"
        cur = item.get("priceCurrency")
        value = None
        if status == "in_stock":
            try:
                v = Decimal(str(item.get("price")))
            except InvalidOperation:
                raise Unclear("Invalid listing price.")
            if (
                cur not in ("USD", "JPY")
                or not v.is_finite()
                or not 0 < v < 10**10
                or v != v.quantize(Decimal("1" if cur == "JPY" else "0.01"))
            ):
                raise Unclear("Check amount or currency.")
            value = float(v)
        offers.append(
            {"condition": cond, "stock": status, "currency": cur, "price": value}
        )
    if not offers or len({a["condition"] for a in offers}) != len(offers):
        raise Unclear("No offers or multiple variants in one condition.")
    return {"title": name, "basis": basis, "offers": offers}


def reconcile(store, code, card, body):
    page = read_product(store, code, card["url"], body)
    # A page may reveal a condition omitted on the card, or disagree on availability.
    for a in page["offers"]:
        pairs = [
            o
            for o in card["offers"]
            if o["condition"] == a["condition"]
            or (
                len(card["offers"]) == len(page["offers"]) == 1
                and "unspecified" in (o["condition"], a["condition"])
            )
        ]
        if not pairs and all(
            x["stock"] in ("sold_out", "in_stock") for x in card["offers"]
        ):
            a["agreement"] = "page_only"
        elif len(pairs) != 1 or pairs[0]["stock"] != a["stock"]:
            a["agreement"] = "stock_or_variant_conflict"
        elif a["stock"] == "in_stock" and (pairs[0]["price"], pairs[0]["currency"]) != (
            a["price"],
            a["currency"],
        ):
            a["agreement"] = "price_changed"
        else:
            a["agreement"] = "consistent"
    return page


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def fresh(path, hours):
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        age = dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(
            obj["checked_at"]
        )
        if dt.timedelta(0) <= age < dt.timedelta(hours=hours):
            return obj
    except (OSError, ValueError, KeyError, TypeError):
        pass


def save(path, obj):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, delete=False, encoding="utf-8"
    ) as tmp:
        json.dump(obj, tmp, ensure_ascii=False, indent=2, allow_nan=False)
    os.replace(tmp.name, path)


def scan(store, codes, folder, details=True, hours=24, delay=1.5, fetch=get_page):
    previous = None

    def paced(url):
        nonlocal previous
        if previous is not None:
            time.sleep(max(0, previous + delay - time.monotonic()))
        previous = time.monotonic()
        text = fetch(url)
        if re.search(
            r"<title[^>]*>[^<]*(just a moment|captcha|attention required|access denied|security check|are you human)",
            text,
            re.IGNORECASE,
        ):
            raise Unclear("Access challenge")
        return text

    results = {}
    stopped = False
    failures = 0
    for code in codes:
        check_jan(code)
        path = folder / "cache" / store / (code + ".json")
        old = fresh(path, hours)
        if (
            old
            and old.get("jan") == code
            and old.get("store") == STORES[store][0]
            and (not details or old.get("details"))
        ):
            results[code] = old
            if old.get("stop"):
                stopped = True
            continue
        if stopped:
            results[code] = {"state": "skipped_after_stop", "offers": []}
            continue
        r = search(store, code, fetch=paced)
        r.update(jan=code, checked_at=stamp(), details=details)
        if (
            details
            and r.get("url")
            and any(o["stock"] != "sold_out" for o in r["offers"])
        ):
            try:
                r["page"] = reconcile(store, code, r, paced(r["url"]))
            except error.HTTPError as exc:
                r.update(page_error="HTTP " + str(exc.code), http=exc.code)
            except (OSError, ValueError) as exc:
                r.update(page_error=str(exc)[:128])
        failures = failures + 1 if r.get("http") or r["state"] == "review" else 0
        if (
            r.get("http") in (401, 403, 429)
            or "Access challenge" in (r.get("reason"), r.get("page_error"))
            or failures >= 5
        ):
            stopped = r["stop"] = True
        save(path, r)
        results[code] = r
    return results


def edition_flags(title, listing):
    """Conservative triage. An empty list is not proof of an exact edition."""
    issues = []

    def number(s):
        m = re.search(
            r"\b(?:figma|nendoroid|figfix)\s*\(?\s*#?((?:[A-Z]{2,3}-)?\d{2,4}[ab]?)\b",
            s,
            re.IGNORECASE,
        )
        return re.sub(r"(?<![0-9])0+(?=[0-9])", "", m[1].lower()) if m else ""

    a, b = number(title), number(listing)
    if a and b and a != b:
        issues.append("number")
    for line in (r"figma(?:plus)?", "nendoroid", "metal build", "figfix"):
        if re.search(r"\b" + line + r"\b", title, re.IGNORECASE) and not re.search(
            r"\b" + line + r"\b", listing, re.IGNORECASE
        ):
            issues.append("line")
            break
    for token in ("dx", "bare leg", "bareleg", "deluxe"):
        if bool(re.search(r"\b" + token + r"\b", title, re.IGNORECASE)) != bool(
            re.search(r"\b" + token + r"\b", listing, re.IGNORECASE)
        ):
            issues.append("variant")
            break
    if (
        "figfix" in listing.lower()
        and "figfix" not in title.lower()
        and "figma" in title.lower()
    ):
        issues.append("mixed_line")
    if re.search(
        r"\b(?:bundle|collector.s edition|bonus set)\b", listing, re.IGNORECASE
    ) and not re.search(
        r"\b(?:bundle|collector.s edition|bonus set)\b", title, re.IGNORECASE
    ):
        issues.append("bundle")
    return issues


def annotate(rows, results):
    for row in rows:
        row["flags"] = {}
        if not row["jan"]:
            continue
        for store, by_code in results.items():
            hit = by_code[row["jan"]]
            if hit.get("title"):
                issues = set(edition_flags(row["title"], hit["title"]))
                if "page" in hit:
                    issues.update(edition_flags(row["title"], hit["page"]["title"]))
                release = row.get("release", "")
                if (
                    re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", release)
                    and release > (hit.get("checked_at") or stamp())[:10]
                ):
                    issues.add("future_release")
                if issues:
                    row["flags"][store] = sorted(issues)


def run(rows, folder, stores, **kwargs):
    codes = list(dict.fromkeys(r["jan"] for r in rows if r["jan"]))

    def collect(store):
        return store, scan(store, codes, folder, **kwargs)

    with ThreadPoolExecutor(max_workers=len(STORES)) as pool:
        results = dict(pool.map(collect, dict.fromkeys(stores)))
    annotate(rows, results)
    report = {
        "generated": stamp(),
        "rows": rows,
        "stores": results,
        "routes": dict(Counter(r["route"] for r in rows)),
        "status": dict(Counter(r["status"] for r in rows)),
    }
    save(folder / "report.json", report)
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--csv", type=Path, required=True)
    cli.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Private directory for report.json and cache",
    )
    cli.add_argument("--store", action="append", choices=list(STORES))
    cli.add_argument("--cards-only", action="store_true")
    cli.add_argument(
        "--cache-hours", type=int, default=24, choices=range(1, 169), metavar="1..168"
    )
    cli.add_argument(
        "--status", action="append", help="Repeat to filter MFC status. Default all."
    )
    cli.add_argument(
        "--offline", action="store_true", help="Validate rows and summarize routes only"
    )
    args = cli.parse_args()
    try:
        rows = [
            r
            for r in manifest(args.csv)
            if not args.status or r["status"] in args.status
        ]
        if not rows:
            raise Unclear("No MFC rows in scope.")
        print("Rows", len(rows), dict(Counter(r["route"] for r in rows)), flush=True)
        if not args.offline:
            if args.csv.resolve() == (args.out / "report.json").resolve():
                raise Unclear("Keep the input separate from the report.")
            data = run(
                rows,
                args.out,
                args.store or STORES,
                details=not args.cards_only,
                hours=args.cache_hours,
            )
            for name, results in data["stores"].items():
                print(name, dict(Counter(r["state"] for r in results.values())))
    except (OSError, ValueError, csv.Error) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
