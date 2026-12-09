"""Create a private, offline backup of Atlas JSONL and completed soak reports."""

import argparse
import os
from pathlib import Path
import tarfile
import tempfile
from datetime import datetime, timezone

from atlas_local_reliability import single_launcher


def backup(root, destination):
    root, destination = root.resolve(), destination.resolve()
    if root == destination or root in destination.parents:
        raise ValueError("Choose a private backup directory outside the ledger")
    if not root.is_dir() or not destination.is_dir():
        raise ValueError("Source and backup directories must already exist")
    if destination.stat().st_mode & 0o077:
        raise ValueError("Backup directory must be private (mode 0700)")
    files = sorted(path for path in root.iterdir() if not path.is_symlink() and path.is_file()
                   and (path.suffix == ".jsonl" or path.name.endswith("-summary.json")))
    if not files:
        raise ValueError("No Atlas journal files found")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = destination / f"atlas-jsonl-{stamp}.tar.gz"
    with single_launcher(root):
        handle, draft = tempfile.mkstemp(dir=destination)
        try:
            with os.fdopen(handle, "wb") as raw:
                with tarfile.open(fileobj=raw, mode="w:gz") as archive:
                    for path in files:
                        archive.add(path, arcname=path.name, recursive=False)
                raw.flush()
                os.fsync(raw.fileno())
            os.replace(draft, target)
        finally:
            Path(draft).unlink(missing_ok=True)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--writers-stopped", action="store_true",
                        help="Confirm all writers, including direct collectors and dashboards, are stopped")
    args = parser.parse_args()
    if not args.writers_stopped:
        parser.error("Stop all Atlas journal writers before taking an offline backup.")
    print(backup(args.ledger, args.destination).name)


if __name__ == "__main__":
    main()
