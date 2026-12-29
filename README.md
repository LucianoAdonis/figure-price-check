<h1 align="center">Figure Price Check</h1>
<p align="center">Compare collectible figure prices by edition in Codex and Claude Code.</p>

<p align="center">
  <a href="https://github.com/LucianoAdonis/figure-price-check/archive/refs/heads/main.zip"><b>Download ZIP</b></a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#install">Install</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="https://github.com/LucianoAdonis/figure-price-check/issues">Support</a>
</p>

<picture>![The original Buyfinder dashboard grouped recent searches, popular figures and watchlists with price ranges.](.github/assets/buyfinder.png)</picture>

<p align="center">
  <em>The original <a href="https://github.com/Alheak/buyfinder">Buyfinder by Alheak</a> inspired this project.</em>
</p>

A figure and its reissue can look alike and sell for different prices. Give your agent a MyFigureCollection (MFC) link, a product page, a barcode or a name. It checks the release, compares new and pre-owned offers and keeps the store links so you can verify each price.

> [!NOTE]
> This independent plugin is in preview. The banner shows the original Buyfinder site. The reports below come from Figure Price Check, which uses its own code and has no access to Buyfinder's database or price history.

## Quick start

Try the viewer offline with Python 3.9+ and a POSIX shell. From the root of the unzipped repository, run the following commands.

```sh
SKILL="$PWD/plugins/figure-price-check/skills/figure-price-check"
python3 "$SKILL/scripts/render.py" "$SKILL/assets/example.json" --output "$HOME/figure-demo.html"
```

Open `figure-demo.html` in your home folder. Expand **Survey Mech 01** to see the fictional USD 129.95 new offer, the USD 86 pre-owned offer and a sold-out listing.

## Features

### Check the edition behind a price

![An expanded release shows dated store links, matched new and pre-owned offers, and a sold-out listing with no price.](.github/assets/feature-offers.png)

Solaris Japan, Ninoma and Kappa Hobby support automated searches. Each search result stays provisional until the release, stock and condition agree with the product page. Sold-out prices, asking prices and completed sales stay separate.

### Review a collection without losing the gaps

![The offline report separates a barcode match, a title-only price and an unpriced entry with filters for condition, source and status.](.github/assets/feature-report.png)

- **Filter the report** by figure, MFC ID, store or condition. Compare prices in their original currency.
- **Choose the output** with a short chat answer, an interactive HTML artifact or [Excel only](plugins/figure-price-check/skills/figure-price-check/references/output.md). Excel needs a compatible spreadsheet runtime.
- **Check an [MFC export](plugins/figure-price-check/skills/figure-price-check/references/batch.md)** offline first. Live runs reuse recent results and pause a store on access limits.
- **Keep a [local watchlist](plugins/figure-price-check/skills/figure-price-check/references/catalog.md)** with reviewed prices and sales. Add a store as a search link after checking a sample listing.

## Find a missing barcode

Try a public title with the same `SKILL` variable as above. This step contacts stores.

```sh
python3 "$SKILL/scripts/compare.py" --title "Metal Build Hi-Nu Gundam" --identify-only
```

Look for `state`, `jan` and the source links in `evidence`. Title discovery requires two different stores to report the same valid barcode for a matching release. Omit `--identify-only` to continue to price searches when the code resolves.

| What you have | What to give the helper |
| --- | --- |
| Barcode on the box | `--jan 4573102629968` |
| MFC item link | `--mfc https://myfigurecollection.net/item/1074898` |
| A local export or previous report | Pair `--mfc 1074898` with `--csv` or `--index` and the file path |
| A manufacturer or retailer listing | `--url` with a supported product link, or `--page` with saved HTML or Product JSON-LD |
| MFC is unavailable | Add an explicit `--title` with the line and model, or use the product link directly |

An MFC number alone cannot reveal the barcode when the page is blocked and no local record exists. Conflicting releases stay open for review. See [barcode sources, fallback rules and examples](plugins/figure-price-check/skills/figure-price-check/references/identity.md).

## Install

For authorized use, install through your agent's marketplace. Choose one method per host and start a new session after installation or updates.

<details>
<summary><strong>Codex</strong></summary>

```sh
codex plugin marketplace add LucianoAdonis/figure-price-check
codex plugin add figure-price-check@figure-tools
```

Invoke `$figure-price-check`. To update, run `codex plugin marketplace upgrade figure-tools` and select the updated plugin in the plugin manager. [Codex plugin guide](https://developers.openai.com/plugins/build/plugins)

</details>

<details>
<summary><strong>Claude Code</strong></summary>

```sh
claude plugin marketplace add LucianoAdonis/figure-price-check
claude plugin install figure-price-check@figure-tools
```

Invoke `/figure-price-check:figure-price-check`. To update, run `claude plugin marketplace update figure-tools` followed by `claude plugin update figure-price-check@figure-tools`. [Claude Code plugin guide](https://code.claude.com/docs/en/plugins/install)

</details>

Try this prompt after installation.

> Find the Metal Build Hi-Nu Gundam from its name. Show the barcode sources, check the edition and stock, and give me an HTML comparison with new and used offers. Flag anything uncertain.

## Known limitations

- **Browser access** depends on the host. The Python helper sends direct HTTPS requests, without reading browser cookies or driving your signed-in session. An agent with browser tools can visit permitted sources separately. A page that opens in your browser can still block automated requests.
- **Amazon Japan** has no automated adapter. [Amazon.co.jp's Conditions of Use](https://digprjsurvey.amazon.co.jp/csad/help/node/GLSBYFE9MGKKQXXM) exclude collection of listings and prices and automated extraction from the ordinary license. They also set agent identification and access requirements. Signing in does not grant permission. Use a price you observed manually or your own order export for purchase history.
- **Access limits** can leave gaps. Stop on login walls, CAPTCHAs, HTTP 403 or 429. Keep blocked checks distinct from no match and sold out. A different browser session is not a fallback for a blocked request.
- **Prices change** by region, shipping destination, condition and date. Estimates are separate from completed sales and do not establish insurance coverage.

## Privacy

The helper keeps exports and the watchlist local. Online checks send public codes, item requests or explicitly supplied search titles. [Privacy and storage](PRIVACY.md) explains what leaves your device.

## Contributing

See [Contributing](CONTRIBUTING.md) for tests and [AGENTS.md](AGENTS.md) for the repository layout. The [skill instructions](plugins/figure-price-check/skills/figure-price-check/SKILL.md) describe the research workflow.

## Security

Use the [private reporting instructions](SECURITY.md) for suspected vulnerabilities.

## License

[All rights reserved](LICENSE) © 2026 LucianoAdonis. The Buyfinder banner and third-party artwork belong to their respective owners.
