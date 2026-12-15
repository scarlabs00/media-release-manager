"""Página de histórico: consulta e exportação de relatórios."""
from __future__ import annotations

from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.report_generator import export_report
from interface.widgets import ACCENT, BG, BG_CARD, FG, FG_MUTED, DataTable


class HistoryPage(ctk.CTkFrame):
    def __init__(self, master: ctk.CTkFrame, app) -> None:
        super().__init__(master, fg_color=BG, corner_radius=0)
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(self, text="Histórico de operações", font=("Segoe UI", 22, "bold"),
                     text_color=FG).grid(row=0, column=0, padx=24, pady=(20, 8), sticky="w")

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, padx=24, pady=(0, 8), sticky="ew")
        ctk.CTkButton(bar, text="Atualizar", width=110, command=self.on_show).grid(row=0, column=0, padx=(0, 8))
        for fmt in ("txt", "csv", "json"):
            ctk.CTkButton(bar, text=f"Exportar {fmt.upper()}", width=120, fg_color="transparent",
                          border_width=1, border_color="#3a3a42",
                          command=lambda f=fmt: self.export(f)).grid(row=0, column=1 + ["txt", "csv", "json"].index(fmt),
                                                                    padx=8)
        self.count_label = ctk.CTkLabel(bar, text="", text_color=FG_MUTED)
        self.count_label.grid(row=0, column=4, padx=12)

        table_frame = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        table_frame.grid(row=2, column=0, padx=24, pady=8, sticky="nsew")
        table_frame.grid_rowconfigure(0, weight=1)
        table_frame.grid_columnconfigure(0, weight=1)
        self.table = DataTable(
            table_frame,
            columns=("id", "date", "action", "status", "series", "season", "eps", "folder"),
            labels=("ID", "Data", "Ação", "Status", "Série", "Temp.", "Eps", "Pasta"),
            widths=(50, 150, 90, 80, 150, 60, 60, 420), height=18,
        )
        self.table.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        self._rows: list[dict] = []

    def on_show(self) -> None:
        self._rows = self.app.db.list_history(limit=200)
        rows, tags = [], []
        for r in self._rows:
            rows.append((r["id"], r["created_at"], r["action"], r["status"], r["series"] or "—",
                         r["season"] or "—", r["episode_count"], r["folder"] or "—"))
            tags.append("ok" if r["status"] == "ok" else "warn")
        self.table.set_rows(rows, tags)
        self.count_label.configure(text=f"{len(self._rows)} registro(s)")

    def export(self, fmt: str) -> None:
        if not self._rows:
            messagebox.showinfo("Exportar", "Nada para exportar.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=f".{fmt}", filetypes=[(fmt.upper(), f"*.{fmt}")],
            initialfile=f"relatorio_media_release_manager.{fmt}",
        )
        if not path:
            return
        try:
            saved = export_report(self._rows, path, fmt)
            messagebox.showinfo("Exportar", f"Relatório salvo em:\n{saved}")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Erro", str(exc))
