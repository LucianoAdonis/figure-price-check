# Contributing

Use [Issues](https://github.com/LucianoAdonis/figure-price-check/issues) for public bug reports and store suggestions. Include the command, a public product link, expected behavior and a minimal fictional example. Remove personal information and tracking parameters. Use [private reporting](SECURITY.md) for security concerns. Check the [rights notice](LICENSE) and contact the maintainer before reusing code.

## Local checks

There is no build step. From the repository root, use Python 3.9+ and a POSIX shell.

```sh
python3 -m unittest discover -s tests -v
SKILL="$PWD/plugins/figure-price-check/skills/figure-price-check"
python3 "$SKILL/scripts/render.py" "$SKILL/assets/example.json" --output "$(mktemp -d)/demo.html"
```

Use offline fixtures for parser changes. Cover a match, a near miss, missing data, changed markup and blocked access. Confirm unpriced entries remain visible. No live retailer access is needed to run the tests.

## Host checks

Use a disposable profile with the corresponding CLI installed. Start at the repository root.

**Codex**

```sh
export CODEX_HOME="$(mktemp -d)"
codex plugin marketplace add "$PWD"
codex plugin add figure-price-check@figure-tools
```

**Claude Code**

```sh
export CLAUDE_CONFIG_DIR="$(mktemp -d)"
claude plugin validate .
claude plugin validate ./plugins/figure-price-check
claude plugin marketplace add "$PWD"
claude plugin install figure-price-check@figure-tools --scope user
```

Start a fresh session with the same profile. Ask for the offline example using the [installation guide](README.md#install). Confirm both hosts load the same skill.

## Captures

With Node.js, Playwright and its Chromium browser available, run `node .github/assets/src/capture.mjs`. Use `CHROMIUM_PATH` for a local Chromium executable if needed. The script renders the bundled fictional sample and updates the two feature captures. Preserve the separate historical Buyfinder banner.
