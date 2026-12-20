import queue
import threading
import time
from typing import Callable

from pynput import keyboard, mouse

from database.db import insert_input_events, now_iso

try:
    from AppKit import NSWorkspace
except ImportError:
    NSWorkspace = None


def get_active_pid() -> int | None:
    if NSWorkspace is None:
        return None
    try:
        active_app = NSWorkspace.sharedWorkspace().frontmostApplication()
        if active_app is not None:
            return int(active_app.processIdentifier())
    except Exception:
        pass
    return None


class InputMonitor:
    def __init__(
        self,
        insert_batch_fn: Callable[[list[tuple]], None] = insert_input_events,
        timestamp_fn: Callable[[], str] = now_iso,
        batch_size: int = 50,
        flush_interval: float = 1.0,
        move_interval: float = 0.1,
        default_hook_duration: float = 30.0,
    ) -> None:
        self._insert_batch = insert_batch_fn or insert_input_events
        self._timestamp_fn = timestamp_fn
        self.batch_size = batch_size
        self.flush_interval = flush_interval
        self.move_interval = move_interval
        self.default_hook_duration = default_hook_duration

        self._queue: queue.Queue[tuple] = queue.Queue(maxsize=20000)
        self._stop_event = threading.Event()
        self._suppress_until = 0.0
        self._hook_until = 0.0
        self._last_move_time = 0.0
        self._lock = threading.Lock()

        self._writer_thread: threading.Thread | None = None
        self._kb_listener: keyboard.Listener | None = None
        self._mouse_listener: mouse.Listener | None = None

    def suppress_events(self, duration_seconds: float = 0.5) -> None:
        with self._lock:
            self._suppress_until = max(
                self._suppress_until,
                time.monotonic() + max(0.0, duration_seconds),
            )

    def _is_suppressed(self) -> bool:
        with self._lock:
            return time.monotonic() < self._suppress_until

    def arm_keyboard_hook(self, duration_seconds: float | None = None) -> None:
        window = self.default_hook_duration if duration_seconds is None else duration_seconds
        with self._lock:
            if self._stop_event.is_set():
                return
            self._hook_until = max(
                self._hook_until,
                time.monotonic() + max(0.0, window),
            )
            if self._kb_listener is not None:
                return
            try:
                self._kb_listener = keyboard.Listener(
                    on_press=self._on_press,
                    on_release=self._on_release,
                )
                self._kb_listener.start()
                print(f"[HOOK] Keyboard listener armed for {window:.1f}s")
            except Exception as exc:
                print(f"[WARN] Failed to arm keyboard hook: {exc}")
                self._kb_listener = None

    def disarm_keyboard_hook(self) -> None:
        with self._lock:
            self._hook_until = 0.0
            if self._kb_listener is not None:
                try:
                    self._kb_listener.stop()
                except Exception:
                    pass
                self._kb_listener = None
                print("[HOOK] Keyboard listener disarmed")

    def is_keyboard_hook_armed(self) -> bool:
        with self._lock:
            return self._kb_listener is not None and time.monotonic() < self._hook_until

    def _enqueue(self, device: str, event_type: str, detail: str) -> None:
        if self._is_suppressed():
            return
        row = (
            self._timestamp_fn(),
            get_active_pid(),
            device,
            event_type,
            detail,
        )
        try:
            self._queue.put_nowait(row)
        except queue.Full:
            pass

    @staticmethod
    def _format_key(key) -> str:
        try:
            char = key.char
            if char is not None:
                return repr(char)
        except AttributeError:
            pass
        return str(key)

    def _on_press(self, key) -> None:
        if not self.is_keyboard_hook_armed():
            return
        self._enqueue("keyboard", "key_press", self._format_key(key))

    def _on_release(self, key) -> None:
        if not self.is_keyboard_hook_armed():
            return
        self._enqueue("keyboard", "key_release", self._format_key(key))

    def _on_move(self, x: float, y: float) -> None:
        now = time.monotonic()
        with self._lock:
            if now - self._last_move_time < self.move_interval:
                return
            self._last_move_time = now
        self._enqueue("mouse", "move", f"({int(x)},{int(y)})")

    def _on_click(self, x: float, y: float, button, pressed: bool) -> None:
        action = "click_press" if pressed else "click_release"
        self._enqueue("mouse", action, f"{button} @ ({int(x)},{int(y)})")

    def _on_scroll(self, x: float, y: float, dx: float, dy: float) -> None:
        self._enqueue("mouse", "scroll", f"({int(x)},{int(y)}) delta=({dx},{dy})")

    def _flush_batch(self, batch: list[tuple]) -> None:
        if not batch:
            return
        self._insert_batch(batch)

    def _writer_loop(self) -> None:
        batch: list[tuple] = []
        last_flush = time.monotonic()

        while not self._stop_event.is_set() or not self._queue.empty():
            with self._lock:
                expired = (
                    self._kb_listener is not None
                    and self._hook_until > 0.0
                    and time.monotonic() >= self._hook_until
                )
            if expired:
                self.disarm_keyboard_hook()

            try:
                batch.append(self._queue.get(timeout=0.1))
            except queue.Empty:
                pass

            now = time.monotonic()
            if len(batch) >= self.batch_size or (
                batch and now - last_flush >= self.flush_interval
            ):
                self._flush_batch(batch)
                batch.clear()
                last_flush = now

        self._flush_batch(batch)

    def start(self) -> None:
        self._stop_event.clear()
        self._writer_thread = threading.Thread(target=self._writer_loop, daemon=True)
        self._writer_thread.start()

        # Keyboard hook stays disarmed until a target domain triggers arm_keyboard_hook()
        try:
            time.sleep(0.15)
            self._mouse_listener = mouse.Listener(
                on_click=self._on_click,
                on_scroll=self._on_scroll,
                on_move=self._on_move,
            )
            self._mouse_listener.start()
        except Exception as exc:
            print(f"[WARN] Mouse listener startup issue: {exc}")

    def stop(self) -> None:
        self._stop_event.set()
        self.disarm_keyboard_hook()

        if self._mouse_listener is not None:
            try:
                self._mouse_listener.stop()
            except Exception:
                pass
            self._mouse_listener = None

        if self._writer_thread is not None:
            self._writer_thread.join(timeout=3.0)
            self._writer_thread = None