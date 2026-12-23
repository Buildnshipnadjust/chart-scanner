# Market Scanner

A free, fully automated technical scanner for **all S&P 500 stocks**, **global ETFs, indices and Korean stocks**, and the **top 100 cryptocurrencies**,
with a phone app you can install on Android.

**App:** https://buildnshipnadjust.github.io/chart-scanner/
**First-time setup:** [docs/SETUP.md](docs/SETUP.md)

Every hour during US trading hours plus a final scan after the close (stocks), and every 4 hours (crypto), GitHub Actions downloads daily candles,
scores every asset from **−100 (very bearish) to +100 (very bullish)**, and publishes the results to the app.
It costs €0: it runs on GitHub's free Actions and Pages for public repos and uses free data sources.

> ⚠️ **Not financial advice.** Automated technical signals for information and education only.

## What it checks

| Group | Signals |
|---|---|
| Trend | Price vs 50- and 200-day averages, golden cross / death cross |
| Momentum | RSI(14) overbought / oversold, MACD crossovers |
| Breakouts | New 20-day and 55-day highs / lows |
| Volume | Volume spike vs the 20-day average, in the direction of the move |
| Volatility | Bollinger Band squeeze, and which way it breaks out |

Labels: **Strong Bullish** (≥ 50), **Bullish** (≥ 20), **Neutral**, **Bearish** (≤ −20), **Strong Bearish** (≤ −50).
Every rule, weight and threshold is in [`config.yaml`](config.yaml).

## How it works

```
GitHub Actions (schedule)
   │  python -m scanner stocks / crypto,  python -m scanner.markets
   ├─ S&P 500 list ── Wikipedia (weekly), backup: GitHub datasets mirror, then last saved list
   ├─ Stock candles ─ Yahoo Finance (yfinance), batches + retries + cache; backup: Stooq (optional key)
   ├─ Global list ─── config.yaml, section `global`; candles from Yahoo Finance (Korea: .KS tickers)
   ├─ Crypto list ─── CoinGecko Demo API (top 100, no stablecoins / wrapped / staked tokens)
   ├─ Crypto candles  Kraken → Coinbase → CoinGecko daily closes (line chart)
   │
   ├─ data/stocks.json, global.json, crypto.json → committed to main (scores, signals, changes)
   ├─ candles + state                      → `data` branch, overwritten each run (repo stays small)
   └─ web/ + data                          → published to GitHub Pages (the app)
```

One failing ticker never breaks a run: it is retried, then shown with its last saved data, and listed under
"Details" at the bottom of the app. If a data source is down and fewer than half the assets can be scored,
the previous results are kept.

## Repository layout

```
config.yaml                 all rules, weights and settings
requirements.txt            Python packages
scanner/
  main.py                   entry point: python -m scanner stocks|crypto
  signals.py                scoring rules → plain-language signals
  indicators.py             SMA, EMA, RSI, MACD, Bollinger Bands
  stocks.py                 S&P 500 list + Yahoo/Stooq downloads
  markets.py                Global tab: ETFs, indices, Korean stocks, per-market trading hours
  crypto.py                 CoinGecko list + Kraken/Coinbase/CoinGecko candles
  alerts.py                 optional ntfy / Telegram alerts
  common.py                 HTTP retries, storage helpers
web/                        the app (PWA): index.html, app.js, style.css, sw.js, manifest
  lib/                      TradingView Lightweight Charts (Apache-2.0)
data/                       latest results (written by the scanner)
.github/workflows/scan.yml  schedule + publish
.github/workflows/test.yml  quick live test on pull requests
docs/SETUP.md               beginner setup guide
```

## Run it on a computer (optional)

```bash
pip install -r requirements.txt
export COINGECKO_API_KEY=CG-xxxx      # optional locally
python -m scanner stocks --limit 20   # quick test with 20 stocks
python -m scanner crypto --limit 10
cd web && ln -s ../data data && python -m http.server   # then open http://localhost:8000
```

Charts in the local preview need the candle files, which are saved in `.store/candles`
(`cp -r .store/candles data/` before starting the server).
