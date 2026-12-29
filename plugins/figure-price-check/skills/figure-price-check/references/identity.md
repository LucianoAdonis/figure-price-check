# Find the correct barcode

A JAN is a trade item number printed on the package. A shop SKU and an MFC ID identify records in other systems. Preserve leading zeroes. A correct check digit alone cannot establish a release.

Run these examples in the skill folder. Use `--identify-only` to stop before price lookup. This flag can still make network requests when a URL, a public MFC ID or a title needs research.

## Use local evidence first

When the user supplies an MFC export, a batch report or a watchlist, choose the matching command. Set CSV, REPORT or DB to its private file path. These three examples perform no network requests.

```sh
python3 scripts/compare.py --mfc 1074898 --csv "$CSV" --identify-only
python3 scripts/compare.py --mfc 1074898 --index "$REPORT" --identify-only
python3 scripts/compare.py --mfc 1074898 --index "$DB" --identify-only
```

The index accepts a batch `report.json` or a Figure Price Check catalogue with a `.sqlite3`, `.sqlite` or `.db` extension. A missing record stays local unless you supply another public source. A repeated MFC ID or a barcode shared within the file requires manual identification. Check the box, release date, scale and included accessories.

To remember a verified pairing when the user requests it, use [catalog.py add](catalog.md#add-and-search) with the JAN, title and numeric MFC ID. Future lookups can use that catalogue as the index. Never write a guessed association.

## Use public evidence

```sh
python3 scripts/compare.py --mfc https://myfigurecollection.net/item/1074898 --identify-only
python3 scripts/compare.py --url https://www.kappahobby.com/products/metal-build-hi-v-gundam --identify-only
python3 scripts/compare.py --title "Metal Build Hi-Nu Gundam" --identify-only
```

- **MFC** accepts a number or an item link under `--mfc` or `--url`. The helper strips tracking, fragments and locale prefixes. With no local file or alternative listing, it requests the canonical item page. Add an explicit `--title` to allow store discovery if the item page is inaccessible or lacks a code.
- **Direct links** can be repeated to compare sources. Use HTTPS product pages from Solaris Japan, Ninoma or Kappa Hobby (`/products/…`), Good Smile (`www.goodsmile.com/en/product/…` or `/ja/product/…`), Hobby Search (`www.1999.co.jp/eng/…` or a numeric path) or HobbyLink Japan (`www.hlj.com/product-slug`). A link with an explicit variant selector requires separate review. A supported path does not guarantee readable product data.
- **Other sites** that allow this use can be checked by the agent using a public catalogue or manufacturer page. Run `python3 scripts/compare.py --page "$PAGE" --identify-only` on saved UTF-8 HTML or Product JSON-LD up to 3 MB. Retain the original link separately. Files alone cannot prove origin.
- **Title discovery** sends only the explicit public title to the selected built-in stores. Include the figure line, model or character, and variant. Avoid personal notes. Each store must yield a single compatible listing to contribute evidence. The helper checks labelled JAN, UPC, EAN, GTIN or barcode text, GTIN metadata and structured product fields. It ignores unlabeled numbers and SKUs. Two distinct stores must agree on the code. One direct product page with a unique valid code can suffice when the user specifies it.

## Decide whether to proceed

| Result | Agent action |
| --- | --- |
| `supplied` or `resolved` | Review the supporting title and edition. For prices omit `--identify-only` or use the verified `--jan`. |
| `candidate` | Only one store supports a title search. Check another independent catalogue or the package. |
| `ambiguous` | Show the conflicting releases or codes separately. Do not choose the cheapest one. |
| `unresolved` | Check `research`, `notes` and `blocked`. Search for the exact public MFC URL, manufacturer and model, or request a box photo if other evidence fails. |

An unresolved, candidate or ambiguous result returns JSON and exit status 2 before any price search. Invalid inputs, shared codes and repeated IDs also exit 2 with a diagnostic on stderr. Price comparisons include the lookup under `identity`. Only completed price searches or batch reports are inputs for [the renderer](output.md).

Stop on access challenges and rate limits. Avoid automated checks of Amazon.co.jp, including through a personal browser. When price discovery succeeds independently of a blocked MFC page, report the MFC association as unverified. Do not infer a JAN from the digits of an MFC link. Reissues, bonus packs and DX releases can require different codes.
