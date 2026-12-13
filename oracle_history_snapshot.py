"""Read-only JSONL history bridge for the private Streamlit backend."""

import argparse
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from discord_delivery import NoRedirect
from oracle_contract_service import ContractArchive, archive_path
from oracle_feed import ASSETS
from oracle_jsonl import utc, utc_now
from oracle_quant_capture import QuantArchive

MAX_BYTES = 2_000_000
LIMIT = 1000
FIELDS = ("id", "asset", "ticker", "as_of", "close", "probability_yes", "model_version",
          "checkpoint", "target", "source", "index", "market_midpoint", "reference_price")


def snapshot(root, asset):
    storage = ContractArchive(root)
    outcomes = storage.settled()
    models = {"research": QuantArchive(root).forecasts, "validated": storage.forecasts}
    result = {}
    for name, journal in models.items():
        rows = sorted((row for row in journal.values() if row["asset"] == asset),
                      key=lambda row: utc(row["as_of"]))[-LIMIT:]
        finals = {}
        for row in rows:
            if final := outcomes.get(row["ticker"]):
                finals[row["ticker"]] = {key: final[key] for key in ("result", "settlement_index", "settled_at")}
        result[name] = {"rows": [{key: row[key] for key in FIELDS if key in row} for row in rows],
                        "outcomes": finals}
    now = utc_now()
    return {"asset": asset, "generated_at": now, "limit": LIMIT, "models": result,
            "btc_picks": storage.btc_picks.history(outcomes, now) if asset == "BTC" else [],
            "confirmed_calls": storage.confirmed_calls.history(outcomes, now) if asset == "BTC" else []}


def read_snapshot(base, token, asset, opener=None):
    parts = urlsplit(base)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query
            or parts.fragment or asset not in ASSETS or not token or len(token) < 32):
        raise ValueError("Invalid history endpoint or access token")
    opener = opener or build_opener(NoRedirect())
    request = Request(base.rstrip("/") + "/" + asset, headers={
        "Authorization": "Bearer " + token, "Accept": "application/json"})
    with opener.open(request, timeout=4) as response:
        body = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("History snapshot exceeds size limit")
    data = json.loads(body)
    if not isinstance(data, dict) or data.get("asset") != asset:
        raise ValueError("History snapshot asset does not match")
    age = (utc_now() - utc(data["generated_at"])).total_seconds()
    if not -30 <= age <= 180:
        raise ValueError("History snapshot timestamp is stale")
    for name in ("research", "validated"):
        sample = data["models"][name]
        if (not isinstance(sample["rows"], list) or len(sample["rows"]) > LIMIT
                or not isinstance(sample["outcomes"], dict)):
            raise ValueError("History snapshot format is invalid")
    return data


def make_handler(root, token):
    secret = ("Bearer " + token).encode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return  # Avoid exposing request metadata in proxy or application logs.

        def do_GET(self):
            if not compare_digest(self.headers.get("Authorization", "").encode(), secret):
                self.send_error(401)
                return
            asset = self.path.removeprefix("/oracle-history/")
            if self.path != f"/oracle-history/{asset}" or asset not in ASSETS:
                self.send_error(404)
                return
            try:
                data = json.dumps(snapshot(root, asset), default=lambda item: item.isoformat(),
                                  allow_nan=False).encode()
                if len(data) > MAX_BYTES:
                    raise ValueError
            except (OSError, ValueError, KeyError):
                self.send_error(503, "History unavailable")
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8764)
    args = parser.parse_args()
    root, token = archive_path(), os.environ.get("ATLAS_ORACLE_HISTORY_TOKEN", "")
    if not root or len(token) < 32:
        parser.error("Configure the collector data directory and a random history token of at least 32 characters.")
    with HTTPServer(("127.0.0.1", args.port), make_handler(root, token)) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
