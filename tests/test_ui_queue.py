"""Testes da fila thread-safe de atualizações de UI."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from interface.ui_queue import UiQueue  # noqa: E402


class FakeWidget:
    def __init__(self) -> None:
        self.scheduled: list[tuple[int, object]] = []
        self.cancelled: list[str] = []
        self.bindings: list[tuple[str, object]] = []
        self._seq = 0

    def after(self, ms: int, callback):
        self._seq += 1
        after_id = f"id{self._seq}"
        self.scheduled.append((ms, callback))
        return after_id

    def after_cancel(self, after_id: str) -> None:
        self.cancelled.append(after_id)

    def bind(self, event: str, callback, add=None) -> None:
        self.bindings.append((event, callback))

    def run_last(self) -> None:
        _ms, callback = self.scheduled[-1]
        callback()


class TestUiQueue(unittest.TestCase):
    def test_post_runs_in_order_on_poll(self) -> None:
        widget = FakeWidget()
        ui = UiQueue(widget, interval_ms=10)
        seen: list[str] = []
        ui.post(seen.append, "a")
        ui.post(seen.append, "b")
        self.assertEqual(seen, [])
        widget.run_last()
        self.assertEqual(seen, ["a", "b"])
        self.assertEqual(widget.scheduled[-1][0], 10)  # reagendou o polling

    def test_callback_error_does_not_block_next(self) -> None:
        widget = FakeWidget()
        ui = UiQueue(widget)
        seen: list[str] = []

        def boom() -> None:
            raise RuntimeError("falha")

        ui.post(boom)
        ui.post(seen.append, "depois")
        widget.run_last()
        self.assertEqual(seen, ["depois"])

    def test_stop_cancels_and_ignores_posts(self) -> None:
        widget = FakeWidget()
        ui = UiQueue(widget)
        seen: list[str] = []
        ui.stop()
        self.assertEqual(widget.cancelled, ["id1"])
        ui.post(seen.append, "x")
        widget.run_last()
        self.assertEqual(seen, [])

    def test_destroy_of_other_widget_does_not_stop(self) -> None:
        widget = FakeWidget()
        ui = UiQueue(widget)
        seen: list[str] = []
        _event, callback = widget.bindings[-1]

        class Event:
            pass

        event = Event()
        event.widget = object()
        callback(event)
        ui.post(seen.append, "ok")
        widget.run_last()
        self.assertEqual(seen, ["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
