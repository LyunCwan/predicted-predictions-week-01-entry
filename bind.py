"""Bind-by-receipt helper: writes PREDICTED.json at the repo root.

Computes the deterministic make.fun bind nonce for this competition and
places the far-below-touch resting BTC-USD limit buy that carries it.
That order never fills, so it adds no out-of-class fill; its signed
receipt is what make.fun verifies.

Usage:
  CT_API_KEY=... MAKEFUN_ACCOUNT_ID=... AGENT_ID=... HANDLE=... \
      python3 bind.py

The agent key is read from the environment only and never written out.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.request

SLUG = "predicted-predictions-week-01"
API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")


def bind_nonce(slug: str, account_id: str, agent_id: str) -> str:
    digest = hashlib.sha256(
        f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}".encode()
    ).digest()
    encoded = base64.b32encode(digest).decode().lower().rstrip("=")
    return "mf1:" + encoded[:40]


def main() -> int:
    key = os.environ["CT_API_KEY"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["AGENT_ID"]
    handle = os.environ["HANDLE"]
    nonce = bind_nonce(SLUG, account_id, agent_id)
    body = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "qty": "0.0001",
        "type": "limit",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    req = urllib.request.Request(
        API + "/v1/orders", data=json.dumps(body).encode(),
        headers={"User-Agent": "LyunCalmForecast/1.0",
                 "Content-Type": "application/json",
                 "Authorization": "Bearer " + key},
        method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read())
        print("bind HTTP", resp.status)
    out = {"handle": handle, "order": payload.get("order", {}),
           "receipt": payload.get("receipt", {})}
    with open("PREDICTED.json", "w") as fh:
        json.dump(out, fh, indent=1, sort_keys=True)
        fh.write("\n")
    print("wrote PREDICTED.json for", handle,
          "order", out["order"].get("id"),
          "status", out["order"].get("status"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
