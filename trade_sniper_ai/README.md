# TradeSniper AI

A production-quality algorithmic trading bot built in Python, powered by the Alpaca API.
**Paper trading by default — no real money at risk unless you explicitly enable live mode.**

---

## Features

- **Multi-confirmation strategy** — signals require VWAP, EMA, RSI, relative volume, breakout, and regime agreement
- **Market regime filter** — uses SPY and QQQ EMA crossovers to block trades in bearish markets
- **News sentiment gating** — blocks trades when recent news compound score is strongly negative
- **Full risk engine** — 1% per-trade risk, 3% daily loss limit, consecutive loss protection, max trades/day
- **Bracket orders** — every trade has an automatic take-profit and stop-loss attached
- **Manual approval mode** — print signal and wait for `[y/N]` before submitting
- **Trade journal** — every trade logged to CSV and SQLite, every rejection logged to file
- **Live dashboard** — account balance, positions, P&L, active signals printed every 5 seconds
- **Backtester** — replay any date range against the Alpaca historical data feed
- **Emergency kill switch** — `python main.py --kill` cancels all orders and closes all positions

---

## Project Structure

```
trade_sniper_ai/
├── main.py               # Entry point and trading loop
├── config.py             # All tunable parameters
├── .env.example          # API key template
├── requirements.txt
├── README.md
├── data/                 # Reserved for local data cache
├── logs/                 # Rotating daily log files
├── journals/             # trade_journal.csv + trade_journal.db
└── src/
    ├── broker.py         # Alpaca REST wrapper
    ├── market_data.py    # Bars, quotes, snapshots
    ├── indicators.py     # VWAP, RSI, EMA, SMA, ATR, support/resistance
    ├── news_sentiment.py # NewsAPI + VADER sentiment
    ├── strategy.py       # Signal generation + regime filter
    ├── risk_manager.py   # Position sizing + risk guards
    ├── execution.py      # Order submission + manual approval
    ├── journal.py        # CSV + SQLite trade log
    ├── backtester.py     # Historical simulation
    ├── dashboard.py      # Status panel
    └── utils.py          # Logger, timezone helpers, formatters
└── tests/
    ├── test_risk_manager.py
    └── test_position_sizing.py
```

---

## Quick Start

### 1. Clone and install dependencies

```bash
git clone <repo>
cd trade_sniper_ai
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure API keys

```bash
cp .env.example .env
```

Edit `.env` and fill in your **Alpaca paper trading** credentials (get them free at [alpaca.markets](https://alpaca.markets)):

```
ALPACA_API_KEY=your_paper_key
ALPACA_SECRET_KEY=your_paper_secret
ALPACA_BASE_URL=https://paper-api.alpaca.markets
```

Optionally add a [NewsAPI](https://newsapi.org) key for sentiment gating:

```
NEWS_API_KEY=your_news_api_key
```

### 3. Review config.py

Key settings to check before first run:

| Setting | Default | Description |
|---------|---------|-------------|
| `LIVE_MODE` | `False` | **Never set to True unless you intend to use real money** |
| `MANUAL_APPROVAL` | `False` | Prompt before every order |
| `WATCHLIST` | 10 liquid tickers | Symbols to scan |
| `MAX_RISK_PER_TRADE_PCT` | `0.01` | 1% of equity per trade |
| `DAILY_MAX_LOSS_PCT` | `0.03` | 3% daily drawdown halt |
| `MIN_RR_RATIO` | `2.0` | Minimum risk-to-reward |

### 4. Run in paper mode

```bash
python main.py
```

The bot will:
1. Connect to Alpaca paper trading
2. Scan your watchlist every 5 seconds during market hours
3. Print a live dashboard with account status, positions, and signals
4. Log every decision (entry and rejection) to `logs/trade_sniper_YYYYMMDD.log`
5. Journal every trade to `journals/trade_journal.csv` and `journals/trade_journal.db`

### 5. Enable manual approval (recommended for first live run)

In `config.py`:
```python
MANUAL_APPROVAL = True
```

The bot will print the full signal detail and wait for `[y/N]` before submitting.

---

## Running the Backtester

```bash
python main.py --backtest
```

Configure the date range and initial capital in `config.py`:

```python
BACKTEST_START           = "2024-01-01"
BACKTEST_END             = "2024-12-31"
BACKTEST_INITIAL_CAPITAL = 100_000.0
```

Results print to console and trades save to `journals/backtest_trades.csv`.

---

## Emergency Kill Switch

```bash
python main.py --kill
```

This immediately:
1. Cancels all open orders
2. Closes all open positions at market price

The kill switch can also be engaged programmatically:
```python
risk_manager.engage_kill_switch()
```

---

## Running Tests

```bash
pytest tests/ -v
```

Tests cover the risk manager and position sizing logic with 20+ assertions.

---

## Enabling Live Mode (Advanced)

> **Warning: enabling live mode risks real money. Only do this after extensive paper trading.**

1. Set your live API credentials in `.env`:
   ```
   ALPACA_LIVE_API_KEY=your_live_key
   ALPACA_LIVE_SECRET_KEY=your_live_secret
   ALPACA_LIVE_BASE_URL=https://api.alpaca.markets
   ```

2. In `config.py`:
   ```python
   LIVE_MODE = True
   ```

3. Consider also setting `MANUAL_APPROVAL = True` so every trade requires your confirmation.

---

## Signal Logic

A **LONG** signal fires only when **all** of the following conditions are true:

| # | Condition | Threshold |
|---|-----------|-----------|
| 1 | Price > VWAP | — |
| 2 | Price > 20 EMA | — |
| 3 | RSI in range | 45–70 |
| 4 | Relative volume | ≥ 1.5× 20-day avg |
| 5 | Price breaks above resistance | last N closes above prior highs |
| 6 | Market regime (SPY/QQQ) | bullish or neutral |
| 7 | Bid-ask spread | ≤ 0.3% |
| 8 | Risk-to-reward | ≥ 2:1 |
| 9 | News sentiment | not strongly negative (VADER ≥ −0.3) |

Trades are **blocked** when:
- Volume too low (rel vol < 1.5)
- Spread too wide
- Regime is bearish
- News strongly negative
- Daily loss limit reached
- Consecutive loss limit reached
- No clean stop-loss area (stop would be ≤ 0 or invalid)
- Kill switch active

---

## Architecture Notes

- **No global state** — each module is a class; state lives in `RiskManager.state`
- **Retry logic** — all Alpaca API calls use exponential backoff (3 retries)
- **Paper-safe guard** — a secondary URL check prevents accidental live orders
- **Modular** — swap out `news_sentiment.py` for any data source; swap `broker.py` for a different broker
- **Fully logged** — INFO to console, DEBUG to file; every rejection has a reason

---

## Disclaimer

This software is provided for educational purposes only. Algorithmic trading involves significant financial risk. Past performance in backtesting does not guarantee future results. The authors are not responsible for any financial losses. Always paper trade extensively before considering live deployment.
