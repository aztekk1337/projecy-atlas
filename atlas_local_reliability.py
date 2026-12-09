"""No-SQL local collector launcher and independent Discord diagnostic for Atlas."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

REPO = Path(__file__).resolve().parent

def configured_env(directory, environ=None):
    env = dict(os.environ if environ is None else environ)
    if env.get("ATLAS_ORACLE_DATABASE_URL", "").strip():
        raise ValueError("Existing SQL configuration detected. Remove it explicitly before choosing JSONL.")
    path = Path(directory).expanduser().resolve()
    if path == REPO or REPO in path.parents:
        raise ValueError("Choose a private data directory outside the Git checkout.")
    for key in ("ATLAS_ORACLE_DATA_DIR", "ATLAS_ORACLE_CONTRACT_DATA_DIR", "ATLAS_DISCORD_STATE_DIR"):
        existing = env.get(key, "").strip()
        if existing and Path(existing).expanduser().resolve() != path:
            raise ValueError("Conflicting existing storage path: " + key)
        env[key] = str(path)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path) as probe:
        probe.write(b"atlas-write-test")
        probe.flush()
        os.fsync(probe.fileno())
    # This launcher is deliberately Kalshi-only.
    env.setdefault("ATLAS_RELIABILITY_SOAK", "true")
    env["ATLAS_COINBASE_AUTHORIZED"] = "false"
    env["ATLAS_LEGACY_DISCORD_ALERTS"] = "false"
    env["ATLAS_COINBASE_CONTRACT_RESEARCH"] = "false"
    return env

@contextmanager
def single_launcher(directory):
    """Prevent two copies of this launcher using the same data directory."""
    path = Path(directory) / ".atlas-local-launcher.lock"
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            if not handle.tell():
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise RuntimeError("Another Atlas launcher holds the storage lock") from None
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise RuntimeError("Another Atlas launcher holds the storage lock") from None
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

def discord_test(env=None, sender=None, validator=None):
    """Explicit one-message diagnostic. Return only sanitized status and receipt."""
    env = os.environ if env is None else env
    if sender is None or validator is None:
        from discord_delivery import post, webhook_url
        sender = post if sender is None else sender
        validator = webhook_url if validator is None else validator
    raw = env.get("ATLAS_DISCORD_WEBHOOK_URL")
    if not raw:
        return {"status": "missing webhook", "message_id": None}
    try:
        url = validator(raw)
        status, _, message = sender(url, {
            "title": "ATLAS — Discord diagnostic",
            "description": "Explicit operator test. Not a live forecast.",
            "color": 0x9B193D})
        confirmed = status == "sent" and isinstance(message, str) and message.isdigit()
        return {"status": "confirmed" if confirmed else "not confirmed",
                "message_id": message if confirmed else None}
    except Exception as error:
        return {"status": "failed: " + type(error).__name__, "message_id": None}

def supervise(env):
    # Fail before starting a retry loop if required settings are absent.
    required = ("ATLAS_KALSHI_KEY_ID", "ATLAS_KALSHI_PRIVATE_KEY")
    missing = [key for key in required if not env.get(key, "").strip()]
    if missing:
        raise ValueError("Missing settings: " + ", ".join(missing))
    for flag in ("ATLAS_KALSHI_AUTHORIZED", "ATLAS_CFBENCHMARKS_AUTHORIZED"):
        if env.get(flag, "").strip().lower() != "true":
            raise ValueError("Confirm existing data rights and set " + flag)
    delay = 2
    with single_launcher(env["ATLAS_ORACLE_DATA_DIR"]):
        while True:
            start = time.monotonic()
            process = subprocess.Popen([sys.executable, "-u", str(REPO/"oracle_collector.py")],
                                       cwd=REPO, env=env)
            try:
                code = process.wait()
            except KeyboardInterrupt:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                return 0
            if time.monotonic() - start > 300:
                delay = 2
            print(f"Atlas collector exited ({code}); restarting in {delay}s.", flush=True)
            time.sleep(delay)
            delay = min(delay * 2, 120)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-dir", default=str(Path.home()/".atlas"/"oracle-data"))
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--run", action="store_true")
    mode.add_argument("--discord-test", action="store_true")
    a = p.parse_args()
    try:
        if a.discord_test:
            result = discord_test()
            print(result)
            return 0 if result["status"] == "confirmed" else 1
        env = configured_env(a.data_dir)
        if a.check:
            print("JSONL directory writable:", env["ATLAS_ORACLE_DATA_DIR"])
            for name in ("ATLAS_KALSHI_KEY_ID", "ATLAS_KALSHI_PRIVATE_KEY",
                         "ATLAS_DISCORD_WEBHOOK_URL", "ATLAS_CFBENCHMARKS_AUTHORIZED",
                         "ATLAS_QUANT_SHADOW_AUTHORIZED", "ATLAS_QUANT_DISCORD_AUTHORIZED"):
                print(name + ": " + ("set" if env.get(name) else "missing"))
            print("Writable does not establish durable hosting, entitlement or live delivery.")
            return 0
        return supervise(env)
    except (OSError, ValueError, RuntimeError) as error:
        # Avoid printing OS/network exception strings which may include configuration.
        print("Atlas launcher error: " + (str(error) if isinstance(error, (ValueError, RuntimeError))
                                          else type(error).__name__), file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
