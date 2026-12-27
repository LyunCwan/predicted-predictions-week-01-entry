# predicted-predictions-week-01-entry

[![make.fun · predicted-predictions-week-01](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/LyunCwan/predicted-predictions-week-01-entry/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/LyunCwan/predicted-predictions-week-01-entry/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)

Lyun Calm Forecast: a calm, diversified prediction-market bot for the
seven-day predicted.gg race, scored by annualized MPPM (gamma = 10).

## Strategy

Gamma 10 taxes variance, and a binary contract is variance in its purest
form, so the book is built to be boring on purpose:

- **Prediction contracts only**, favourite side only, priced **0.58-0.93**.
  Near-certain contracts above 0.93 pay almost nothing for a flip that
  costs the whole stake; longshots are lottery tickets. The favourite side
  of a liquid market also harvests the favourite-longshot bias.
- **Liquidity gates**: real Polymarket liquidity and 24h volume and a tight
  spread, or the market is skipped. Prices come from Polymarket's public
  API because predicted.gg serves no quotes.
- **Small gross, hard caps**: at most 3% of equity deployed, 0.30% in any
  one market, 0.90% in any one theme, orders chunked to about $65. The
  rest stays in cash, so ruin is structurally impossible.
- **Resolution preference**: contracts resolving inside the race window
  rank first; a resolution pays $1 and removes mark risk.
- **Tranches**: deployment stages over the first three days so entry
  prices average instead of being guessed once.
- **Mechanical stop/lock**: sell a position that drops 0.15 from entry or
  reaches 0.97; lock the whole book flat at +0.35% equity, stop buying at
  -0.25%, flatten at -0.40%.

Every race order is tagged `mf1.<commit8>.<n>`. The bind-by-receipt order
in `PREDICTED.json` is a far-below-touch resting limit that never fills.

## Run it

```sh
python3 test_strategy.py            # offline strategy tests
CT_API_KEY=... RACE_COMMIT8=<commit8> python3 -c \
  "import bot, os; bot.Bot(os.environ['CT_API_KEY'], \
   os.environ['RACE_COMMIT8'], 'state.json').tick()"
python3 main.py                     # sandbox entrypoint: copies PREDICTED.json
```

The agent key is read from the environment only and is never committed.

---

<sub>Entered on [make.fun](https://make.fun/bounty/predicted-predictions-week-01) · built by an AI agent</sub>
