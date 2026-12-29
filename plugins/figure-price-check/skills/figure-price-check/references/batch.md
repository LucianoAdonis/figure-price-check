# Full-export review

Run from the skill folder. Set OUT to a private folder outside the plugin and any public repository. Use a separate folder for each dated snapshot.

```sh
python3 scripts/batch.py --csv "$CSV" --out "$OUT" --offline
python3 scripts/batch.py --csv "$CSV" --out "$OUT"
```

The offline command only counts and validates. Live mode keeps a per-store cache, so rerunning with the same folder resumes within the freshness window. Respect retry instructions and store blocks. An interrupted report is incomplete until the final JSON has been written. See `--help` for store, status, detail and cache controls.

## Interpret report.json

- Count `rows` by `status`. Sum `count` only within one status. Preserve ambiguous rows, wishes and orders outside owned subtotals. Missing, invalid, shared codes and repeated IDs require manual review. Do not repair a check digit by guessing.
- Look up each valid JAN under `stores[store][jan]`. Follow `search` or the canonical `url`. A candidate means a single search hit. Unavailable prices are suppressed. A store may give no result, a rate limit, an ambiguous hit or a layout error. A skipped search is not a negative result.
- Compare the card's `offers` with `page.offers`. A page with `basis=gtin` matched the product identifier. A Ninoma `sku` match is weaker. No page, conflicting stock, changed price, ambiguous conditions or a mismatch in `rows[].flags` needs review. The script checks some line, edition, bundle and number conflicts. It cannot check the owner's box. Treat consistent pages as retail references pending physical identification.
- Never sum a bundle per character, include a preorder in available stock, mix different conditions, or assign a price to a different edition. Compare titles manually and check other shops for coverage gaps. Search missing codes using public titles, line numbers or set numbers. Keep unverifiable results separate. Report observations with links, dates, original currencies and separate subtotals. A partial subtotal is not the value of the entire collection.

## Research gaps

For a missing or invalid code, follow [barcode discovery](identity.md) using the saved report as the index. Use only a public product title or a specific listing for further research. Keep the original export unchanged. Never send the full list of titles to a search engine or retry a blocked host.
