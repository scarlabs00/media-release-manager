"""Fila thread-safe de atualizações de UI (sem dependência de Tkinter/CTk)."""
from __future__ import annotations

import queue
from typing import Any, Callable

from utils.logger import get_logger

log = get_logger("ui")


class UiQueue:
    """Fila thread-safe para rodar callbacks na thread da GUI.

    A thread de trabalho só chama `post()` (queue put, seguro). O widget da UI
    drena a fila periodicamente com `after`, evitando chamar `after()`/widgets
    do Tkinter a partir de outra thread.
    """

    def __init__(self, widget: Any, *, interval_ms: int = 50) -> None:
        self._widget = widget
        self._interval_ms = interval_ms
        self._queue: queue.Queue = queue.Queue()
        self._after_id: str | None = None
        self._stopped = False
        try:
            widget.bind("<Destroy>", self._on_destroy, add="+")
        except Exception:  # noqa: BLE001 - widget de teste pode não ter bind
            pass
        self._schedule()

    def post(self, callback: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        """Enfileira `callback(*args, **kwargs)` para execução na thread da UI."""
        if not self._stopped:
            self._queue.put((callback, args, kwargs))

    def stop(self) -> None:
        self._stopped = True
        if self._after_id is not None:
            try:
                self._widget.after_cancel(self._after_id)
            except Exception:  # noqa: BLE001
                pass
            self._after_id = None

    def _schedule(self) -> None:
        if self._stopped:
            return
        try:
            self._after_id = self._widget.after(self._interval_ms, self._poll)
        except Exception:  # noqa: BLE001 - widget destruído
            self._stopped = True

    def _poll(self) -> None:
        self._after_id = None
        if self._stopped:
            return
        while True:
            try:
                callback, args, kwargs = self._queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback(*args, **kwargs)
            except Exception:  # noqa: BLE001 - não deixar um callback travar a UI
                log.exception("Falha ao executar atualização da UI")
        self._schedule()

    def _on_destroy(self, event: Any = None) -> None:
        if event is not None and getattr(event, "widget", None) is not self._widget:
            return
        self.stop()
