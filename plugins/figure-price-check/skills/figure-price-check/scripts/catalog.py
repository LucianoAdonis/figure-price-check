"""Private watchlist, quote history and user-reviewed store registry. Python 3.9+."""

import argparse
import csv
import datetime as dt
import json
import os
import re
import sqlite3
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import parse_qsl, quote_plus, urlsplit

from compare import STORES, Unclear, check_jan, lookup, normalize, search

DEFAULT = Path.home() / ".local" / "share" / "figure-price-check" / "catalog.sqlite3"
BUILTIN = {host for _, host in STORES.values()}


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def connect(file):
    file = Path(file).expanduser()
    file.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    db = sqlite3.connect(file, timeout=6)
    db.row_factory = sqlite3.Row
    db.executescript("""
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS items(jan TEXT PRIMARY KEY,title TEXT NOT NULL,mfc TEXT,added TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS sites(host TEXT PRIMARY KEY,template TEXT NOT NULL,
      checked TEXT,sample TEXT,url TEXT,method TEXT);
    CREATE TABLE IF NOT EXISTS observations(
      jan TEXT REFERENCES items(jan),url TEXT,condition TEXT,state TEXT,
      amount TEXT,currency TEXT,observed TEXT,source TEXT,label TEXT,
      PRIMARY KEY(jan,url,condition,state,observed));
    """)
    return db


def host_name(host):
    if not re.fullmatch(
        r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host
    ) or host.endswith((".local", ".internal", ".localhost", ".home", ".onion")):
        raise Unclear("Provide a public store hostname, without a scheme or path.")
    return host


def public_link(url, host=None):
    if len(url) > 1800 or any(c.isspace() or ord(c) < 32 or c in '\\<>"' for c in url):
        raise Unclear("Invalid public URL.")
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.netloc != parts.hostname
        or (host and parts.hostname != host)
        or parts.fragment
    ):
        raise Unclear(
            "Use the exact HTTPS shop host, with no credentials, port or fragment."
        )
    if any(
        key.lower()
        in {
            "token",
            "access_token",
            "password",
            "auth",
            "session",
            "secret",
            "api_key",
            "key",
        }
        for key, _ in parse_qsl(parts.query, keep_blank_values=True)
    ):
        raise Unclear("Remove private parameters from the URL.")
    return host_name(parts.hostname)


def clean_text(t):
    t = " ".join(t.split())
    if not 1 <= len(t) <= 380:
        raise Unclear("Use a short non-empty product title.")
    return t


def add_item(db, jan, title, mfc=None):
    check_jan(jan)
    title = clean_text(title)
    if mfc and not re.fullmatch(r"[0-9]{1,15}", mfc):
        raise Unclear("Use the numeric MFC id.")
    old = db.execute("SELECT * FROM items WHERE jan=?", (jan,)).fetchone()
    if old and (old["title"] != title or (mfc and old["mfc"] and mfc != old["mfc"])):
        raise Unclear(
            "This code has a different title or MFC ID. Review variants before merging."
        )
    db.execute("INSERT OR IGNORE INTO items VALUES(?,?,?,?)", (jan, title, mfc, now()))
    if old and not old["mfc"] and mfc:
        db.execute("UPDATE items SET mfc=? WHERE jan=?", (mfc, jan))
    return {"jan": jan, "title": title, "added": not bool(old)}


def require_item(db, jan):
    r = db.execute("SELECT * FROM items WHERE jan=?", (check_jan(jan),)).fetchone()
    if not r:
        raise Unclear("Add this item to the local watchlist first.")
    return dict(r)


def register(db, host, template):
    host = host_name(host)
    if host in BUILTIN:
        raise Unclear("Already supported by the included search helper.")
    if template.count("{query}") != 1 or re.search(
        r"[{}]", template.replace("{query}", "")
    ):
        raise Unclear("Include exactly one {query} placeholder.")
    public_link(template.replace("{query}", "test"), host)
    if "{query}" in urlsplit(template).netloc:
        raise Unclear("Keep the hostname fixed.")
    db.execute(
        "INSERT OR IGNORE INTO sites(host,template) VALUES(?,?)", (host, template)
    )
    row = dict(db.execute("SELECT * FROM sites WHERE host=?", (host,)).fetchone())
    if row["template"] != template:
        raise Unclear("A different template is already registered for this host.")
    return row


def evidence(path, code):
    # Inspect local, public product markup only. Do not load scripts, linked data or remote contexts.
    if Path(path).stat().st_size > 5000000:
        raise Unclear("Use a product JSON-LD snippet or a smaller page.")
    raw = Path(path).read_text(encoding="utf-8-sig")
    parts = re.findall(
        r"""<script\b[^>]*type\s*=\s*["']application/ld\+json["'][^>]*>(.*?)</script>""",
        raw,
        flags=re.IGNORECASE | re.DOTALL,
    )
    for text in parts or [raw]:
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            continue
        stack = [data]
        while stack:
            obj = stack.pop()
            if isinstance(obj, list):
                stack.extend(obj)
                continue
            if not isinstance(obj, dict):
                continue
            types = obj.get("@type", [])
            if isinstance(types, str):
                types = [types]
            kinds = (
                "Product",
                "https://schema.org/Product",
                "http://schema.org/Product",
            )
            is_product = isinstance(types, list) and any(t in kinds for t in types)
            if is_product and any(
                str(obj.get(k, "")) == code
                for k in ("gtin", "gtin13", "gtin12", "gtin14", "gtin8")
            ):
                return clean_text(str(obj.get("name", "")))
            for prop in ["@graph", "mainEntity", "hasVariant"]:
                if prop in obj:
                    stack.append(obj[prop])
    raise Unclear("No matching Product GTIN in the supplied public markup.")


def verify_site(db, url, jan, sample=None, observed=None, listing=None):
    host = public_link(url)
    if not db.execute("SELECT 1 FROM sites WHERE host=?", (host,)).fetchone():
        raise Unclear("Register the store before checking it.")
    code = check_jan(jan)
    if sample:
        title = evidence(sample, code)
        method = "provided_product_gtin"
    else:
        if not listing or not observed or check_jan(observed) != code:
            raise Unclear(
                "Supply a product page with matching GTIN, or a reviewed title and observed barcode."
            )
        title = clean_text(listing)
        method = "manual_page_review"
    db.execute(
        "UPDATE sites SET checked=?,sample=?,url=?,method=? WHERE host=?",
        (now(), code, url, method, host),
    )
    return {
        "verified_sample": title,
        "host": host,
        "jan": code,
        "url": url,
        "evidence": method,
        "mode": "agent_review",
    }


def links(db, query):
    q = quote_plus(query)
    result = [
        {
            "host": host,
            "mode": "included",
            "url": "https://" + host + "/search?q=" + q + "&type=product",
        }
        for _, host in STORES.values()
    ]
    for r in db.execute("SELECT * FROM sites WHERE checked IS NOT NULL ORDER BY host"):
        result.append(
            {
                "host": r["host"],
                "mode": "agent_review",
                "url": r["template"].replace("{query}", q),
            }
        )
    return result


def record(
    db,
    jan,
    url,
    state,
    condition,
    amount,
    currency,
    source="reviewed",
    label="",
    asof=None,
):
    require_item(db, jan)
    host = public_link(url)
    if (
        host not in BUILTIN
        and not db.execute(
            "SELECT 1 FROM sites WHERE host=? AND checked IS NOT NULL", (host,)
        ).fetchone()
    ):
        raise Unclear("Verify this store first.")
    if state not in (
        "offer",
        "sold",
        "sold_out",
        "preorder",
        "review",
    ) or condition not in ("new", "preowned", "unspecified", "incomplete"):
        raise Unclear("Unsupported stock or condition.")
    if state in ("sold_out", "review"):
        amount = currency = None
    else:
        try:
            val = Decimal(str(amount))
        except InvalidOperation:
            raise Unclear("Expected a positive price.")
        if (
            not val.is_finite()
            or not 0 < val < Decimal("1e13")
            or val.as_tuple().exponent < -4
        ):
            raise Unclear("Price outside supported range.")
        if (
            not currency
            or not re.fullmatch("[A-Z]{3}", currency)
            or (currency in ["CLP", "JPY"] and val != int(val))
        ):
            raise Unclear("Check currency code and decimal places.")
        amount = format(val.normalize(), "f")
    day = dt.date.fromisoformat(asof) if asof else dt.date.today()
    if day > dt.date.today():
        raise Unclear("Observation date is in the future.")
    row = (jan, url, condition, state, amount, currency, day.isoformat(), source, label)
    where = "jan=? AND url=? AND condition=? AND state=? AND observed=?"
    key = (jan, url, condition, state, day.isoformat())
    old = db.execute(
        "SELECT amount,currency,source FROM observations WHERE " + where, key
    ).fetchone()
    promoted = False
    if old:
        same = old["amount"] == amount or (
            old["amount"] is not None
            and amount is not None
            and Decimal(old["amount"]) == Decimal(amount)
        )
        if not same or old["currency"] != currency:
            raise Unclear(
                "Conflicting price for this listing and date. Keep the original and flag the change."
            )
        if old["source"] == "search_candidate" and source == "reviewed":
            db.execute(
                "UPDATE observations SET source=?,label=? WHERE " + where,
                (source, label) + key,
            )
            promoted = True
        else:
            source = old["source"]
    else:
        db.execute("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?)", row)
    return {
        "recorded": not bool(old),
        "promoted": promoted,
        "state": state,
        "source": source,
        "observed": day.isoformat(),
    }


def run(db, a):
    action = a.action
    if action == "add":
        if a.csv:
            if not a.mfc or a.jan or a.title:
                raise Unclear("For import use --csv and --mfc only.")
            code, meta = lookup(a.csv, a.mfc)
            return add_item(db, code, meta["title"], meta["id"])
        if not a.title or not a.jan:
            raise Unclear("Provide --jan and --title, or --csv and --mfc.")
        return add_item(db, a.jan, a.title, a.mfc)
    if action == "find":
        q = clean_text(a.query)
        hits = [
            dict(r)
            for r in db.execute("SELECT * FROM items ORDER BY title")
            if normalize(q) in normalize(r["title"]) or q in [r["jan"], r["mfc"]]
        ]
        return {"items": hits, "search_links": links(db, q)}
    if action == "list":
        return [dict(r) for r in db.execute("SELECT * FROM items ORDER BY title")]
    if action == "site-add":
        return register(db, a.host, a.search)
    if action == "site-check":
        return verify_site(db, a.url, a.jan, a.file, a.observed_jan, a.listing_title)
    if action == "sites":
        return {
            "built_in": sorted(BUILTIN),
            "additional": [
                dict(r) for r in db.execute("SELECT * FROM sites ORDER BY host")
            ],
        }
    if action == "quote":
        return record(
            db,
            a.jan,
            a.url,
            a.state,
            a.condition,
            a.price,
            a.currency,
            label=clean_text(a.listing_title),
            asof=a.date,
        )
    if action == "history":
        return {
            "item": require_item(db, a.jan),
            "history": [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM observations WHERE jan=? ORDER BY observed DESC,rowid DESC",
                    (a.jan,),
                )
            ],
        }
    if action == "refresh":
        item = require_item(db, a.jan)
        result = []
        for store in dict.fromkeys(a.store or STORES):
            r = search(store, a.jan, a.expect)
            for offer in r["offers"]:
                state = {"in_stock": "offer", "sold_out": "sold_out"}.get(
                    offer["stock"], "review"
                )
                try:
                    offer["saved"] = record(
                        db,
                        a.jan,
                        r["url"],
                        state,
                        offer["condition"],
                        offer["price"],
                        offer["currency"],
                        source="search_candidate",
                        label=r["title"],
                    )["recorded"]
                except Unclear as exc:
                    offer["warning"] = str(exc)
            result.append(r)
        return {
            "item": item,
            "results": result,
            "manual_searches": [
                v for v in links(db, a.jan) if v["mode"] == "agent_review"
            ],
        }
    raise Unclear("No action")


def main():
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=DEFAULT)
    cmds = ap.add_subparsers(dest="action", required=True)
    p = cmds.add_parser("add")
    for k in ["jan", "title", "mfc", "csv"]:
        p.add_argument("--" + k)
    cmds.add_parser("list")
    cmds.add_parser("find").add_argument("query")
    p = cmds.add_parser("site-add")
    p.add_argument("--host", required=True)
    p.add_argument("--search", required=True)
    p = cmds.add_parser("site-check")
    p.add_argument("--jan", required=True)
    p.add_argument("--url", required=True)
    x = p.add_mutually_exclusive_group(required=True)
    x.add_argument("--file")
    x.add_argument("--observed-jan")
    p.add_argument("--listing-title")
    cmds.add_parser("sites")
    p = cmds.add_parser("quote")
    for k in ["jan", "url", "condition", "state", "listing-title"]:
        p.add_argument("--" + k, required=True)
    for k in ["price", "currency", "date"]:
        p.add_argument("--" + k)
    cmds.add_parser("history").add_argument("jan")
    p = cmds.add_parser("refresh")
    p.add_argument("jan")
    p.add_argument("--store", choices=list(STORES), action="append")
    p.add_argument(
        "--expect",
        action="append",
        required=True,
        help="Title phrase, e.g. Gundam or Figma",
    )
    args = ap.parse_args()
    try:
        db = connect(args.db)
        with db:
            result = run(db, args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (sqlite3.Error, ValueError, OSError, csv.Error) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    main()
