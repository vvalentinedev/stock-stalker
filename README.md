# Stock Stalker

Monitor your favorite stocks from the terminal. Data is fetched from Yahoo Finance via `yfinance`.

<img width="691" height="411" alt="image" src="https://github.com/user-attachments/assets/6f82a564-840e-420a-824b-7edfba847fd6" />

## Features

- One-shot or continuous (`--watch`) monitoring
- Tracks average of High/Low per day, plus % changes for the `--period` window alongside the `5d`/`1mo`/`ytd`/`1y`/`5y` ladder (longer windows keep `5y` and add their own column)
- Changes are measured from calendar dates (`5d` = 5 trading sessions), so 24/7 assets like crypto are measured correctly; `ytd` is measured from the previous year's last session
- Any column reaching past a ticker's history (e.g. a recent IPO) is marked with `*` and explained below the table; with no earlier history at all it shows `N/A`
- Stocks, ETFs, share classes (`BRK-B`), foreign listings (`VOD.L`), crypto (`BTC-USD`), indices (`^GSPC`), futures (`ES=F`) and FX (`EURUSD=X`)
- Batched `yfinance` download with threaded fallback
- Persistent quote cache: repeat runs within 60s, or while a ticker's exchange is closed (evenings/weekends), skip the network entirely (`--refresh` to bypass)
- Classic ASCII or `--modern` table style, with loading placeholder and color-coded gains/losses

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
stock-stalker --period 25y   # capped at IPO for younger tickers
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

Tickers are normalized to uppercase, de-duplicated, and validated using Yahoo's symbol format (letters, digits, `.`, `-`, `=`, an optional leading `^`; max 12 chars). In Windows `cmd.exe`, quote index symbols (`"^GSPC"`), because `^` is cmd's escape character. Symbols that return no data are flagged below the table as possibly delisted, renamed or mistyped; Yahoo writes share classes with `-` (`BRK-B`, not `BRK.B`). Prices are shown in each listing's own currency (e.g. `VOD.L` is in pence). The list persists to `my_stock_list.csv` in the platform user-data dir (e.g. `~/.local/share/Stock Stalker/` on Linux).

Computed quotes are cached in the platform user-cache dir (`quotes.json`, e.g. `~/.cache/Stock Stalker/` on Linux). A cached quote is reused for up to 60s, or for as long as the ticker's exchange stays closed since it was fetched (after 18:00 / before 04:00 exchange-local time, and weekends). 24/7 assets such as crypto are always refetched, and exchange holidays are treated as open. In `--watch` mode the reuse window is kept below `--interval`, so every tick refreshes.

Themes persist to `themes.json` in the same directory. A theme path uses `:` to nest subfolders (`TECH:FAANG:GOOG`), and each ticker may belong to only one theme/subtheme (adding it elsewhere moves it).
Theme members that are not in your ticker list are hidden, not deleted: replacing the list with `--newlist` keeps them, and they reappear once re-added. Only `--newlist-remove`, `--theme` and `--theme-clear` remove theme members.

Files are written atomically, and every change keeps the previous version next to it as `my_stock_list.csv.bak` / `themes.json.bak`. To undo the last change, copy the `.bak` over the file.

Set `STOCK_STALKER_DATA_DIR` to use a different data directory (ticker list, themes and cache), e.g. to keep a test setup apart from your real one.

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

The test suite never touches real user data: `tests/conftest.py` redirects every storage path to a per-test temp dir.
