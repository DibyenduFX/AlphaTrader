"""Support/resistance engine.

Broker-agnostic and dependency-free: feed it OHLCV candles, an order-book
snapshot, aggressive trade prints and/or an option chain, and it returns
ranked support/resistance levels.

Typical use::

    levels = find_levels(
        candles=candles,
        book=OrderBook(ts=..., bids=..., asks=...),
        trades=prints,
        chain=option_chain,
        prev_day=yesterday,
        round_step=50,
    )
    for level in levels[:5]:
        print(level)
"""

from __future__ import annotations

from dataclasses import dataclass
from math import floor, inf
from statistics import median
from typing import Sequence


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Candle:
    """One OHLCV bar. ``ts`` is any monotonic unit (epoch seconds is fine)."""

    ts: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass(frozen=True, slots=True)
class DepthLevel:
    """One price level of an order book."""

    price: float
    size: float
    orders: int = 0


@dataclass(frozen=True, slots=True)
class OrderBook:
    """An L2 snapshot. ``bids`` are sorted high-to-low, ``asks`` low-to-high."""

    ts: int
    bids: tuple[DepthLevel, ...]
    asks: tuple[DepthLevel, ...]

    @property
    def best_bid(self) -> float | None:
        return max((level.price for level in self.bids), default=None)

    @property
    def best_ask(self) -> float | None:
        return min((level.price for level in self.asks), default=None)

    @property
    def mid(self) -> float | None:
        bid, ask = self.best_bid, self.best_ask
        if bid is None or ask is None:
            return None
        return (bid + ask) / 2


@dataclass(frozen=True, slots=True)
class Trade:
    """An aggressive print. ``side`` is the aggressor: ``"buy"`` or ``"sell"``."""

    ts: int
    price: float
    qty: float
    side: str


@dataclass(frozen=True, slots=True)
class OptionQuote:
    """Open interest for one option strike (any consistent unit, e.g. lots)."""

    strike: float
    call_oi: float = 0.0
    put_oi: float = 0.0


@dataclass(frozen=True, slots=True)
class Level:
    """A candidate or merged support/resistance level.

    ``sources`` names the estimators that produced it, ``score`` ranks it,
    and ``kind`` is ``"support"``, ``"resistance"`` or ``"both"``.
    """

    price: float
    sources: tuple[str, ...] = ()
    score: float = 0.0
    kind: str = "both"


@dataclass(frozen=True, slots=True)
class VolumeProfile:
    """Result of :func:`volume_profile`.

    ``bins[i]`` is the traded volume around ``centers[i]``; ``hvn`` and
    ``lvn`` are high/low-volume node prices.
    """

    poc: float
    vah: float
    val: float
    bin_size: float
    centers: tuple[float, ...]
    bins: tuple[float, ...]
    hvn: tuple[float, ...]
    lvn: tuple[float, ...]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _kind(price: float, reference: float, tolerance: float = 0.0) -> str:
    if price < reference - tolerance:
        return "support"
    if price > reference + tolerance:
        return "resistance"
    return "both"


def _cluster_points(
    points: Sequence[tuple[float, float]], tolerance: float
) -> list[list[tuple[float, float]]]:
    """Greedy 1-D clustering. Each point is ``(price, strength)``."""
    if not points:
        return []
    ordered = sorted(points, key=lambda p: p[0])
    clusters: list[list[tuple[float, float]]] = [[ordered[0]]]
    anchor = ordered[0][0]
    for point in ordered[1:]:
        if point[0] - anchor <= tolerance:
            clusters[-1].append(point)
        else:
            clusters.append([point])
            anchor = point[0]
    return clusters


def _weighted_mean(cluster: Sequence[tuple[float, float]]) -> float:
    total = sum(max(strength, 1e-9) for _, strength in cluster)
    return sum(price * max(strength, 1e-9) for price, strength in cluster) / total


# ---------------------------------------------------------------------------
# 1. Price structure
# ---------------------------------------------------------------------------


def atr(candles: Sequence[Candle], period: int = 14) -> float:
    """Simple average true range over the last ``period`` bars."""
    if len(candles) < 2:
        return 0.0
    true_ranges = []
    for previous, current in zip(candles, candles[1:]):
        true_ranges.append(
            max(
                current.high - current.low,
                abs(current.high - previous.close),
                abs(current.low - previous.close),
            )
        )
    window = true_ranges[-period:]
    return sum(window) / len(window) if window else 0.0


def swing_levels(
    candles: Sequence[Candle],
    left: int = 2,
    right: int = 2,
    tolerance: float | None = None,
) -> list[Level]:
    """Cluster swing highs/lows into levels."""
    if len(candles) < left + right + 1:
        return []

    pivots: list[tuple[float, float]] = []
    for index in range(left, len(candles) - right):
        window = candles[index - left : index + right + 1]
        if candles[index].high >= max(candle.high for candle in window):
            pivots.append((candles[index].high, 1.0))
        if candles[index].low <= min(candle.low for candle in window):
            pivots.append((candles[index].low, 1.0))

    if not pivots:
        return []

    last_close = candles[-1].close
    tol = tolerance if tolerance is not None else max(atr(candles) * 0.25, last_close * 0.001)
    levels: list[Level] = []
    for cluster in _cluster_points(pivots, tol):
        touches = len(cluster)
        price = _weighted_mean(cluster)
        levels.append(
            Level(
                price=price,
                sources=("swing",),
                score=min(1.0, touches / 4),
                kind=_kind(price, last_close, tol),
            )
        )
    return levels


# ---------------------------------------------------------------------------
# 2. Volume profile
# ---------------------------------------------------------------------------


def volume_profile(
    candles: Sequence[Candle], bins: int = 50, value_area: float = 0.70
) -> VolumeProfile | None:
    """Build a volume profile and its value area."""
    if not candles or bins < 1:
        return None

    low = min(candle.low for candle in candles)
    high = max(candle.high for candle in candles)
    if high <= low:
        center = low
        total = sum(candle.volume for candle in candles)
        return VolumeProfile(
            poc=center,
            vah=center,
            val=center,
            bin_size=0.0,
            centers=(center,),
            bins=(total,),
            hvn=(center,),
            lvn=(),
        )

    bin_size = (high - low) / bins
    volumes = [0.0] * bins
    for candle in candles:
        lo_index = min(bins - 1, max(0, int((candle.low - low) / bin_size)))
        hi_index = min(bins - 1, max(0, int((candle.high - low) / bin_size)))
        span = hi_index - lo_index + 1
        share = candle.volume / span
        for index in range(lo_index, hi_index + 1):
            volumes[index] += share

    centers = [low + (index + 0.5) * bin_size for index in range(bins)]
    poc_index = max(range(bins), key=volumes.__getitem__)
    total_volume = sum(volumes)
    target = total_volume * value_area

    included = {poc_index}
    accumulated = volumes[poc_index]
    lower = upper = poc_index
    while accumulated < target and (lower > 0 or upper < bins - 1):
        below = volumes[lower - 1] if lower > 0 else -1.0
        above = volumes[upper + 1] if upper < bins - 1 else -1.0
        if above >= below:
            upper += 1
            accumulated += volumes[upper]
            included.add(upper)
        else:
            lower -= 1
            accumulated += volumes[lower]
            included.add(lower)

    mean_volume = total_volume / bins
    hvn, lvn = [], []
    for index in range(1, bins - 1):
        if (
            volumes[index] >= mean_volume
            and volumes[index] >= volumes[index - 1]
            and volumes[index] >= volumes[index + 1]
        ):
            hvn.append(centers[index])
        if (
            volumes[index] <= mean_volume
            and volumes[index] <= volumes[index - 1]
            and volumes[index] <= volumes[index + 1]
        ):
            lvn.append(centers[index])

    return VolumeProfile(
        poc=centers[poc_index],
        vah=centers[max(included)] + bin_size / 2,
        val=centers[min(included)] - bin_size / 2,
        bin_size=bin_size,
        centers=tuple(centers),
        bins=tuple(volumes),
        hvn=tuple(hvn),
        lvn=tuple(lvn),
    )


def volume_profile_levels(
    profile: VolumeProfile, max_hvn: int = 3
) -> list[Level]:
    """Turn a volume profile into candidate levels."""
    if profile.bin_size == 0:
        return [Level(profile.poc, ("volume_profile",), 1.0)]
    levels = [
        Level(profile.poc, ("volume_poc",), 1.0),
        Level(profile.vah, ("value_area_high",), 0.8),
        Level(profile.val, ("value_area_low",), 0.8),
    ]
    if profile.hvn:
        ranked = sorted(
            profile.hvn,
            key=lambda price: -profile.bins[
                min(
                    range(len(profile.centers)),
                    key=lambda index: abs(profile.centers[index] - price),
                )
            ],
        )
        for price in ranked[:max_hvn]:
            levels.append(Level(price, ("volume_hvn",), 0.6))
    return levels


# ---------------------------------------------------------------------------
# 3. Anchored VWAP
# ---------------------------------------------------------------------------


def anchored_vwap(candles: Sequence[Candle], anchor: int = 0) -> float:
    """Volume-weighted average price from ``anchor`` to the latest bar."""
    subset = candles[anchor:]
    if not subset:
        return 0.0
    total_volume = sum(candle.volume for candle in subset)
    if total_volume <= 0:
        return subset[-1].close
    return (
        sum(
            ((candle.high + candle.low + candle.close) / 3) * candle.volume
            for candle in subset
        )
        / total_volume
    )


# ---------------------------------------------------------------------------
# 4. Reference levels
# ---------------------------------------------------------------------------


def reference_levels(
    prev_day: Candle,
    last_close: float | None = None,
    round_step: float | None = None,
    round_count: int = 5,
) -> list[Level]:
    """Previous-day high/low/close and nearby round numbers."""
    reference = last_close if last_close is not None else prev_day.close
    tolerance = max(reference * 0.0005, 1e-9)
    levels = [
        Level(prev_day.high, ("prev_day_high",), 1.0, _kind(prev_day.high, reference, tolerance)),
        Level(prev_day.low, ("prev_day_low",), 1.0, _kind(prev_day.low, reference, tolerance)),
        Level(prev_day.close, ("prev_day_close",), 0.7, "both"),
    ]

    if round_step and round_step > 0:
        base = floor(reference / round_step) * round_step
        for offset in range(-round_count, round_count + 1):
            price = base + offset * round_step
            if price <= 0:
                continue
            distance = abs(offset)
            strength = max(0.2, 0.5 - 0.05 * distance)
            levels.append(
                Level(
                    price,
                    ("round_number",),
                    strength,
                    _kind(price, reference, tolerance),
                )
            )
    return levels


# ---------------------------------------------------------------------------
# 5. Order book
# ---------------------------------------------------------------------------


def depth_wall_levels(
    book: OrderBook, wall_multiple: float = 3.0, levels: int | None = None
) -> list[Level]:
    """Detect resting liquidity walls relative to the median level size."""
    bids = sorted(book.bids, key=lambda level: -level.price)
    asks = sorted(book.asks, key=lambda level: level.price)
    if levels is not None:
        bids, asks = bids[:levels], asks[:levels]

    sizes = [level.size for level in (*bids, *asks) if level.size > 0]
    if not sizes:
        return []
    typical = median(sizes)
    if typical <= 0:
        return []

    candidates: list[Level] = []
    for side, book_side, kind in (("bid", bids, "support"), ("ask", asks, "resistance")):
        for level in book_side:
            ratio = level.size / typical
            if ratio >= wall_multiple:
                candidates.append(
                    Level(
                        price=level.price,
                        sources=(f"{side}_wall",),
                        score=min(1.0, ratio / (wall_multiple * 2)),
                        kind=kind,
                    )
                )
    return candidates


def depth_imbalance(book: OrderBook, levels: int = 10) -> float:
    """(bid qty - ask qty) / (bid qty + ask qty) over the top ``levels``."""
    bids = sorted(book.bids, key=lambda level: -level.price)[:levels]
    asks = sorted(book.asks, key=lambda level: level.price)[:levels]
    bid_qty = sum(level.size for level in bids)
    ask_qty = sum(level.size for level in asks)
    total = bid_qty + ask_qty
    return 0.0 if total <= 0 else (bid_qty - ask_qty) / total


# ---------------------------------------------------------------------------
# 6. Absorption
# ---------------------------------------------------------------------------


def absorption_levels(
    trades: Sequence[Trade],
    window_seconds: int = 60,
    price_tolerance: float | None = None,
) -> list[Level]:
    """Find prices where aggressive flow failed to move the market."""
    if len(trades) < 2:
        return []

    cutoff = max(trade.ts for trade in trades) - window_seconds
    window = [trade for trade in trades if trade.ts >= cutoff]
    if len(window) < 2:
        return []

    buy_qty = sum(trade.qty for trade in window if trade.side == "buy")
    sell_qty = sum(trade.qty for trade in window if trade.side == "sell")
    if buy_qty + sell_qty <= 0:
        return []

    first_price = window[0].price
    last_price = window[-1].price
    tolerance = price_tolerance if price_tolerance is not None else max(last_price * 0.0005, 0.01)
    price_change = last_price - first_price

    levels: list[Level] = []
    if sell_qty > buy_qty and price_change >= -tolerance:
        dominant = [trade for trade in window if trade.side == "sell"]
        price = max(dominant, key=lambda trade: trade.qty).price
        ratio = sell_qty / max(buy_qty, 1e-9)
        levels.append(Level(price, ("absorption",), min(1.0, ratio / 3), "support"))
    if buy_qty > sell_qty and price_change <= tolerance:
        dominant = [trade for trade in window if trade.side == "buy"]
        price = max(dominant, key=lambda trade: trade.qty).price
        ratio = buy_qty / max(sell_qty, 1e-9)
        levels.append(Level(price, ("absorption",), min(1.0, ratio / 3), "resistance"))
    return levels


# ---------------------------------------------------------------------------
# 7. Options
# ---------------------------------------------------------------------------


def max_pain(chain: Sequence[OptionQuote]) -> float | None:
    """Strike at which total option-writer payout is minimised at expiry."""
    strikes = sorted({quote.strike for quote in chain})
    if not strikes:
        return None
    best_strike, best_loss = strikes[0], inf
    for settle in strikes:
        loss = 0.0
        for quote in chain:
            loss += quote.call_oi * max(0.0, settle - quote.strike)
            loss += quote.put_oi * max(0.0, quote.strike - settle)
        if loss < best_loss:
            best_strike, best_loss = settle, loss
    return best_strike


def option_levels(chain: Sequence[OptionQuote]) -> list[Level]:
    """Put-OI wall (support), call-OI wall (resistance) and max pain."""
    if not chain:
        return []
    levels: list[Level] = []
    wall = max(chain, key=lambda quote: quote.put_oi)
    levels.append(Level(wall.strike, ("put_oi_wall",), 1.0, "support"))
    wall = max(chain, key=lambda quote: quote.call_oi)
    levels.append(Level(wall.strike, ("call_oi_wall",), 1.0, "resistance"))
    pain = max_pain(chain)
    if pain is not None:
        levels.append(Level(pain, ("max_pain",), 0.8, "both"))
    return levels


# ---------------------------------------------------------------------------
# Composite ranking
# ---------------------------------------------------------------------------


def _merge_levels(
    candidates: Sequence[Level], tolerance: float, reference: float
) -> list[Level]:
    if not candidates:
        return []
    ordered = sorted(candidates, key=lambda level: level.price)
    clusters: list[list[Level]] = [[ordered[0]]]
    anchor = ordered[0].price
    for candidate in ordered[1:]:
        if candidate.price - anchor <= tolerance:
            clusters[-1].append(candidate)
        else:
            clusters.append([candidate])
            anchor = candidate.price

    merged: list[Level] = []
    for cluster in clusters:
        sources = tuple(
            dict.fromkeys(source for member in cluster for source in member.sources)
        )
        score = sum(member.score for member in cluster) + 0.25 * max(0, len(sources) - 1)
        price = _weighted_mean([(member.price, member.score) for member in cluster])
        merged.append(
            Level(
                price=price,
                sources=sources,
                score=score,
                kind=_kind(price, reference, tolerance),
            )
        )
    return sorted(merged, key=lambda level: level.score, reverse=True)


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
    """Run every estimator and return merged, ranked levels."""
    if not candles:
        return []

    last_close = candles[-1].close
    candidates: list[Level] = []

    candidates.extend(swing_levels(candles, left=left, right=right, tolerance=tolerance))

    profile = volume_profile(candles, bins=profile_bins)
    if profile is not None:
        candidates.extend(volume_profile_levels(profile))

    vwap = anchored_vwap(candles)
    if vwap > 0:
        candidates.append(Level(vwap, ("vwap",), 0.8, _kind(vwap, last_close)))

    if prev_day is not None:
        candidates.extend(
            reference_levels(prev_day, last_close=last_close, round_step=round_step)
        )

    if book is not None:
        candidates.extend(depth_wall_levels(book))
        imbalance = depth_imbalance(book)
        if book.mid is not None and abs(imbalance) >= 0.5:
            price = book.best_bid if imbalance > 0 else book.best_ask
            if price is not None:
                kind = "support" if imbalance > 0 else "resistance"
                candidates.append(Level(price, ("depth_imbalance",), abs(imbalance), kind))

    if trades:
        candidates.extend(absorption_levels(trades))

    if chain:
        candidates.extend(option_levels(chain))

    tol = tolerance if tolerance is not None else max(atr(candles) * 0.25, last_close * 0.001)
    return _merge_levels(candidates, tol, last_close)


def nearest_level(
    levels: Sequence[Level], price: float, side: str | None = None
) -> Level | None:
    """Closest level to ``price``, optionally only above/below it."""
    pool = list(levels)
    if side == "above":
        pool = [level for level in pool if level.price >= price]
    elif side == "below":
        pool = [level for level in pool if level.price <= price]
    if not pool:
        return None
    return min(pool, key=lambda level: abs(level.price - price))
