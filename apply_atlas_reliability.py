"""Guarded source adapter. Run in Atlas checkout after reviewing git diff."""
import argparse
import ast
from pathlib import Path
import sys

def once(source, old, new):
    if source.count(old) != 1:
        raise ValueError("Source layout changed or patch already installed: " + old.splitlines()[0])
    return source.replace(old, new, 1)

def stream_patch(text):
    text = once(text, "        self.discover = discover or",
        "        from atlas_feed_watchdog import ReferenceWatchdog\n"
        "        self.reference_watchdog = ReferenceWatchdog()\n"
        "        self.discover = discover or")
    text = once(text, "            selected = self.active()",
        "            if self.reference:\n"
        "                from atlas_feed_watchdog import resubscribe_reference\n"
        "                recovery = self.reference_watchdog.poll(self.reference)\n"
        "                if recovery:\n"
        "                    if recovery.action == 'reconnect':\n"
        "                        raise RecoverStream('Reference watchdog: ' + recovery.reason)\n"
        "                    resubscribe_reference(self.reference, recovery, send, time.time())\n"
        "            selected = self.active()")
    return once(text, "        return self.reference.diagnostics(index, now.timestamp(), self.connected, self.error)",
        "        rows = self.reference.diagnostics(index, now.timestamp(), self.connected, self.error)\n"
        "        for row in rows:\n"
        "            row.update(self.reference_watchdog.diagnostics(row['Channel']))\n"
        "        return rows")

def reference_patch(text):
    return once(text, '            if values and 0 <= now.timestamp() - values[-1]["source_ms"] / 1000 <= 3:',
        "            from atlas_feed_watchdog import ReferenceWatchdog\n"
        "            if values and ReferenceWatchdog.fresh(values[-1], now.timestamp()):")

def discord_patch(text):
    return once(text, "                self.publish_contracts()",
        "                from atlas_feed_watchdog import queue_runtime_health\n"
        "                queue_runtime_health(self, now)\n"
        "                self.outbox.flush(limit=1)\n"
        "                self.publish_contracts()")

def collector_patch(text):
    return once(text, "        start_contract_worker(kalshi, root, get, feed)",
        "        start_contract_worker(kalshi, root, get, feed)\n"
        "        if kalshi and root and str(get('ATLAS_RELIABILITY_SOAK', '')).strip().lower() == 'true':\n"
        "            from atlas_reliability_soak import start_soak\n"
        "            start_soak(kalshi, root)")

def changes(repo, bundle):
    # Refuse to modify a directory that does not resemble the audited Atlas checkout.
    for name in ("oracle_reference.py", "market_streams.py", "oracle_collector.py", "oracle_contract_service.py", "app.py"):
        if not (repo/name).is_file():
            raise ValueError("Not an Atlas checkout: missing " + name)
    result = {}
    for name, fn in (("market_streams.py", stream_patch), ("oracle_reference.py", reference_patch), ("atlas_discord.py", discord_patch), ("oracle_collector.py", collector_patch)):
        path = repo/name
        result[path] = fn(path.read_text(encoding="utf-8"))
    for name in ("atlas_feed_watchdog.py", "atlas_local_reliability.py", "test_atlas_feed_watchdog.py", "apply_atlas_reliability.py", "atlas_reliability_soak.py"):
        path = repo/name
        if path.exists():
            raise ValueError("Existing file would be overwritten: " + name)
        result[path] = (bundle/name).read_text(encoding="utf-8")
    for path, content in result.items():
        ast.parse(content, filename=str(path))
    return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--apply", action="store_true", help="Write changes after all checks pass")
    args = parser.parse_args()
    try:
        result = changes(args.repo.resolve(), Path(__file__).resolve().parent)
        for path in result:
            print(("Writing " if args.apply else "Would modify ") + str(path))
        if args.apply:
            for path, content in result.items():
                path.write_text(content, encoding="utf-8")
        else:
            print("Dry run only; use --apply after reviewing current branch.")
    except (OSError, ValueError, SyntaxError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
