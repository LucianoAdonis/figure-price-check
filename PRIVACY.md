# Privacy and storage

Figure Price Check runs on demand. The plugin has no hosted collection service or scheduled crawler. Your agent host and the sites you visit have their own privacy policies.

## What leaves the device

| Action | Network request |
| --- | --- |
| Render an offline report or validate a batch with `--offline` | None from the helper. Opening a store link visits that site. |
| Identify an item with a CSV, local index or saved page alone | None when using `--identify-only`. |
| Open a public item or product URL | A request to the selected host. The helper rebuilds the MFC item URL and removes tracking parameters from product links. |
| Discover a barcode by title | Selected shops receive the explicit `--title` and requests for matching public product pages. |
| Check prices or refresh an item | Shops receive the public barcode. Live batch checks may also request a product page. |

The Python helper does not control Chrome or use its login sessions. Browser tools offered by an agent host may have their own account access. The Playwright capture script in this repository opens only the local fictional example. See [known limitations](README.md#known-limitations) for site restrictions.

An agent may use public catalogue names or codes in web research. The helper never submits a CSV, personal purchase notes, local file paths or account credentials. Like other web requests, sites can observe connection information. Searches for a collection can reveal interests even when only barcodes are sent.

## What stays on the device

The optional SQLite watchlist defaults to `~/.local/share/figure-price-check/catalog.sqlite3`. Batch reports and caches live in the selected output directory and can include IDs, titles, counts and ownership status. The agent's terminal output and generated files can include the same details.

These files are unencrypted. Keep them outside public repositories and shared folders. Delete saved reports, caches and catalogue files directly when they are no longer needed. Updating the plugin leaves those files in place.
