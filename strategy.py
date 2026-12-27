"""Pure strategy decisions for Lyun Calm Forecast (predicted-predictions-week-01).

The race scores annualized MPPM(gamma=10) over eight UTC day splits of a
seven-day window on a $100,000 paper account.  Gamma 10 punishes variance
hard, and a binary contract is variance in its purest form, so every choice
here is about buying a *small, diversified, favourite-side* book and then
protecting it:

* Only prediction contracts, only the favourite side of a market, and only
  at a mid-to-strong price (0.58-0.93).  Near-certain contracts above 0.93
  pay almost nothing for a flip that costs the whole stake; longshots below
  the band are lottery tickets whose variance gamma=10 taxes away.  The
  favourite side of a liquid market also harvests the well documented
  favourite-longshot bias: crowds overpay for longshots, so the other side
  is systematically a touch cheap.
* Liquidity first: a market must show real Polymarket liquidity and 24h
  volume, and a tight spread, or it is skipped.  An illiquid mark is not a
  price, it is a trap for the exit.
* Small gross, hard caps: at most 3% of equity deployed in total, at most
  0.30% in any one market, at most 0.90% in any one theme (Cuba, Iran,
  Bitcoin, elections...), orders chunked to about $65 so no single fill
  decides a day split.  97% of the account stays in cash; ruin and
  liquidation are structurally impossible.
* Prefer contracts that resolve inside the race window: a resolution pays
  $1 and removes mark risk, while a contract ending months later can only
  drift.  Long-dated markets are allowed only as filler diversification.
* Tranches, not a lump: deployment is staged over the first three days so
  entry prices average instead of being guessed once, and later tranches
  only go out if the book is not already bleeding.
* Stop and lock, mechanically: a position whose price falls 0.15 below its
  entry (the thesis broke) is sold; a position that reaches 0.97 is sold
  too, because the last three cents are not worth flip risk.  At portfolio
  level a +0.35% equity gain locks everything flat, a -0.25% drawdown stops
  new buys, and -0.40% flattens the book.  Each split is a bounded bet.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

# --- price band -----------------------------------------------------------
MIN_PRICE = 0.58          # below this the favourite is not a favourite
MAX_PRICE = 0.93          # above this the flip risk is underpaid
LOCK_PRICE = 0.97         # sell into near-certainty, keep the gain
STOP_DROP = 0.15          # absolute price drop from entry that breaks thesis

# --- liquidity gates ------------------------------------------------------
MIN_LIQUIDITY = 25_000.0
MIN_VOLUME_24H = 20_000.0
MAX_SPREAD = 0.03

# --- sizing (fractions of equity) -----------------------------------------
MAX_GROSS_FRAC = 0.03
MAX_MARKET_FRAC = 0.0030
MAX_THEME_FRAC = 0.0090
CHUNK_USD = 65.0
MIN_QTY = 5.0             # venue minimum for prediction contracts
MAX_MARKETS = 16
MIN_MARKETS = 10          # also the race's minimum window fills

# --- portfolio stop / lock (fractions of starting equity) ------------------
PROFIT_LOCK_FRAC = 0.0035
STOP_BUYING_FRAC = -0.0025
FLATTEN_FRAC = -0.0040

RACE_END = datetime(2027, 1, 2, 23, 47, tzinfo=timezone.utc)

# Theme keywords: correlated headlines share one risk budget.
THEMES = (
    ("cuba", ("cuba", "cuban", "diaz-canel", "díaz-canel", "havana")),
    ("iran", ("iran", "tehran")),
    ("bitcoin", ("bitcoin", "btc", "satoshi")),
    ("ukraine", ("ukraine", "russia", "putin")),
    ("fed", ("fed ", "federal reserve", "interest rate")),
    ("france", ("french", "france", "bardella", "mélenchon", "melenchon")),
    ("us-politics", ("trump", "president", "republican", "democratic",
                     "secretary of defense", "hegseth")),
    ("sport", ("premier league", "corners", "real madrid", "getafe")),
)


def theme_of(name: str) -> str:
    low = name.lower()
    for theme, words in THEMES:
        if any(w in low for w in words):
            return theme
    return "other:" + low[:24]


@dataclass(frozen=True)
class Candidate:
    """One side of one binary market, priced from the public feed."""

    symbol: str          # predicted.gg symbol, e.g. FOO_NO.POLYMARKET
    name: str            # market question
    side: str            # "yes" or "no"
    price: float         # price of this side, 0..1
    liquidity: float
    volume_24h: float
    spread: float
    end: datetime | None
    price_increment: float = 0.001

    @property
    def theme(self) -> str:
        return theme_of(self.name)

    def resolves_in_window(self) -> bool:
        return self.end is not None and self.end <= RACE_END


def acceptable(c: Candidate) -> bool:
    """Hard gates: band, liquidity, spread.  No exceptions, no overrides."""
    return (
        MIN_PRICE <= c.price <= MAX_PRICE
        and c.liquidity >= MIN_LIQUIDITY
        and c.volume_24h >= MIN_VOLUME_24H
        and c.spread <= MAX_SPREAD
    )


def score(c: Candidate) -> float:
    """Rank candidates: in-window resolution and liquidity first, then a
    price sweet spot around 0.78 (enough payout to matter, still a clear
    favourite), with a small bonus for status-quo NO sides."""
    s = 0.0
    if c.resolves_in_window():
        s += 3.0
    elif c.end is not None and (c.end - RACE_END).days <= 35:
        s += 1.0
    s += min(c.liquidity, 500_000.0) / 500_000.0
    s += min(c.volume_24h, 300_000.0) / 300_000.0 * 0.5
    s -= abs(c.price - 0.78) * 2.0
    s -= c.spread * 10.0
    if c.side == "no":
        s += 0.15
    return s


def select(candidates: list[Candidate], equity: float,
           held_cost: dict[str, float] | None = None) -> list[Candidate]:
    """Pick a diversified book under the market/theme caps.

    ``held_cost`` maps symbol -> dollars already deployed, so a re-run tops
    up the same book instead of doubling it.
    """
    held_cost = held_cost or {}
    ranked = sorted((c for c in candidates if acceptable(c)),
                    key=score, reverse=True)
    picked: list[Candidate] = []
    seen_names: set[str] = set()
    seen_theme_end: set[tuple[str, object]] = set()
    theme_cost: dict[str, float] = {}
    market_cap = equity * MAX_MARKET_FRAC
    theme_cap = equity * MAX_THEME_FRAC
    for c in ranked:
        if len(picked) >= MAX_MARKETS:
            break
        if c.name in seen_names:
            continue  # never both sides, never the same question twice
        # One contract per theme per resolution date: two wordings of the
        # same event (a Fed hike and Fed no-change, say) are one bet
        # wearing two hats, and both can lose together.
        theme_end = (c.theme, c.end.date() if c.end else None)
        if theme_end in seen_theme_end:
            continue
        if theme_cost.get(c.theme, 0.0) + market_cap > theme_cap:
            continue
        picked.append(c)
        seen_names.add(c.name)
        seen_theme_end.add(theme_end)
        theme_cost[c.theme] = theme_cost.get(c.theme, 0.0) + market_cap
    return picked


def tranche_fraction(day_index: int) -> float:
    """Share of the full gross budget that may be deployed by race day.

    Day 0 is the opening UTC day.  Staging entry over three days averages
    prices; after day 2 the full (still tiny) budget is available.
    """
    return {0: 0.45, 1: 0.75}.get(day_index, 1.0)


def chunk_qty(price: float, dollars: float = CHUNK_USD) -> float:
    """Contracts for one chunk, respecting the venue minimum quantity."""
    if price <= 0:
        return 0.0
    qty = dollars / price
    return round(max(qty, MIN_QTY), 2)


def limit_price(c: Candidate) -> float:
    """Limit a touch through the public price so the order can fill, but
    never above the band ceiling: chasing a runaway favourite is how a
    calm book becomes a lottery ticket."""
    raw = min(c.price + 0.015, MAX_PRICE + 0.02, 0.94)
    inc = c.price_increment or 0.001
    steps = round(raw / inc)
    return round(steps * inc, 6)


def position_action(entry_price: float, mark_price: float | None) -> str:
    """'sell' when the stop or the profit lock fires, else 'hold'."""
    if mark_price is None:
        return "hold"
    if mark_price >= LOCK_PRICE:
        return "sell"          # bank near-certainty
    if mark_price <= entry_price - STOP_DROP:
        return "sell"          # thesis broke; cap the loss
    if mark_price <= 0.30:
        return "sell"          # favourite collapsed; do not ride it to zero
    return "hold"


def portfolio_action(equity: float, start_equity: float,
                     peak_equity: float) -> str:
    """'lock' (flatten and stop), 'stop_buying', or 'trade'."""
    if start_equity <= 0:
        return "trade"
    gain = equity / start_equity - 1.0
    if gain >= PROFIT_LOCK_FRAC:
        return "lock"
    if gain <= FLATTEN_FRAC:
        return "lock"
    if gain <= STOP_BUYING_FRAC:
        return "stop_buying"
    # Trailing guard: give back at most half of a solid peak gain.
    if peak_equity > start_equity * 1.002 and equity < peak_equity * 0.9985:
        return "stop_buying"
    return "trade"
