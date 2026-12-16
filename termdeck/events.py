"""Tiny publish/subscribe bus between background services and the UI.

Services call `bus.publish(topic, payload)` from any thread. The UI installs
a dispatcher (GLib.idle_add) so callbacks always run on the UI thread; tests
keep the default synchronous dispatcher. This module does not import GTK.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from typing import Any, Callable


class EventBus:
    def __init__(self):
        self._subs: dict[str, list[Callable[[Any], None]]] = defaultdict(list)
        self._lock = threading.Lock()
        self.dispatch: Callable[[Callable[[], Any]], Any] = lambda fn: fn()

    def subscribe(self, topic: str, callback: Callable[[Any], None]) -> Callable[[], None]:
        with self._lock:
            self._subs[topic].append(callback)

        def unsubscribe():
            with self._lock:
                if callback in self._subs[topic]:
                    self._subs[topic].remove(callback)
        return unsubscribe

    def has_subscribers(self, topic: str) -> bool:
        with self._lock:
            return bool(self._subs.get(topic))

    def publish(self, topic: str, payload: Any = None) -> None:
        with self._lock:
            callbacks = list(self._subs.get(topic, ()))
        if not callbacks:
            return

        def run():
            for cb in callbacks:
                cb(payload)
            return False
        self.dispatch(run)


def human_size(n: float, digits: int = 1) -> str:
    """1536 -> '1,5 KB' (decimal comma, binary units like GNOME's du views)."""
    units = ["B", "KB", "MB", "GB", "TB"]
    n = float(n)
    for u in units:
        if abs(n) < 1024 or u == units[-1]:
            if u == "B":
                return f"{int(n)} B"
            s = f"{n:.{digits}f}".replace(".", ",")
            return f"{s} {u}"
        n /= 1024
    return f"{n} B"


def human_duration(seconds: float) -> str:
    s = int(seconds)
    if s < 60:
        return f"{s} giây"
    if s < 3600:
        return f"{s // 60} phút"
    if s < 86400:
        return f"{s // 3600} giờ {s % 3600 // 60} phút"
    return f"{s // 86400} ngày"
