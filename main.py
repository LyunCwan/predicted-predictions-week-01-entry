"""Sandbox entrypoint: copy PREDICTED.json to /output/PREDICTED.json.

Nothing else written here is scored, and the sandbox has no network and
no secrets, so this file deliberately does nothing but the copy.  The
live trading bot (bot.py) runs on the entrant's own machine.
"""

from __future__ import annotations

import os
import shutil


def main() -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = ["/bot/PREDICTED.json",
                  os.path.join(here, "PREDICTED.json"),
                  "PREDICTED.json"]
    source = next((p for p in candidates if os.path.exists(p)), None)
    if source is None:
        raise FileNotFoundError("PREDICTED.json not found beside main.py")
    os.makedirs("/output", exist_ok=True)
    # Copy via a temp file + atomic rename so a scorer reading
    # /output mid-copy never sees a torn bind receipt.
    tmp = "/output/PREDICTED.json.tmp"
    shutil.copyfile(source, tmp)
    os.replace(tmp, "/output/PREDICTED.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
