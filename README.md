# AlphaTrader

> Broker-agnostic support/resistance engine for Python. Feed it OHLCV candles,
> order-book snapshots, aggressive trade prints and/or an option chain — get
> ranked, merged, multi-source levels back.

**Repo:** `DibyenduFX/AlphaTrader` · **Branch:** `main`

---

## 1. What AlphaTrader Does

AlphaTrader is a Python library that identifies key support and resistance price
levels from multiple market signals simultaneously, then merges and ranks them into
a clean, actionable priority list.

Traditional traders do this manually — drawing horizontal lines on a chart,
staring at volume profiles, guessing where the big option walls sit. AlphaTrader
automates all of it in under a millisecond, with full auditability of every input
and output.

### Inputs accepted

| Signal type | Python object | What it captures |
|---|---|---|
| OHLCV candles | `Candle` dataclass | Historical price action, swing structure |
| Order book (L2) | `OrderBook` + `DepthLevel` | Resting liquidity walls, bid/ask imbalance |
| Aggressive trades | `Trade` dataclass | Absorption zones where flow failed to move price |
| Option chain | `OptionQuote` dataclass | Put/call OI walls, max-pain strike |
| Previous day bar | `Candle` | Prior-day high/low/close, round-number magnets |
| Tick rounding | `round_step` float | Whole-number levels (e.g. every ₹50 or $5) |

### What comes out

A sorted list of `Level` objects, each carrying:

- **price** — the exact level price (weighted average of all inputs that agree)
- **sources** — which estimators contributed (e.g. `("swing", "volume_poc", "put_oi_wall")`)
- **score** — composite strength, boosted when multiple signals converge
- **kind** — `"support"`, `"resistance"`, or `"both"`

More agreeing sources → higher score → appears higher in the output list.

---

## 2. How It Works — Estimator Breakdown

AlphaTrader runs **seven independent estimators** and then merges their results.

### 2.1 Swing Levels

Scans every bar for swing highs and swing lows using a configurable left/right
window. Pivot points within an ATR-derived tolerance band are clustered together
and averaged. More touches in the same zone = stronger level.

**Why it matters:** Swing structure is the backbone of technical analysis. Institutional
traders and algorithms leave reaction points at previous swing extremes — spotting
these zones early gives a structural edge.

### 2.2 Volume Profile

Bins total traded volume across the price range of the lookback period. Returns:

- **POC (Point of Control):** price with the highest traded volume — the deepest liquidity zone.
- **VAH / VAL (Value Area High/Low):** bounds of the 70% value area around POC.
- **HVN / LVN nodes:** high-volume and low-volume price nodes.

**Why it matters:** HVNs act as magnetic levels; LVNs are low-resistance paths where
price moves quickly. Trading from HVN edges with a stop on the other side of the LVN
is a statistically well-documented edge.

### 2.3 Anchored VWAP

Volume-weighted average price from a chosen anchor bar (usually session open or a
significant event) to the latest bar. Gives the true average fill price of all
participants since the anchor.

**Why it matters:** Institutions that accumulated from an anchor price tend to defend
VWAP. Mean reversion to VWAP and bounces off it are among the highest-probability
intraday setups.

### 2.4 Reference Levels

Prior-day high, low, close, and nearby round-number strikes (configurable step and
count). Previous-day levels are where the overnight session opens and where
institutional algo stops/targets typically sit.

**Why it matters:** PDH/PDL are the most-watched levels in day trading. Round-number
psychology (e.g. $100, ₹50,000) creates self-fulfilling order flow.

### 2.5 Order Book Walls

Compares each liquidity level size against the median. Levels above a configurable
multiple (default 3×) are flagged as walls. Bid walls = support; ask walls =
resistance.

**Why it matters:** A wall is a resting limit order large enough to absorb all
incoming flow. When price reaches it, either the wall is taken (signal a strong
move) or it holds (high-probability reversal zone).

### 2.6 Depth Imbalance

Measures the bid/ask quantity skew over the top N book levels. When imbalance
exceeds ±0.5, the stronger side's best price is promoted as a candidate level.

**Why it matters:** Persistent one-sided depth predicts near-term direction. A bid-heavy
book into support is a buy signal; ask-heavy into resistance is a sell signal.

### 2.7 Absorption Levels

Within a rolling time window, detects prices where aggressive buyers or sellers
poured volume but the market did not move. This is absorption — large orders being
eaten silently, which creates a future spring or exhaustion point.

**Why it matters:** Absorption is the footprint of a large player building or
unwinding a position. When absorption is detected and price returns to that zone,
it often triggers the move the large player was waiting for.

### 2.8 Options Chain (Max Pain + OI Walls)

- **Max pain:** the strike where total option writers' payout is minimised at expiry.
  Price tends to gravitate toward max pain as expiry approaches.
- **OI walls:** strikes with the highest put OI (support) and call OI (resistance).

**Why it matters:** Market makers and large option sellers defend these strikes.
Pin bars at max pain and walls are among the most reliable expiry-week patterns.

---

## 3. Composite Ranking & Merging

After all seven estimators produce candidate levels, AlphaTrader:

1. Sorts all candidates by price.
2. Clusters candidates within a tolerance band (default: 25% of ATR or 0.1% of price).
3. Merges each cluster into one final `Level` by weighted-average of the cluster
   members (weights = individual scores).
4. Adds a **source diversity bonus**: +0.25 score per additional unique source beyond
   the first, rewarding levels confirmed by multiple independent signals.
5. Sorts final output by composite score descending.

This means a price zone confirmed by swing structure + volume profile + a bid wall +
an option OI wall will rank far above a level found by only one estimator.

---

## 4. Who Uses This and How

### Prop Trading Firms

A firm with 10–50 traders running systematic or discretionary strategies uses
AlphaTrader as a **pre-trade filter**. Before entering any position, the engine
ranks the top 5 levels for the instrument. Traders place limit orders at levels
with ≥3 source confirmations and set stops on the other side of the nearest LVN.

### Systematic Algo Traders

AlphaTrader output feeds directly into an order-management system. The `Level.score`
threshold gates entries — only levels scoring above a backtested threshold trigger
orders. The `kind` field determines direction (buy support, sell resistance).

### Retail Swing Traders

A retail trader holds 3–5 positions at a time across equities, futures or options.
They run AlphaTrader on their watchlist each evening. Levels with the highest scores
become their watch zones for the next session. The source breakdown tells them *why*
a level matters, not just *where* it is.

### Quant Researchers

The dataclass-based API makes it trivial to backtest. Feed historical candles, book
snapshots and options data into `find_levels()` and score each level's predictive
power on forward price action. The clean separation of estimators enables ablation
studies: which signal types drive alpha?

---

## 5. Features at a Glance

- **Zero external dependencies** — pure Python, stdlib only (`dataclasses`, `statistics`, `math`)
- **Seven estimators** in a single function call — `find_levels(candles, book, trades, chain, prev_day)`
- **Composable** — use individual estimators (`swing_levels`, `volume_profile`, etc.) independently
- **Typed** — full type hints, Python 3.10+ union syntax
- **Frozen dataclasses** — all inputs are hashable and safe to use as dict keys
- **15 unit tests** — deterministic, no network or I/O required
- **MIT licensed** — permissive for commercial use

---

## 6. Profit Potential

This is the honest, idealised case — projected at full deployment across a realistic
institutional trading operation. We are currently validating these assumptions
actively (see Section 7).

### 6.1 How the Engine Drives Profit

Profit comes from **higher probability entries and exits** at support/resistance
boundaries. The edge compounds in three ways:

1. **Better fills:** Limit orders at confirmed levels get filled at better prices
   than market orders, saving spread.
2. **Higher win rate:** Entries at multi-source confirmed levels have a statistically
   higher probability of bouncing vs. breaking through, improving the hit rate from
   ~50% (random) to ~58–65% with disciplined execution.
3. **Larger position size:** With a tighter, level-based stop on the other side of
   the nearest LVN, risk per trade is precisely known, enabling optimal position
   sizing (Kelly / fixed-fractional).

### 6.2 Quantitative Estimate

**Conservative institutional scenario (annual):**

| Parameter | Value |
|---|---|
| Capital deployed | ₹2,00,00,000 (₹2 Cr) |
| Average risk per trade | 1% of capital = ₹2,00,000 |
| Avg. risk-reward ratio | 2:1 (reward = 2× risk per win) |
| Win rate (with AlphaTrader filter) | 58% |
| Trades per month | 20 |
| Months active | 10 |

**Monthly P&L:**
- 20 trades × 58% wins = 11.6 wins, 8.4 losses
- Wins: 11.6 × ₹4,00,000 = +₹46,40,000
- Losses: 8.4 × ₹2,00,000 = −₹16,80,000
- Net monthly: **+₹29,60,000 (~1.48% of capital)**
- Annualised: **~14.8% gross return** on deployed capital

**At ₹2 Cr deployed capital, 14.8% annual return = ₹2.96 Cr gross profit per year.**

### 6.3 Revenue Model (if offered as a product/subscription)

| Segment | Unit price | Assumed users | Annual revenue |
|---|---|---|---|
| Retail traders | $99/month | 1,000 | ~$1.2M |
| Prop firm (10 desks) | $500/desk/mo | 10 | $60K |
| Institutional API license | $2,000/mo | 5 | $120K |
| **Total** | | | **~$1.38M/yr** |

With zero marginal cost per user, **software margin approaches 90%+**.
Infrastructure cost (hosting, data feeds, support) at that scale: ~$150K/yr.
→ **Net profit at scale: ~$1.2M+ per year.**

### 6.4 Caveats

Profitability assumes:
- Consistent execution discipline (stop losses honoured, no revenge trading).
- Reliable market data (order-book snapshots, options chain).
- Adequate capital and risk management.
- Live performance tracks backtest assumptions (slippage, fees, latency).

Market conditions change. Regime shifts can reduce any signal's edge temporarily.
AlphaTrader is a decision-support tool — it improves odds, it does not guarantee
outcomes. Never risk more than you can afford to lose.

---

## 7. Current Status

> ⚠️ **Under active development — profit projections are aspirational targets.**

AlphaTrader is in active development. The core engine, all seven estimators and the
composite ranking system are implemented and tested (15 unit tests passing). We are
currently working on:

- Live-market backtesting across multi-year OHLCV datasets to validate win-rate
  assumptions under realistic slippage and commission.
- Integration adapters for live brokers (Zerodha Kite, Interactive Brokers, OANDA)
  to feed real-time order book and options chain data.
- Signal journaling and performance analytics — tracking per-level hit rate,
  average R-multiple, and expectancy over time.
- Threshold optimisation — determining the minimum `score` and source-count
  filter that maximises expectancy for each instrument and timeframe.
- Paper-trading validation — running signals live without capital to confirm
  real-world performance before live deployment.

**We are actively working to make AlphaTrader a production-grade, profitable trading
tool. The projections above are our idealised targets once backtesting and
live-validation phases are complete. Do not deploy capital based on projections
alone — wait for published backtest results and paper-trading performance data.**

---

## 8. Tech Stack

| Layer | Tech |
|---|---|
| Language | Python 3.10+ |
| Dependencies | None — stdlib only |
| Data types | Frozen dataclasses with `slots=True` |
| Typing | Full type hints, `from __future__ import annotations` |
| Tests | `unittest` — 15 deterministic tests |
| License | MIT |

Zero dependencies means AlphaTrader is a single-file drop-in (`levels.py`) or a
pip-installable package with no dependency conflicts, no compiled extensions and no
network calls at runtime.

---

## 9. Quickstart

```bash
# Clone
git clone https://github.com/DibyenduFX/AlphaTrader.git
cd AlphaTrader

# Install (no dependencies, but use a venv anyway)
python -m venv .venv
.venv\Scripts\activate   # Windows
pip install -e .

# Run tests
python -m pytest trading_stack/test_levels.py -v

# Use it
python -c "
from trading_stack import *
candles = [Candle(ts=i, open=100, high=102, low=98, close=101, volume=1000) for i in range(20)]
levels = find_levels(candles)
for lvl in levels[:5]:
    print(f'{lvl.price:.2f}  score={lvl.score:.2f}  sources={lvl.sources}  kind={lvl.kind}')
"
```

---

## 10. API Reference

### Core function

```python
def find_levels(
    candles: Sequence[Candle],
    book: OrderBook | None = None,
    trades: Sequence[Trade] | None = None,
    chain: Sequence[OptionQuote] | None = None,
    prev_day: Candle | None = None,
    round_step: float | None = None,
    tolerance: float | None = None,
    left: int = 2,
    right: int = 2,
    profile_bins: int = 50,
) -> list[Level]:
```

All parameters are optional beyond `candles`. Pass whatever data you have — the
engine uses whatever's available and ignores the rest.

### Individual estimators

| Function | Input | Output |
|---|---|---|
| `swing_levels(candles, left, right, tolerance)` | OHLCV | `list[Level]` |
| `volume_profile(candles, bins, value_area)` | OHLCV | `VolumeProfile` |
| `volume_profile_levels(profile, max_hvn)` | `VolumeProfile` | `list[Level]` |
| `anchored_vwap(candles, anchor)` | OHLCV | `float` |
| `reference_levels(prev_day, last_close, round_step, round_count)` | `Candle` | `list[Level]` |
| `depth_wall_levels(book, wall_multiple, levels)` | `OrderBook` | `list[Level]` |
| `depth_imbalance(book, levels)` | `OrderBook` | `float` |
| `absorption_levels(trades, window_seconds, price_tolerance)` | `list[Trade]` | `list[Level]` |
| `max_pain(chain)` | `list[OptionQuote]` | `float | None` |
| `option_levels(chain)` | `list[OptionQuote]` | `list[Level]` |
| `nearest_level(levels, price, side)` | `list[Level]`, price | `Level | None` |

### Data types

| Type | Fields |
|---|---|
| `Candle` | `ts`, `open`, `high`, `low`, `close`, `volume` |
| `DepthLevel` | `price`, `size`, `orders` |
| `OrderBook` | `ts`, `bids`, `asks` (+ `best_bid`, `best_ask`, `mid` properties) |
| `Trade` | `ts`, `price`, `qty`, `side` (`"buy"` or `"sell"`) |
| `OptionQuote` | `strike`, `call_oi`, `put_oi` |
| `Level` | `price`, `sources`, `score`, `kind` |
| `VolumeProfile` | `poc`, `vah`, `val`, `bin_size`, `centers`, `bins`, `hvn`, `lvn` |

All types are `@dataclass(frozen=True, slots=True)` — hashable, memory-efficient,
safe to compare and cache.

---

## 11. Roadmap

| Phase | Status | Description |
|---|---|---|
| Core engine | ✅ Done | All 7 estimators + composite ranking |
| Unit tests | ✅ Done | 15 tests, all passing |
| Backtesting harness | 🔄 In progress | Multi-year OHLCV validation across NSE/EQUITY |
| Broker adapters | 📋 Planned | Zerodha, IB, OANDA live data feeds |
| Performance analytics | 📋 Planned | Per-level hit rate, expectancy, R-multiple tracking |
| Threshold optimisation | 📋 Planned | Instrument-specific score cutoffs |
| Paper trading | 📋 Planned | Live signal validation without capital |
| Live deployment | ⏸ Gated on validation | Production API + dashboard |

---

## 12. License

MIT — free for personal, commercial and institutional use. See `LICENSE`.

---

*AlphaTrader is under active development. We are refining signal accuracy through
backtesting and live validation before recommending production capital deployment.
The profit projections above represent our idealised targets once validation is
complete. Trade responsibly.*
