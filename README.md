# Figure Price Check

An agent skill for comparing collectible figures across stores and keeping a private, dated price history. Built for Codex and Claude Code. A single lookup runs locally with Python 3.9+ and its standard library. There is no hosted service, sign-in or scheduled crawler.

> Compare the Metal Build Hi-Nu Gundam, JAN 4573102629968. Separate new and used offers, verify the release and stock on the listing pages, and link every price. Tell me what remains uncertain.

The skill can work from a name, product page, barcode or MyFigureCollection export. A name starts agent research. A barcode enables the automated checks. Each store result carries its URL and original currency. Asking prices, completed sales, and estimated replacement costs stay separate.

## What runs where

| Task | Behavior |
| --- | --- |
| Automatic lookup | The Python helper looks up one public barcode at Solaris Japan, Ninoma and Kappa Hobby. It discards ambiguous search results and withholds unavailable prices. |
| Verification | The agent checks edition, release, condition and availability. A search result is provisional and may differ from the product page. |
| Add a figure | A local SQLite watchlist uses one entry per JAN. Separate releases can share an MFC ID. A shared barcode in an export requires review. |
| Add a shop | The agent stages a search URL, checks one real product and records the evidence. After review, the shop becomes a search link for future research. Automatic extraction from another store requires its own tested adapter. |
| Historical value | The agent can record a reviewed offer or completed sale. The database starts empty. It contains no legacy sales or price history. |

## Choose your output

> Compare this release in an interactive artifact. Include the original store links and separate new and used listings.

> Run my MFC export and give me Excel only. Keep the rows without a price and flag shared codes.

Quick questions get a chat answer. The default visual report is one self-contained HTML file with search, store and status filters, condition, price sorting and expandable evidence. Excel-only requests produce one .xlsx with filterable Entries and Evidence tables. Both outputs use the same input. HTML uses the Python standard library. The optional Excel renderer requires Node.js with the host-provided spreadsheet runtime or a native spreadsheet skill.

Try the viewer without network access from the repository root.

```sh
SKILL="$PWD/plugins/figure-price-check/skills/figure-price-check"
python3 "$SKILL/scripts/render.py" "$SKILL/assets/example.json" --output "$HOME/figure-demo.html"
```

Replace the sample with either a single search JSON file or a batch report. See [output instructions](plugins/figure-price-check/skills/figure-price-check/references/output.md) for Excel, artifacts and the evidence rules.

## Try the local helper

From a checkout of this repository, run the following commands in a POSIX shell. The first performs an online search. The remaining commands use a disposable local database, including a live refresh that stores provisional observations.

```sh
cd plugins/figure-price-check/skills/figure-price-check
python3 scripts/compare.py --jan 4573102629968 --expect "Metal Build"
DB="$(mktemp -d)/demo.sqlite3"
python3 scripts/catalog.py --db "$DB" add --jan 4573102629968 --title "Metal Build Hi-Nu Gundam"
python3 scripts/catalog.py --db "$DB" find "Gundam"
python3 scripts/catalog.py --db "$DB" refresh 4573102629968 --expect Gundam
python3 scripts/catalog.py --db "$DB" history 4573102629968
```

For a persistent watchlist, omit `--db`. The default location is `~/.local/share/figure-price-check/catalog.sqlite3`. See [catalogue commands and evidence checks](plugins/figure-price-check/skills/figure-price-check/references/catalog.md) and [the skill](plugins/figure-price-check/skills/figure-price-check/SKILL.md).

## Check a collection

From the skill directory, validate the export offline before requesting a live run. Store the report outside this checkout. Both commands accept the same flags.

```sh
python3 scripts/batch.py --csv /path/to/export.csv --out "$HOME/figure-report" --offline
python3 scripts/batch.py --csv /path/to/export.csv --out "$HOME/figure-report"
```

The default includes all statuses. Use `--status Owned` for owned items only. Repeat `--store solaris`, `--store ninoma` or `--store kappa` to narrow the search. The helper sends each unique valid barcode once per store, paces requests and stops that store on access challenges or rate limits. It also checks relevant product pages unless you pass `--cards-only`. Reuse the same output folder to resume. Individual results are cached for 24 hours by default. Use `--cache-hours 1` through `168` to adjust freshness. Keep each dated report in a separate folder to preserve history.

The private `report.json` separates export rows from store evidence by barcode. It retains titles, counts, status and IDs, omitting notes and personal price fields. It never writes to your watchlist or input CSV. [How to interpret the evidence](plugins/figure-price-check/skills/figure-price-check/references/batch.md)

## Plugin installation and updates

For the owner and authorized users, both marketplaces point at the same [plugin directory](plugins/figure-price-check). Use one installation method per host. Start a fresh session after installation or an update.

### Codex

```sh
codex plugin marketplace add LucianoAdonis/figure-price-check
codex plugin add figure-price-check@figure-tools
```

Ask Codex to use `$figure-price-check`. To refresh the marketplace, run `codex plugin marketplace upgrade figure-tools` and select the updated plugin in the plugin manager. [Codex plugin guide](https://developers.openai.com/plugins/build/plugins)

### Claude Code

```sh
claude plugin marketplace add LucianoAdonis/figure-price-check
claude plugin install figure-price-check@figure-tools
```

Invoke `/figure-price-check:figure-price-check` with the name or JAN. To update, run `claude plugin marketplace update figure-tools` followed by `claude plugin update figure-price-check@figure-tools`. [Claude Code plugin guide](https://code.claude.com/docs/en/plugins/install)

## Privacy and limits

The Python search sends a public barcode to the selected stores. It never uploads an export, sign-in details or local notes. The agent may use public titles and codes for web research. Local SQLite data is unencrypted. Keep it private and outside the checkout. The skill does not buy, sell, contact sellers or bypass access controls.

Availability, store currency and prices can vary by region or time. Treat a missing page, a blocked request, a sold-out product and a completed sale as distinct observations. Price estimates do not establish insurance coverage. A requested percentage allowance applies only to estimated costs, never to an actual sale.

## Checks

From the repository root, run the offline suite with `python3 -m unittest discover -s tests -v`. It uses synthetic shop markup and temporary databases. Live retailer availability is independent of those tests.

## Background and rights

Inspired by the comparison workflow of [Buyfinder](https://github.com/Alheak/buyfinder). This is an independent implementation with original code and no affiliation with the original service, the stores or MyFigureCollection. It contains no Buyfinder source code or database.

Copyright © 2026 LucianoAdonis. [All rights reserved](LICENSE).
