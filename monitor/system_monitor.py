import threading
import time
from typing import Callable

import psutil

from database.db import insert_system_events, now_iso


def collect_system_info(
    sample_interval: float = 1.0,
    timestamp_fn: Callable[[], str] = now_iso,
) -> list[tuple]:
    ts = timestamp_fn()
    procs = list(psutil.process_iter(["pid", "name", "memory_percent"]))

    for proc in procs:
        try:
            proc.cpu_percent(interval=None)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            pass

    time.sleep(max(0.0, sample_interval))

    rows: list[tuple] = []
    for proc in procs:
        try:
            info = proc.info
            cpu = proc.cpu_percent(interval=None)
            mem = info.get("memory_percent")
            rows.append(
                (
                    ts,
                    info.get("pid"),
                    info.get("name") or "unknown",
                    round(float(cpu or 0.0), 2),
                    round(float(mem or 0.0), 2),
                )
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return rows


def save_system_events(
    rows: list[tuple],
    insert_fn: Callable[[list[tuple]], None] = insert_system_events,
) -> None:
    if rows:
        insert_fn(rows)


class SystemMonitor:
    def __init__(
        self,
        interval: float = 5.0,
        cpu_sample_interval: float = 1.0,
        insert_fn: Callable[[list[tuple]], None] = insert_system_events,
        timestamp_fn: Callable[[], str] = now_iso,
    ) -> None:
        self.interval = interval
        self.cpu_sample_interval = cpu_sample_interval
        self._insert_fn = insert_fn or insert_system_events
        self._timestamp_fn = timestamp_fn

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def _sample_once(self) -> None:
        rows = collect_system_info(
            sample_interval=self.cpu_sample_interval,
            timestamp_fn=self._timestamp_fn,
        )
        save_system_events(rows, insert_fn=self._insert_fn)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            start_t = time.monotonic()
            try:
                self._sample_once()
            except Exception as exc:
                print(f"[WARN] System monitor sample error: {exc}")

            elapsed = time.monotonic() - start_t
            remaining = max(0.0, self.interval - elapsed)
            if self._stop_event.wait(timeout=remaining):
                break

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=4.0)
            self._thread = None