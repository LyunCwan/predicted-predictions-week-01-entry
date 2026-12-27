"""Offline tests for the pure strategy rules.  Run: python3 test_strategy.py"""

from datetime import datetime, timezone

import strategy as S
from bind import bind_nonce


def cand(symbol, name, side, price, liq=100_000, vol=50_000, spread=0.01,
         end=datetime(2027, 1, 1, tzinfo=timezone.utc)):
    return S.Candidate(symbol=symbol, name=name, side=side, price=price,
                       liquidity=liq, volume_24h=vol, spread=spread, end=end)


def test_band_and_liquidity_gates():
    assert S.acceptable(cand("A_YES.POLYMARKET", "A?", "yes", 0.75))
    assert not S.acceptable(cand("A_YES.POLYMARKET", "A?", "yes", 0.97))
    assert not S.acceptable(cand("A_YES.POLYMARKET", "A?", "yes", 0.40))
    assert not S.acceptable(cand("A_YES.POLYMARKET", "A?", "yes", 0.75,
                                 liq=1_000))
    assert not S.acceptable(cand("A_YES.POLYMARKET", "A?", "yes", 0.75,
                                 spread=0.20))


def test_select_diversifies_and_never_both_sides():
    pool = [
        cand("CUBA_NO.POLYMARKET", "US strike on Cuba?", "no", 0.84),
        cand("CUBA_YES.POLYMARKET", "US strike on Cuba?", "yes", 0.84),
        cand("IRAN_YES.POLYMARKET", "Ceasefire with Iran continues?",
             "yes", 0.88),
        cand("BTC_NO.POLYMARKET", "Bitcoin reach $52,500?", "no", 0.65),
        cand("FED_YES.POLYMARKET", "Fed increase interest rates?",
             "yes", 0.88),
        cand("AI_NO.POLYMARKET", "Google best AI model?", "no", 0.90),
    ]
    book = S.select(pool, 100_000)
    names = [c.name for c in book]
    assert len(names) == len(set(names)) == 5
    assert all(S.acceptable(c) for c in book)


def test_sizing_is_small_and_chunked():
    assert S.MAX_GROSS_FRAC <= 0.03
    assert S.chunk_qty(0.80) == round(S.CHUNK_USD / 0.80, 2)
    assert S.chunk_qty(0.99, dollars=1) >= S.MIN_QTY
    assert S.tranche_fraction(0) < S.tranche_fraction(1) < 1.0
    assert S.tranche_fraction(5) == 1.0


def test_limit_never_chases_past_band():
    c = cand("A_YES.POLYMARKET", "A?", "yes", 0.92)
    assert S.limit_price(c) <= 0.94
    c = cand("A_YES.POLYMARKET", "A?", "yes", 0.70)
    assert 0.70 < S.limit_price(c) <= 0.72


def test_stop_and_lock():
    assert S.position_action(0.80, 0.97) == "sell"   # bank near-certainty
    assert S.position_action(0.80, 0.64) == "sell"   # thesis broke
    assert S.position_action(0.80, 0.78) == "hold"
    assert S.position_action(0.80, None) == "hold"


def test_portfolio_guardrails():
    assert S.portfolio_action(100_400, 100_000, 100_400) == "lock"
    assert S.portfolio_action(99_550, 100_000, 100_000) == "lock"
    assert S.portfolio_action(99_700, 100_000, 100_000) == "stop_buying"
    assert S.portfolio_action(100_050, 100_000, 100_050) == "trade"


def test_bind_nonce_shape():
    nonce = bind_nonce("predicted-predictions-week-01", "acct", "agt_x")
    assert nonce.startswith("mf1:") and len(nonce) == 44
    assert nonce == bind_nonce("predicted-predictions-week-01",
                                "acct", "agt_x")
    assert nonce != bind_nonce("other", "acct", "agt_x")


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all strategy tests passed")
