"""Render one comparison, a batch, or curated results. No network calls."""

import argparse
import datetime as dt
import json
import math
import os
import re
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def link(value):
    val = str(value or "")
    if not val:
        return ""
    u = urlsplit(val)
    if (
        u.scheme != "https"
        or not u.hostname
        or u.netloc != u.hostname
        or not re.fullmatch(r"[a-zA-Z0-9.-]+", u.hostname)
        or re.search(r'[\s"<>\\\x00-\x1f]', val)
    ):
        raise ValueError("Expected a public HTTPS link")
    return val


def number(v):
    if v is None:
        return None
    if type(v) not in (int, float) or not math.isfinite(v) or not 0 < v < 1e13:
        raise ValueError("Expected a positive amount")
    return v


def clean_check(x):
    price = number(x.get("price"))
    cur = str(x.get("currency") or "")
    if price and not re.fullmatch("[A-Z]{3}", cur):
        raise ValueError("Expected a currency code")
    stock = x.get("stock", "review")
    quality = x.get("quality", "review")
    if not isinstance(quality, str) or not isinstance(stock, str):
        raise TypeError("Expected text for quality and stock")
    if stock not in ("in_stock", "average", "sold", "historical", "candidate"):
        price = None
    url = link(x.get("url"))
    if x.get("date"):
        dt.date.fromisoformat(str(x["date"])[:10])
    if price and (not url or not x.get("date")):
        raise ValueError("Supply date and public source for each price")
    if quality == "matched" and stock != "in_stock":
        quality = "review"
    return {
        "store": str(x["store"]),
        "title": str(x.get("title") or ""),
        "stock": stock,
        "condition": str(x.get("condition") or "unspecified"),
        "price": price,
        "currency": cur,
        "url": url,
        "quality": quality,
        "note": str(x.get("note") or ""),
        "date": str(x.get("date") or "")[:10],
    }


def observations(row, store, r, day):
    page = r.get("page", {})
    issues = row.get("flags", {}).get(store, [])
    if row["route"] != "barcode":
        issues = issues + [row["route"]]
    source = {
        "store": r.get("store", store),
        "title": page.get("title", r.get("title", "")),
        "url": r.get("url") or r.get("search"),
        "date": page.get("checked_at") or r.get("checked_at") or day,
    }
    offers = page.get("offers") or r.get("offers") or [{"stock": r["state"]}]
    for offer in offers:
        stock = offer["stock"]
        agreement = offer.get("agreement")
        quality = "review"
        notes = list(issues)
        if page:
            notes.append(page["basis"].upper())
            if agreement == "consistent" and not issues and stock == "in_stock":
                quality = "matched" if page["basis"] == "gtin" else "sku"
            elif agreement != "consistent":
                notes.append(agreement)
                if agreement == "stock_or_variant_conflict":
                    stock = next(
                        (
                            a["stock"]
                            for a in r["offers"]
                            if a["stock"] in ("preorder", "preorder_closed")
                        ),
                        "review",
                    )
        elif r.get("page_error"):
            notes.append(r["page_error"])
        elif stock == "in_stock":
            notes.append("Search card only")
        if stock == "in_stock" and quality == "review":
            stock = "candidate"
        yield clean_check(
            {
                **source,
                **offer,
                "quality": quality,
                "stock": stock,
                "note": ", ".join(notes),
            }
        )


def prepare(data):
    single = "results" in data
    day = data.get("generated") or data.get("checked_at", "")
    if single:
        meta = data.get("mfc") or {}
        rows = [
            {
                "title": meta.get("title")
                or next(
                    (x["title"] for x in data["results"] if x.get("title")), data["jan"]
                ),
                "id": meta.get("id", ""),
                "jan": data["jan"],
                "status": "Search",
                "count": 1,
                "route": "barcode",
            }
        ]
    else:
        rows = data.get("items", data.get("rows", []))
    items = []
    for row in rows:
        code = str(row.get("jan") or "")
        ident = str(row.get("id") or "")
        if "checks" in row:
            checks = [clean_check(x) for x in row["checks"]]
        else:
            hits = (
                [(x["store"], x) for x in data["results"]]
                if single
                else [(s, v[code]) for s, v in data["stores"].items() if code in v]
            )
            checks = [o for s, r in hits for o in observations(row, s, r, day)]
        qty = row.get("count", 1)
        if type(qty) is not int or qty < 1:
            raise ValueError("Expected positive unit count")
        items.append(
            {
                "title": str(row["title"]),
                "id": ident,
                "jan": code,
                "status": str(row.get("status", "Search")),
                "count": qty,
                "route": row.get("route", "manual"),
                "category": str(row.get("category", "")),
                "note": str(row.get("note", "")),
                "baseline": number(row.get("baseline")),
                "checks": checks,
            }
        )
    if not items:
        raise ValueError("No rows to render")
    codes = Counter(i["jan"] for i in items if i["jan"])
    ids = Counter(i["id"] for i in items if i["id"])
    for item in items:
        if codes[item["jan"]] > 1:
            item["route"] = "shared"
        elif ids[item["id"]] > 1:
            item["route"] = "repeated_id"
        if item["route"] != "barcode" or not item["jan"]:
            for o in item["checks"]:
                if o["quality"] == "matched":
                    o["quality"] = "review"
    return {"generated": day, "items": items, "context": str(data.get("context", ""))}


def html_view(model):
    raw = (
        json.dumps(model, ensure_ascii=False, allow_nan=False)
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )
    return (
        (ROOT / "assets/results.html")
        .read_text(encoding="utf8")
        .replace("__DATA__", raw)
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", type=Path)
    ap.add_argument("--output", type=Path, required=True, help="Choose .html or .xlsx")
    ap.add_argument("--extra-percent", type=float, help="Optional HTML cost scenario")
    args = ap.parse_args()
    out = args.output.resolve()
    if out == args.input.resolve() or out.suffix not in (".html", ".xlsx"):
        ap.error("Use a separate .html or .xlsx file")
    model = prepare(json.loads(args.input.read_text(encoding="utf-8-sig")))
    if args.extra_percent is not None:
        if not 0 <= args.extra_percent <= 1000 or out.suffix != ".html":
            ap.error("Use 0 to 1000 percent for HTML only")
        model["extra"] = args.extra_percent
    out.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as work:
        target = Path(work) / out.name
        if out.suffix == ".html":
            target.write_text(html_view(model), encoding="utf8")
        else:
            # Resolve the optional spreadsheet runtime from the invoking directory.
            builder = Path(
                os.environ.get("FIGURE_MODULES", Path.cwd() / "node_modules")
            ).resolve()
            if not (builder / "@oai/artifact-tool").is_dir():
                ap.error(
                    "Run from a folder with @oai/artifact-tool available. See references/output.md."
                )
            (Path(work) / "node_modules").symlink_to(builder, target_is_directory=True)
            js = Path(work) / "excel.mjs"
            js.write_bytes((ROOT / "scripts/excel.mjs").read_bytes())
            subprocess.run(
                [os.environ.get("FIGURE_NODE", "node"), str(js), str(target)],
                input=json.dumps(model),
                text=True,
                check=True,
            )
        target.chmod(0o600)
        os.replace(target, out)


if __name__ == "__main__":
    main()
