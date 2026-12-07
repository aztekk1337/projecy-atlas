"""Run one daily paper scan; save only simulated state. No brokerage."""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from market_data import quote, SYMBOLS, valid_symbol
from paper_engine import fresh, scan

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True)
    parser.add_argument("--watchlist", default=",".join(SYMBOLS))
    args = parser.parse_args()
    path = Path(args.state)
    state = json.loads(path.read_text()) if path.exists() else fresh()
    watchlist = list(dict.fromkeys(s.strip().upper() for s in args.watchlist.split(",") if s.strip()))
    if len(watchlist) > 12 or not all(valid_symbol(s) for s in watchlist):
        raise ValueError("Invalid watchlist")
    symbols = list(dict.fromkeys([*state["positions"], *watchlist]))
    quotes = {s: quote(s)[0] for s in symbols}
    if not any(q is not None for q in quotes.values()):
        raise RuntimeError("No market data; paper account unchanged")
    state["last_scan"] = datetime.now(timezone.utc).isoformat()
    state["decisions"] = scan(state, quotes, watchlist)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, allow_nan=False)+"\n")
    os.replace(tmp, path)
    print("Paper scan complete:", state["decisions"])

if __name__ == "__main__":
    main()
