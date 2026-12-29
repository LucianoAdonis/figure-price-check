"""Resolve public product identifiers. No checkout, account data or persistent writes."""

import csv
import json
import re
import sqlite3
import time
import unicodedata
from collections import defaultdict
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from urllib import error, parse

from batch import edition_flags, gtins, products, stamp
from compare import (
    STORES,
    Unclear,
    check_jan,
    get_page,
    mfc_id,
    normalize,
    plain,
    product_url,
)

MFC = "https://myfigurecollection.net/item/"
SHOPS = {host: r"/products/[a-zA-Z0-9_%.-]+" for _, host in STORES.values()}
SHOPS.update(
    {
        "www.goodsmile.com": r"/(?:en|ja)/product/[0-9]+(?:/[a-zA-Z0-9_%+.-]+)?",
        "www.1999.co.jp": r"/(?:eng/)?[0-9]+",
        "www.hlj.com": r"/[a-zA-Z0-9_%.-]+",
    }
)
LABEL = re.compile(
    r"(?<![\w-])(?:JAN(?:\s*(?:code|コード))?|EAN(?:-?13)?|UPC(?:-?A)?|GTIN(?:-?(?:8|12|13|14))?|bar\s*code|バーコード)\s*[:：#]?\s*([0-9]{12,14}|[0-9]{8})(?![\w-])",
    re.IGNORECASE,
)


def canonical(url):
    u = parse.urlsplit(url)
    if u.hostname == "amazon.co.jp" or (u.hostname or "").endswith(".amazon.co.jp"):
        raise Unclear(
            "Amazon Japan is manual-only. Supply the package barcode or a permitted source."
        )
    pattern = SHOPS.get(u.hostname)
    if any(
        key.lower() in ("variant", "sku", "edition")
        for key, _ in parse.parse_qsl(u.query)
    ):
        raise Unclear(
            "Verify the selected variant using its barcode or a saved product page."
        )
    if (
        len(url) > 1800
        or not pattern
        or u.scheme != "https"
        or u.netloc != u.hostname
        or not re.fullmatch(pattern, u.path.rstrip("/"))
        or ".." in u.path
        or re.search(r"%2[fFeE]|%5[cC]", u.path)
    ):
        raise Unclear(
            "Use a supported public HTTPS product link or a saved product page."
        )
    return "https://" + u.hostname + u.path.rstrip("/")


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ignore = 0
        self.parts = []
        self.fields = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "template"):
            self.ignore += 1
        attr = dict(attrs)
        if (
            not self.ignore
            and re.fullmatch(
                r"gtin(?:8|12|13|14)?", attr.get("itemprop") or "", re.IGNORECASE
            )
            and attr.get("content")
        ):
            self.fields.append(attr["content"])

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "template") and self.ignore:
            self.ignore -= 1

    def handle_data(self, data):
        if not self.ignore:
            self.parts.append(data)


def extract(body):
    """Return independent signals without turning store SKUs into barcodes."""
    if body.lstrip().startswith(("{", "[")):
        body = '<script type="application/ld+json">' + body + "</script>"
    parser = Text()
    parser.feed(body)
    visible = unicodedata.normalize("NFKC", " ".join(" ".join(parser.parts).split()))
    found = list(products(body))
    title = next((plain(str(obj["name"])) for obj in found if obj.get("name")), "")
    if not title:
        for tag in ("h1", "title"):
            m = re.search(
                r"<" + tag + r"\b[^>]*>(.*?)</" + tag + ">",
                body,
                re.IGNORECASE | re.DOTALL,
            )
            if m:
                title = plain(m[1])
                if title:
                    break
    raw = {field.strip() for field in parser.fields} | set(LABEL.findall(visible))
    for obj in found:
        raw.update(gtins(obj))
        offers = obj.get("offers", [])
        for offer in offers if isinstance(offers, list) else [offers]:
            if isinstance(offer, dict):
                raw.update(gtins(offer))
    valid = set()
    for code in sorted(raw):
        try:
            valid.add(check_jan(code))
        except Unclear:
            continue
    return title[:380], sorted(valid), len(found) > 1 or len(raw) > 1


def tokens(title):
    return set(re.sub(r"\bhi (?:nu|v)\b", "hi v", normalize(title)).split())


def compatible(title, listing):
    if not listing or not title:
        return False
    want, have = tokens(title), tokens(listing)
    if len(want) < 2 or not want <= have or edition_flags(title, listing):
        return False
    # Avoid substituting a kit, pack or variant for an unqualified release.
    return not (
        (have - want)
        & {
            "deluxe",
            "special",
            "bonus",
            "limited",
            "exclusive",
            "set",
            "bundle",
            "option",
            "accessories",
            "parts",
            "reissue",
            "rerelease",
            "revival",
            "clear",
            "coating",
            "repaint",
            "package",
            "bareleg",
        }
    )


def title_cards(store, body, title):
    patterns = {
        "solaris": r'(<a\b[^>]*class="product-link"[^>]*>.*?<h3 class="title">(.*?)</h3>)',
        "ninoma": r'(<h2 class="productitem--title">\s*<a\b[^>]*>(.*?)</a>)',
        "kappa": r'(<a class="product-title[^"]*"[^>]*>(.*?)</a>)',
    }
    matches = {}
    for block, label in re.findall(patterns[store], body, re.DOTALL):
        name = plain(label)
        if compatible(title, name):
            try:
                matches[canonical(product_url(block, store))] = name
            except Unclear:
                continue
    return matches


def from_export(path):
    if Path(path).suffix.lower() in (".db", ".sqlite", ".sqlite3"):
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        try:
            with closing(sqlite3.connect(uri, uri=True)) as db:
                rows = db.execute(
                    "SELECT mfc,title,jan,NULL FROM items WHERE mfc IS NOT NULL"
                ).fetchall()
        except sqlite3.Error as exc:
            raise Unclear("Expected an existing Figure Price Check catalogue.") from exc
        return rows
    if Path(path).suffix.lower() == ".json":
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
            raise Unclear("Expected a batch report with rows.")
        rows = []
        for r in data["rows"]:
            if (
                not isinstance(r, dict)
                or not str(r.get("id", "")).isdigit()
                or not isinstance(r.get("title", ""), str)
                or not isinstance(r.get("jan") or "", str)
            ):
                raise Unclear("Invalid report row. Retain barcodes as text.")
            rows.append(
                (
                    str(r["id"]),
                    r.get("title", ""),
                    (r.get("jan") or "").strip(),
                    r.get("route"),
                )
            )
        return rows
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not {"ID", "Title", "Barcode"}.issubset(reader.fieldnames or []):
            raise Unclear("Expected MFC columns ID, Title and Barcode.")
        return [
            (
                (r.get("ID") or "").strip(),
                r.get("Title") or "",
                (r.get("Barcode") or "").strip(),
                None,
            )
            for r in reader
        ]


def resolve(
    *,
    item=None,
    local=None,
    urls=(),
    page=None,
    title=None,
    stores=None,
    fetch=get_page,
    delay=1.5,
):
    """Consult local records first. Only explicitly supplied titles may leave the machine."""
    meta = None
    notes = []
    signals = []
    conflict = False
    blocked = set()
    previous = {}
    if title is not None and (
        len(tokens(title)) < 2 or len(title) > 240 or "://" in title
    ):
        raise Unclear("Supply a specific public title and model or series.")
    if item:
        ident = mfc_id(item)
        meta = {"id": ident, "url": MFC + ident, "title": ""}
    if local:
        if not meta:
            raise Unclear("Use a local export or report with --mfc.")
        rows = from_export(local)
        candidates = [r for r in rows if r[0] == ident]
        if len(candidates) > 1:
            raise Unclear("Multiple entries share this MFC ID. Check the reissue.")
        if candidates:
            _, meta["title"], code, route = candidates[0]
            if title and meta["title"] and not compatible(title, meta["title"]):
                notes.append("Title differs from the local release.")
                conflict = True
            if route in ("shared", "repeated_id") or (
                code and sum(r[2] == code for r in rows) > 1
            ):
                raise Unclear(
                    "Shared barcode or ambiguous release. Verify the box before comparing."
                )
            try:
                check_jan(code)
            except Unclear:
                notes.append("Local record has no valid barcode.")
            else:
                signals.append(
                    {"source": "local", "title": meta["title"], "codes": [code]}
                )
        else:
            notes.append("MFC ID absent from the local file.")

    def read(url):
        host = parse.urlsplit(url).hostname
        if host in blocked:
            return ""
        if host in previous:
            time.sleep(max(0, delay - time.monotonic() + previous[host]))
        previous[host] = time.monotonic()
        try:
            raw = fetch(url)
            if re.search(
                r"<title[^>]*>[^<]*(just a moment|captcha|attention required|access denied|security check|are you human)",
                raw,
                re.IGNORECASE,
            ):
                blocked.add(host)
                notes.append(host + " access challenge")
                return ""
            return raw
        except error.HTTPError as exc:
            if exc.code in (401, 403, 429):
                blocked.add(host)
            notes.append(f"{host} HTTP {exc.code}")
        except (OSError, ValueError):
            notes.append(host + " unavailable")
        return ""

    def observe(source, body, query=None):
        nonlocal conflict
        if not body:
            return
        name, codes, ambiguous = extract(body)
        if not name:
            notes.append("Listing title missing.")
            if codes:
                conflict = True
            return
        if query and not compatible(query, name):
            notes.append("Listing title differs from request.")
            conflict = True
        if (
            meta
            and meta["title"]
            and not (
                compatible(meta["title"], name)
                or compatible(name, meta["title"])
                or (
                    query
                    and compatible(query, name)
                    and compatible(query, meta["title"])
                )
            )
        ):
            notes.append("Check edition against local title.")
            conflict = True
        if source.startswith(MFC) and meta and not meta["title"]:
            meta["title"] = name
        if any(
            edition_flags(s["title"], name)
            or edition_flags(name, s["title"])
            or (
                not query
                and not (
                    compatible(s["title"], name)
                    or compatible(name, s["title"])
                    or normalize(name) == normalize(s["title"])
                )
            )
            for s in signals
            if s["title"] and s["codes"] and codes
        ):
            notes.append("Conflicting editions across sources.")
            conflict = True
        if ambiguous:
            notes.append("Multiple products or barcode fields disagree.")
            conflict = True
        signals.append({"source": source, "title": name, "codes": codes})

    links = list(dict.fromkeys(canonical(u) for u in urls))
    if page:
        if Path(page).stat().st_size > 3_000_000:
            raise Unclear("Saved page exceeds 3 MB.")
        observe("saved page", Path(page).read_text(encoding="utf-8-sig"), title)
    if meta and not local and not signals and not links:
        observe(meta["url"], read(meta["url"]), title)
    for link in links:
        body = read(link)
        observe(link, body, title)

    def code_sources():
        result = defaultdict(set)
        for sig in signals:
            for v in sig["codes"]:
                result[v].add(parse.urlsplit(sig["source"]).hostname or sig["source"])
        return result

    discovered = False
    if title and not code_sources() and not conflict:
        discovered = True
        for store in dict.fromkeys(stores or STORES):
            host = STORES[store][1]
            query = (
                "https://"
                + host
                + "/search?"
                + parse.urlencode({"q": title, "type": "product"})
            )
            cards = title_cards(store, read(query), title)
            if len(cards) > 1:
                notes.append(host + " has multiple title matches.")
                conflict = True
                continue
            for link in cards:
                observe(link, read(link), title)
    if meta and not meta["title"]:
        notes.append("MFC association unverified. Check the release before saving.")
    found = code_sources()
    state = "unresolved"
    code = None
    if len(found) > 1:
        notes.append("Sources report different barcodes.")
    if conflict or len(found) > 1:
        state = "ambiguous"
    elif found:
        only = next(iter(found))
        if discovered and len(found[only]) < 2:
            state = "candidate"
        else:
            state = "resolved"
            code = only
    result = {
        "state": state,
        "jan": code,
        "mfc": meta,
        "evidence": signals,
        "notes": notes,
        "checked_at": stamp(),
        "blocked": sorted(blocked),
    }
    if not code:
        result["research"] = (
            title
            or (meta and (meta["title"] or meta["url"]))
            or next((s["title"] for s in signals), "")
        )
        result["next"] = (
            "Verify the exact release using a product link, local export or package barcode."
        )
    return result
