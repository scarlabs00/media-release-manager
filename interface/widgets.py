"""Widgets e helpers visuais reutilizáveis."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Sequence

import customtkinter as ctk

from interface.ui_queue import UiQueue  # noqa: F401 - reexportado para as páginas

BG = "#1a1a1e"
BG_CARD = "#232327"
FG = "#e8e8ea"
FG_MUTED = "#9a9aa2"
ACCENT = "#4f8cff"
WARN = "#e0a800"
ERROR = "#e5484d"
OK = "#2f9e44"


def setup_tree_style(style: ttk.Style | None = None) -> ttk.Style:
    style = style or ttk.Style()
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure(
        "Dark.Treeview",
        background=BG_CARD, foreground=FG, fieldbackground=BG_CARD,
        bordercolor=BG_CARD, borderwidth=0, rowheight=26, font=("Segoe UI", 10),
    )
    style.configure(
        "Dark.Treeview.Heading",
        background=BG, foreground=FG_MUTED, relief="flat", font=("Segoe UI", 10, "bold"),
    )
    style.map(
        "Dark.Treeview",
        background=[("selected", ACCENT)],
        foreground=[("selected", "#ffffff")],
    )
    style.map("Dark.Treeview.Heading", background=[("active", BG)])
    return style


class DataTable(ctk.CTkFrame):
    """Tabela com scroll vertical baseada em ttk.Treeview."""

    def __init__(self, master: Any, columns: Sequence[str], labels: Sequence[str] | None = None,
                 widths: Sequence[int] | None = None, height: int = 12) -> None:
        super().__init__(master, fg_color=BG_CARD, corner_radius=8)
        setup_tree_style()
        self.columns = list(columns)
        labels = list(labels or columns)
        widths = list(widths or [140] * len(columns))

        container = tk.Frame(self, bg=BG_CARD)
        container.pack(fill="both", expand=True, padx=8, pady=8)

        self.tree = ttk.Treeview(
            container, columns=self.columns, show="headings", style="Dark.Treeview", height=height
        )
        for col, label, width in zip(self.columns, labels, widths):
            self.tree.heading(col, text=label, anchor="w")
            self.tree.column(col, width=width, minwidth=width, anchor="w", stretch=True)

        yscroll = ttk.Scrollbar(container, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        yscroll.pack(side="right", fill="y")

        self.tree.tag_configure("ok", foreground=OK)
        self.tree.tag_configure("warn", foreground=WARN)
        self.tree.tag_configure("error", foreground=ERROR)
        self.tree.tag_configure("muted", foreground=FG_MUTED)

    def clear(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)

    def set_rows(self, rows: Sequence[Sequence[Any]], tags: Sequence[str] | None = None) -> None:
        self.clear()
        for idx, row in enumerate(rows):
            tag = tags[idx] if tags and idx < len(tags) else ""
            self.tree.insert("", "end", values=list(row), tags=(tag,) if tag else ())

    def selected_values(self) -> tuple[Any, ...] | None:
        sel = self.tree.selection()
        if not sel:
            return None
        return tuple(self.tree.item(sel[0], "values"))


class LogBox(ctk.CTkTextbox):
    def __init__(self, master: Any, height: int = 140) -> None:
        super().__init__(master, height=height, fg_color=BG, text_color=FG,
                         font=("Consolas", 10), corner_radius=8, wrap="word")
        self.configure(state="disabled")

    def log(self, message: str, level: str = "info") -> None:
        self.configure(state="normal")
        self.insert("end", f"{message}\n")
        self.see("end")
        self.configure(state="disabled")

    def clear(self) -> None:
        """Apaga o conteúdo do log (usado ao trocar de pasta/temporada)."""
        self.configure(state="normal")
        self.delete("1.0", "end")
        self.configure(state="disabled")


class RangeSlider(ctk.CTkFrame):
    """Slider de duas pontas (intervalo) em porcentagem, com valores 0..100."""

    def __init__(self, master: Any, *, values: tuple[float, float] = (10.0, 90.0),
                 minimum: float = 0.0, maximum: float = 100.0, width: int = 460,
                 command: Any = None) -> None:
        super().__init__(master, fg_color=BG_CARD, corner_radius=0)
        self.minimum = float(minimum)
        self.maximum = float(maximum)
        self._lo, self._hi = self._clamp_pair(*values)
        self._command = command
        self._width = max(200, int(width))
        self._pad = 16
        self._dragging: str | None = None
        self.canvas = tk.Canvas(self, height=46, width=self._width, bg=BG_CARD,
                                highlightthickness=0, bd=0)
        self.canvas.pack(fill="x", expand=True)
        self.canvas.bind("<Configure>", self._on_configure)
        self.canvas.bind("<Button-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self._redraw()

    # -------------------------------------------------- valores
    def _clamp(self, value: float) -> float:
        return max(self.minimum, min(self.maximum, float(value)))

    def _clamp_pair(self, lo: float, hi: float) -> tuple[float, float]:
        lo = self._clamp(lo)
        hi = self._clamp(hi)
        if hi < lo:
            lo, hi = hi, lo
        return round(lo, 1), round(hi, 1)

    def get(self) -> tuple[float, float]:
        return self._lo, self._hi

    def set(self, lo: float, hi: float) -> None:
        self._lo, self._hi = self._clamp_pair(lo, hi)
        self._redraw()

    # -------------------------------------------------- geometria
    def _value_to_x(self, value: float) -> float:
        w = max(1, self._width - 2 * self._pad)
        frac = (value - self.minimum) / max(1e-9, self.maximum - self.minimum)
        return self._pad + frac * w

    def _x_to_value(self, x: float) -> float:
        w = max(1, self._width - 2 * self._pad)
        frac = (x - self._pad) / w
        return self._clamp(self.minimum + max(0.0, min(1.0, frac)) * (self.maximum - self.minimum))

    def _on_configure(self, event: Any) -> None:
        self._width = max(200, int(event.width))
        self._redraw()

    def _redraw(self) -> None:
        c = self.canvas
        c.delete("all")
        y = 30
        w = max(1, self._width - 2 * self._pad)
        x_lo = self._value_to_x(self._lo)
        x_hi = self._value_to_x(self._hi)
        x0 = self._pad
        x1 = self._pad + w
        c.create_line(x0, y, x1, y, fill="#3a3a42", width=6, capstyle="round")
        c.create_line(x_lo, y, x_hi, y, fill=ACCENT, width=6, capstyle="round")
        for x, active in ((x_lo, self._dragging == "lo"), (x_hi, self._dragging == "hi")):
            r = 9 if active else 8
            c.create_oval(x - r, y - r, x + r, y + r,
                          fill=ACCENT if active else "#c8c8d0",
                          outline=BG_CARD, width=2)
        c.create_text(x_lo, 10, text=f"{self._lo:.0f}%", fill=FG_MUTED, font=("Segoe UI", 9))
        c.create_text(x_hi, 10, text=f"{self._hi:.0f}%", fill=FG_MUTED, font=("Segoe UI", 9))

    # -------------------------------------------------- interação
    def _on_press(self, event: Any) -> None:
        x = event.x
        d_lo = abs(x - self._value_to_x(self._lo))
        d_hi = abs(x - self._value_to_x(self._hi))
        self._dragging = "lo" if d_lo <= d_hi else "hi"
        self._move_to(x)

    def _on_drag(self, event: Any) -> None:
        if self._dragging:
            self._move_to(event.x)

    def _on_release(self, _event: Any) -> None:
        self._dragging = None
        self._redraw()

    def _move_to(self, x: float) -> None:
        value = round(self._x_to_value(x) * 10) / 10.0
        if self._dragging == "lo":
            self._lo = min(value, self._hi)
        else:
            self._hi = max(value, self._lo)
        self._redraw()
        if self._command:
            self._command(self._lo, self._hi)
