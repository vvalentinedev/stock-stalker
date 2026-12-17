# Stock Stalker

Monitor your favorite Stocks from the Terminal.

<img width="691" height="411" alt="image" src="https://github.com/user-attachments/assets/6f82a564-840e-420a-824b-7edfba847fd6" />

## Features
- Create and manage your custom Stocks list. Organize it into Themes and Sub-themes. Use `--peek` for a quick lookup of one or more tickers (`--peek NVDA GOOG AAPL`). 
- One-shot mode by default, for continuous mode use the `--watch` or `--continuous` flags (plus the `--interval` flag to define the refresh period) 
- Tracks average of High/Low per day, plus % changes for the period window (up to 1y by default, changeable with the `--period` flag).
- Allows Stocks, ETFs, share classes (`BRK-B`), foreign listings (`VOD.L`), crypto (`BTC-USD`), indices (`^GSPC`), futures (`ES=F`) and FX (`EURUSD=X`)

## Installation

```bash
pipx install git+https://github.com/vvalentinedev/stock-stalker.git
```

Or with `pip`:

```bash
pip install git+https://github.com/vvalentinedev/stock-stalker.git
```

For development, see [Development](#development).

Requires Python >= 3.10. Dependencies: `yfinance`, `pandas`, `platformdirs`, `rich`.

## Usage

```bash
# Run once with saved list (default period: 1y)
stock-stalker

# Replace tracked list
stock-stalker --newlist AAPL NVDA MSFT

# Add / remove tickers
stock-stalker --newlist-append MSFT TSLA
stock-stalker --newlist-remove GOOG

# Group tickers into themes and (nested) subthemes
stock-stalker --theme "TECH:NVDA,MSFT"
stock-stalker --theme "TECH:FAANG:GOOG,META" --theme "BANK:JPM,BAC"
stock-stalker --theme-append "TECH:FAANG:AAPL"   # create or extend a subtheme
stock-stalker --theme-append "TECH:MSFT"         # add to a top-level theme
stock-stalker --theme-list

# Choose history window (5d, 1mo, ytd, 1y, 2y, 5y, 10y, 15y, 20y, 25y, max)
stock-stalker --period 1mo
stock-stalker --period ytd
stock-stalker --period 25y   
stock-stalker --period max   # all available history

# Refresh continuously every 30s (default interval: 60s)
stock-stalker --watch --interval 30
stock-stalker --continuous --period 1mo --interval 30

# Modern table style (default is classic ASCII)
stock-stalker --modern
```

All flags (see `stock-stalker --help`):

| Flag | Description |
| ---- | ----------- |
| `--newlist TICKER [...]` | Replace the tracked ticker list |
| `--newlist-append TICKER [...]` | Add tickers to the tracked list |
| `--newlist-remove TICKER [...]` | Remove tickers from the tracked list |
| `--theme "NAME[:SUB]:TICKER,..."` | Create/replace a theme or nested subtheme (repeatable; empty members deletes, e.g. `--theme "TECH:"`) |
| `--theme-append "NAME[:SUB]:TICKER,..."` | Add tickers to a theme/subtheme, creating it if missing (repeatable) |
| `--theme-clear` | Delete all themes |
| `--theme-list` | List persisted themes and exit (no fetch) |
| `--period {5d,1mo,ytd,1y,2y,5y,10y,15y,20y,25y,max}` | Price history window used for changes (default: `1y`) |
| `--interval SECONDS` | Refresh interval for `--watch` (default: `60`, must be > 0) |
| `--watch, --continuous` | Refresh continuously (default: run once) |
| `--modern` | Use modern table style (default: classic ASCII) |
| `--refresh` | Ignore cached quotes and fetch fresh data |

## Examples

```bash
stock-stalker --newlist AAPL NVDA
stock-stalker --newlist-append MSFT --period 1mo
stock-stalker --newlist-remove GOOG
stock-stalker --period ytd --interval 30
```

## Development

```bash
git clone https://github.com/vvalentinedev/stock-stalker.git
cd stock-stalker
uv sync                      # creates .venv with the app (editable) + dev tools
uv run pytest                # run the test suite
uv run ruff check .          # lint
uv run stock-stalker --help  # run your working copy
```

Without `uv` (pip >= 25.1 for `--group`):

```bash
python -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e . --group dev
pytest
```

Dev tools (`pytest`, `ruff`) live in the `dev` dependency group in `pyproject.toml`; `uv sync` installs it by default and `uv.lock` pins every version.

Keep development runs away from your real ticker list and themes by pointing them at a scratch data dir (ignored by git):

```bash
export STOCK_STALKER_DATA_DIR="$PWD/.devdata"   # PowerShell: $env:STOCK_STALKER_DATA_DIR = "$PWD\.devdata"
uv run stock-stalker --newlist AAPL MSFT
```
