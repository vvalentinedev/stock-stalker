# Stock Stalker

Monitor your favorite stocks from the terminal. Data is fetched from Yahoo Finance via `yfinance`.

<img width="691" height="411" alt="image" src="https://github.com/user-attachments/assets/6f82a564-840e-420a-824b-7edfba847fd6" />

## Features

- One-shot or continuous (`--watch`) monitoring
- Tracks average of High/Low per day, plus % changes for `5d`, `1mo`, `ytd`, `1y`, `5y` depending on `--period`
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

Or for development:

```bash
git clone https://github.com/vvalentinedev/stock-stalker.git
cd stock-stalker
uv sync  # or: pip install -e .[test] / pip install -e .
```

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

# Choose history window (5d, 1mo, ytd, 1y, 5y)
stock-stalker --period 1mo
stock-stalker --period ytd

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
| `--period {5d,1mo,ytd,1y,5y}` | Price history window used for changes (default: `1y`) |
| `--interval SECONDS` | Refresh interval for `--watch` (default: `60`, must be > 0) |
| `--watch, --continuous` | Refresh continuously (default: run once) |
| `--modern` | Use modern table style (default: classic ASCII) |
| `--refresh` | Ignore cached quotes and fetch fresh data |

Tickers are normalized to uppercase, de-duplicated, and validated (`A-Z`, `.`, `-`, max 12 chars). The list persists to `my_stock_list.csv` in the platform user-data dir (e.g. `~/.local/share/Stock Stalker/` on Linux).

Computed quotes are cached in the platform user-cache dir (`quotes.json`, e.g. `~/.cache/Stock Stalker/` on Linux). A cached quote is reused for up to 60s, or for as long as the ticker's exchange stays closed since it was fetched (after 18:00 / before 04:00 exchange-local time, and weekends). 24/7 assets such as crypto are always refetched, and exchange holidays are treated as open. In `--watch` mode the reuse window is kept below `--interval`, so every tick refreshes.

## Examples

```bash
stock-stalker --newlist AAPL NVDA
stock-stalker --newlist-append MSFT --period 1mo
stock-stalker --newlist-remove GOOG
stock-stalker --period ytd --interval 30
```

## Development

```bash
uv sync
uv run pytest
uv run ruff check .  # if configured
python -m stock_stalker --help
```
