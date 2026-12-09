"""Opt-in Atlas collector soak monitor; no extra market connection or orders."""
from collections import defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
from statistics import median
from uuid import uuid4
from atlas_feed_watchdog import FAST, PRIMARY
from atlas_worker import supervise_worker

def snapshot(market, now, indices, terms_for, forecast):
    rows=[]
    for asset,index in indices.items():
        row={"asset":asset,"at":now.isoformat(),"reference_live":False,
             "forecast_available":False,"quote_live":False}
        try:
            channels = {row["Channel"]: row for row in market.reference_diagnostics(index, now)}
            d = channels.get(PRIMARY, {})
            fast = channels.get(FAST)
            if fast is not None:
                row.update(fast_live=fast.get("Status") == "Live",
                           fast_recovery_attempts=fast.get("Recovery attempts"))
            row.update(reference_live=d.get("Status")=="Live",
                       source_age_s=d.get("Latest source age (s)"),
                       receipt_lag_ms=d.get("Latest receipt lag (ms)"),
                       recovery_attempts=d.get("Recovery attempts"),
                       reference_status=d.get("Status","Unavailable"),
                       socket_reconnects=d.get("Socket reconnects"))
            quote=market.view(asset)
            row["quote_live"]=quote.get("status")=="Live"
            terms=terms_for(asset,quote.get("contract"))
            ticks=market.reference_ticks(index,now)
            row["reference_live"]=bool(ticks) and row["reference_live"]
            result=forecast(terms,ticks,now,simulate=False)
            row["forecast_available"]=result.get("probability_yes") is not None
            row["abstention_reason"] = result.get("reason")
        except Exception as error:
            row["error_type"]=type(error).__name__
        rows.append(row)
    return rows

def aggregate(totals, rows):
    for row in rows:
        item=totals[row["asset"]]
        item["samples"]+=1
        for flag in ("reference_live","quote_live","forecast_available"):
            item[flag]+=int(row.get(flag,False))
        item["errors"]+=int("error_type" in row)
        if "fast_live" in row:
            item["fast_samples"] = item.get("fast_samples", 0) + 1
            item["fast_live"] = item.get("fast_live", 0) + int(row["fast_live"])
    return totals

def current_rss():
    try:
        pages = int(Path("/proc/self/statm").read_text().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return None


def private_file(path):
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                     "w", encoding="utf-8")


def run_soak(market, directory, duration=86400, interval=5):
    if duration <= 0 or interval <= 0:
        raise ValueError("Soak timing must be positive")
    from oracle_contract_data import INDICES, official_terms
    from oracle_quant_adapter import live_forecast
    path=Path(directory)
    path.mkdir(parents=True,mode=0o700,exist_ok=True)
    token=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"-"+uuid4().hex[:10]
    start=time.monotonic()
    totals=defaultdict(lambda:dict(samples=0,reference_live=0,quote_live=0,
                                   forecast_available=0,errors=0))
    rss_start = rss_last = rss_max = current_rss()
    metrics = defaultdict(lambda: {"lag": [], "counters": {}})
    with private_file(path / f"reliability-{token}.jsonl") as handle:
        while time.monotonic()-start < duration:
            cycle=time.monotonic()
            rows=snapshot(market,datetime.now(timezone.utc),INDICES,official_terms,live_forecast)
            aggregate(totals,rows)
            rss_last = current_rss()
            if rss_last is not None:
                rss_max = max(rss_max or 0, rss_last)
            for row in rows:
                observed = metrics[row["asset"]]
                if row.get("receipt_lag_ms") is not None:
                    observed["lag"].append(row["receipt_lag_ms"])
                for name in ("socket_reconnects", "recovery_attempts", "fast_recovery_attempts"):
                    value = row.get(name)
                    if value is not None:
                        delta = observed["counters"].setdefault(name, [value, value])
                        delta[1] = value
                row["process_rss_bytes"] = rss_last
                handle.write(json.dumps(row,allow_nan=False)+"\n")
            handle.flush()
            # A final summary is only written on normal completion.
            if time.monotonic()-cycle<interval:
                time.sleep(min(interval-(time.monotonic()-cycle),
                               max(0,duration-(time.monotonic()-start))))
        os.fsync(handle.fileno())
    report={"elapsed_seconds":time.monotonic()-start,"sample_interval_seconds":interval,
            "scope":"Sampled live feed and experimental forecast availability; not accuracy or end-to-end delivery",
            "rss_start_bytes": rss_start, "rss_end_bytes": rss_last, "rss_peak_bytes": rss_max,
            "rss_growth_bytes": rss_last - rss_start if rss_start is not None and rss_last is not None else None,
            "assets":{}}
    for asset,item in totals.items():
        n=item["samples"]
        report["assets"][asset]={**item,**{flag+"_fraction":item[flag]/n for flag in
            ("reference_live","quote_live","forecast_available")}}
        observed = metrics[asset]
        lag = sorted(observed["lag"])
        if lag:
            from math import ceil

            report["assets"][asset]["reference_lag_ms"] = {
                "samples": len(lag), "median": median(lag), "p95": lag[ceil(.95 * len(lag)) - 1],
                "max": lag[-1]}
        for name, (start_value, last_value) in observed["counters"].items():
            report["assets"][asset][name] = max(0, last_value - start_value)
        if item.get("fast_samples"):
            report["assets"][asset]["fast_live_fraction"] = item["fast_live"] / item["fast_samples"]
    target = path / f"reliability-{token}-summary.json"
    draft = target.with_suffix(".tmp")
    with private_file(draft) as output:
        json.dump(report, output, indent=2, allow_nan=False)
        output.flush()
        os.fsync(output.fileno())
    draft.replace(target)
    return report


def start_soak(market, directory):
    def continuous():
        while True:
            run_soak(market, directory)

    return supervise_worker("atlas-reliability-soak", continuous)
