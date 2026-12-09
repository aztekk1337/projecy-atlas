"""Recover Atlas daemon workers after unexpected termination."""

from threading import Event, Thread
import time


def supervise_worker(name, run, stop=None):
    stop = stop if stop is not None else Event()

    def supervise():
        delay = 2
        while not stop.is_set():
            started = time.monotonic()
            try:
                run()
                if not stop.is_set():
                    print(f"{name} exited unexpectedly", flush=True)
            except Exception as error:
                print(f"{name} stopped: {type(error).__name__}", flush=True)
            if time.monotonic() - started > 300:
                delay = 2
            stop.wait(delay)
            delay = min(delay * 2, 60)

    worker = Thread(target=supervise, name=name, daemon=True)
    worker.start()
    return worker
