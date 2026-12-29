# Figure Price Check

Ask an agent to look up a collectible by title, JAN or MyFigureCollection ID, compare stock by condition, and keep a private watchlist. Requires Python 3.9+ with the standard library. No credentials, backend, payment processing or background jobs.

Example prompt for the installed skill

> Find Metal Build Hi-Nu Gundam, JAN 4573102629968, compare new and used offers, and tell me which listings still need verification. Save the item and date the results in my local catalogue.

The agent may use public web search and a local Python helper. The helper sends just the barcode as the product query to the selected stores. Additional stores use a public URL template and an agent-reviewed product sample. The destination for saved observations defaults to `~/.local/share/figure-price-check/catalog.sqlite3`. A one-off comparison does not save your collection.

The full [workflow](skills/figure-price-check/SKILL.md) includes examples and references. This is an independent prototype. Copyright © 2026 LucianoAdonis. All rights reserved. See the repository [rights notice](../../LICENSE).


Claude Code command for the marketplace

```text
/plugin install figure-price-check --marketplace LucianoAdonis/figure-price-check
```

See the [output guide](skills/figure-price-check/references/output.md) for an offline HTML artifact, an Excel-only report or a short answer in chat.
