"""Live bot for Lyun Calm Forecast (predicted-predictions-week-01).

Runs on the entrant's own machine, outside the make.fun sandbox.  It trades
only prediction contracts on predicted.gg, tags every race order
``mf1.<commit8>.<n>``, and takes its prices from Polymarket's public API
(predicted.gg serves no quotes; the venue fills against its own book).

Environment:
  CT_API_KEY      predicted.gg agent key (never committed)
  RACE_COMMIT8    first 8 hex chars of the submitted commit
  STATE_FILE      JSON state path (sequence, peak equity, lock flag)
  PREDICTED_API_URL  override, default https://api.predicted.gg

One ``tick()`` is safe to call repeatedly: order ids are monotonic and
persisted, sizing is computed from live positions, and every decision
comes from the pure functions in strategy.py.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import strategy as S

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
GAMMA = "https://gamma-api.polymarket.com"
START_EQUITY = 100_000.0
RACE_START = datetime(2026, 12, 26, 23, 47, tzinfo=timezone.utc)


def _http(method: str, url: str, key: str | None = None,
          body: dict | None = None, timeout: int = 30):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"User-Agent": "LyunCalmForecast/1.0",
               "Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    # Prefer requests/urllib3 when present: the venue truncates large
    # instrument pages mid-read for plain urllib on this connection,
    # while urllib3 receives them whole.  Stdlib urllib stays as the
    # fallback so the bot still runs with no third-party packages.
    try:
        import requests
    except ImportError:
        requests = None
    if requests is not None:
        last = None
        for attempt in range(4):
            try:
                resp = requests.request(method, url, data=data,
                                        headers=headers, timeout=timeout)
                try:
                    payload = resp.json() if resp.content else {}
                except ValueError:
                    payload = {"raw": resp.text[:200]}
                if resp.status_code in (429, 503) and attempt < 3:
                    wait = int(resp.headers.get("Retry-After", "5") or 5)
                    time.sleep(min(wait, 30))
                    last = (resp.status_code, payload)
                    continue
                return resp.status_code, payload
            except Exception as exc:
                last = (0, {"error": f"{type(exc).__name__}: {exc}"})
                time.sleep(2 * (attempt + 1))
        return last
    last = None
    for attempt in range(4):
        # A fresh request per attempt: reusing one after a truncated read
        # (IncompleteRead on large instrument pages) never recovers.
        req = urllib.request.Request(url, data=data, headers=headers,
                                     method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                return resp.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                payload = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                payload = {"raw": raw[:200].decode("utf-8", "replace")}
            if exc.code in (429, 503) and attempt < 2:
                wait = int(exc.headers.get("Retry-After", "5") or 5)
                time.sleep(min(wait, 30))
                last = (exc.code, payload)
                continue
            return exc.code, payload
        except Exception as exc:  # connection reset etc: retry, then report
            last = (0, {"error": f"{type(exc).__name__}: {exc}"})
            time.sleep(2 * (attempt + 1))
    return last


class Bot:
    def __init__(self, key: str, commit8: str, state_file: str,
                 log=print):
        self.key = key
        self.commit8 = commit8
        self.state_file = state_file
        self.log = log
        self.state = self._load_state()

    # -- state -------------------------------------------------------------
    def _load_state(self) -> dict:
        try:
            with open(self.state_file) as fh:
                state = json.load(fh)
        except (OSError, json.JSONDecodeError):
            state = {}
        state.setdefault("seq", 0)
        state.setdefault("peak_equity", START_EQUITY)
        state.setdefault("locked", False)
        state.setdefault("entries", {})   # symbol -> entry price
        state.setdefault("sold", [])
        return state

    def _save_state(self) -> None:
        tmp = self.state_file + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.state, fh, indent=1, sort_keys=True)
        os.replace(tmp, self.state_file)

    def _next_id(self) -> str:
        self.state["seq"] += 1
        self._save_state()
        return f"mf1.{self.commit8}.{self.state['seq']}"

    # -- predicted.gg reads --------------------------------------------------
    def account(self) -> dict:
        _, payload = _http("GET", API + "/v1/account", self.key)
        return payload

    def positions(self) -> list[dict]:
        _, payload = _http("GET", API + "/v1/positions", self.key)
        if isinstance(payload, dict):
            return payload.get("items") or payload.get("positions") or []
        return payload or []

    def instruments(self) -> list[dict]:
        items, cursor = [], None
        for _ in range(20):
            # Small pages: a 200-instrument page truncates mid-read on
            # this connection; 40 at a time arrives whole.
            query = "asset_class=prediction&resolution_status=open&limit=40"
            if cursor:
                query += "&cursor=" + urllib.parse.quote(cursor)
            status, payload = _http("GET", API + "/v1/instruments?" + query,
                                    self.key)
            if status != 200:
                self.log(f"instruments HTTP {status}: {payload}")
                break
            items.extend(payload.get("items", []))
            if not payload.get("has_more"):
                break
            cursor = payload.get("next_cursor")
        return [i for i in items
                if i.get("asset_class") == "prediction" and i.get("tradable")]

    def open_buy_symbols(self) -> set[str]:
        """Symbols with a resting buy order: never stack a second chunk on
        top of one that has not filled yet, or both could fill at once
        and blow through the per-market cap."""
        _, payload = _http("GET", API + "/v1/orders?status=open&limit=200",
                           self.key)
        orders = payload.get("items", []) if isinstance(payload, dict) else []
        return {o["symbol"] for o in orders
                if o.get("side") == "buy"
                and o.get("asset_class") == "prediction"}

    # -- public prices -------------------------------------------------------
    def gamma_market(self, question: str) -> dict | None:
        url = (GAMMA + "/public-search?q=" + urllib.parse.quote(question)
               + "&limit_per_type=3")
        status, payload = _http("GET", url)
        if status != 200:
            return None
        for event in payload.get("events", []):
            for market in event.get("markets", []):
                if market.get("question") == question:
                    return market
        return None

    def candidates(self, instruments: list[dict]) -> list[S.Candidate]:
        """Price every open market's favourite side from the public feed."""
        by_name: dict[str, dict[str, dict]] = {}
        for inst in instruments:
            side = (inst.get("outcome_side") or "").lower()
            if side in ("yes", "no"):
                by_name.setdefault(inst["name"], {})[side] = inst
        out: list[S.Candidate] = []
        for name, sides in by_name.items():
            market = self.gamma_market(name)
            if not market:
                continue
            prices = market.get("outcomePrices")
            if isinstance(prices, str):
                try:
                    prices = json.loads(prices)
                except json.JSONDecodeError:
                    continue
            if not prices or len(prices) < 2:
                continue
            yes_price = float(prices[0])
            side = "yes" if yes_price >= 0.5 else "no"
            inst = sides.get(side)
            if not inst:
                continue
            end = None
            if market.get("endDate"):
                try:
                    end = datetime.fromisoformat(
                        market["endDate"].replace("Z", "+00:00"))
                except ValueError:
                    end = None
            out.append(S.Candidate(
                symbol=inst["symbol"], name=name, side=side,
                price=yes_price if side == "yes" else float(prices[1]),
                liquidity=float(market.get("liquidity") or 0),
                volume_24h=float(market.get("volume24hr") or 0),
                spread=float(market.get("spread") or 0.01),
                end=end,
                price_increment=float(inst.get("price_increment") or 0.001),
            ))
        return out

    # -- orders ----------------------------------------------------------------
    def place(self, symbol: str, side: str, qty: float,
              limit: float | None = None) -> dict:
        body = {
            "client_order_id": self._next_id(),
            "symbol": symbol,
            "asset_class": "prediction",
            "side": side,
            "qty": f"{qty:.2f}",
            "type": "limit" if limit else "market",
            "time_in_force": "gtc" if limit else "day",
        }
        if limit:
            body["limit_price"] = f"{limit:.6f}".rstrip("0").rstrip(".")
        status, payload = _http("POST", API + "/v1/orders", self.key, body)
        order = payload.get("order", {}) if isinstance(payload, dict) else {}
        self.log(f"order {body['client_order_id']} {side} {qty} {symbol} "
                 f"limit={limit} -> HTTP {status} "
                 f"status={order.get('status')} filled={order.get('filled_qty')} "
                 f"avg={order.get('avg_fill_price')} "
                 f"{'' if status < 300 else payload}")
        return {"http": status, "order": order, "payload": payload,
                "client_order_id": body["client_order_id"]}

    def sell_position(self, pos: dict, reason: str) -> dict:
        qty = abs(float(pos.get("qty") or 0))
        self.log(f"sell {pos['symbol']} qty={qty} ({reason})")
        result = self.place(pos["symbol"], "sell", qty)
        if result["http"] < 300:
            self.state["sold"].append(pos["symbol"])
            self.state["entries"].pop(pos["symbol"], None)
            self._save_state()
        return result

    # -- one tick ---------------------------------------------------------------
    def tick(self, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        account = self.account()
        equity = float(account.get("equity") or START_EQUITY)
        self.state["peak_equity"] = max(self.state["peak_equity"], equity)
        positions = [p for p in self.positions()
                     if p.get("asset_class") == "prediction"
                     and abs(float(p.get("qty") or 0)) > 0]
        held_cost = {p["symbol"]: abs(float(p.get("cost_basis") or 0))
                     for p in positions}
        gross = sum(held_cost.values())
        action = S.portfolio_action(equity, START_EQUITY,
                                    self.state["peak_equity"])
        if self.state["locked"]:
            action = "lock"
        self.log(f"tick {now.isoformat()} equity={equity:.2f} "
                 f"positions={len(positions)} gross={gross:.2f} "
                 f"action={action} seq={self.state['seq']}")

        # 1) Mechanical exits first: stop, profit lock, portfolio lock.
        sold = 0
        for pos in positions:
            mark = pos.get("mark_price")
            mark = float(mark) if mark is not None else None
            entry = self.state["entries"].get(pos["symbol"],
                                              float(pos.get("avg_cost") or 0))
            if action == "lock" or S.position_action(entry, mark) == "sell":
                self.sell_position(
                    pos, "portfolio lock" if action == "lock"
                    else f"mark {mark} vs entry {entry}")
                sold += 1
                time.sleep(2)
        if action == "lock":
            self.state["locked"] = True
            self._save_state()
            return {"equity": equity, "action": action, "sold": sold,
                    "bought": 0}
        if action == "stop_buying" or now >= S.RACE_END:
            return {"equity": equity, "action": action, "sold": sold,
                    "bought": 0}

        # 2) Deploy the next tranche of the diversified favourite book.
        day_index = max(0, (now.date() - RACE_START.date()).days)
        budget = equity * S.MAX_GROSS_FRAC * S.tranche_fraction(day_index)
        if gross >= budget:
            return {"equity": equity, "action": action, "sold": sold,
                    "bought": 0, "note": "tranche budget deployed"}
        candidates = self.candidates(self.instruments())
        book = S.select(candidates, equity, held_cost)
        self.log("book: " + ", ".join(
            f"{c.symbol}@{c.price:.3f}" for c in book))
        market_cap = equity * S.MAX_MARKET_FRAC
        resting = self.open_buy_symbols()
        bought = 0
        for cand in book:
            if gross >= budget:
                break
            if cand.symbol in resting:
                continue
            already = held_cost.get(cand.symbol, 0.0)
            room = min(market_cap - already, budget - gross, S.CHUNK_USD)
            if room < 20:
                continue
            qty = S.chunk_qty(cand.price, room)
            result = self.place(cand.symbol, "buy", qty,
                                limit=S.limit_price(cand))
            order = result["order"]
            filled = float(order.get("filled_qty") or 0)
            if filled > 0:
                avg = float(order.get("avg_fill_price") or cand.price)
                prev = self.state["entries"].get(cand.symbol)
                self.state["entries"][cand.symbol] = (
                    avg if prev is None else (prev + avg) / 2)
                self._save_state()
                gross += filled * avg
                bought += 1
            time.sleep(3)  # stay clear of the per-minute volume cap
        return {"equity": equity, "action": action, "sold": sold,
                "bought": bought, "gross": gross}
