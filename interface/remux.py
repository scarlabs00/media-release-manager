"""Página de remux: converte MP4 -> MKV sem perda (-map 0 -c copy)."""
from __future__ import annotations

import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.media_probe import ensure_tool
from core.remuxer import RemuxResult, find_remux_candidates, remux_batch
from interface.widgets import ACCENT, BG, BG_CARD, FG, FG_MUTED, DataTable, LogBox
from utils.helpers import human_size


class RemuxPage(ctk.CTkFrame):
    def __init__(self, master: ctk.CTkFrame, app) -> None:
        super().__init__(master, fg_color=BG, corner_radius=0)
        self.app = app
        self._files: list[Path] = []
        self._cancel = threading.Event()
        self._worker: threading.Thread | None = None
        self._status_by_file: dict[str, str] = {}

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=24, pady=(20, 6), sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text="Converter MP4 → MKV (sem perda)",
                     font=("Segoe UI", 22, "bold"), text_color=FG).grid(
            row=0, column=0, sticky="w")
        ctk.CTkLabel(header,
                     text="Remux com streams copiados, sem recodificar: ffmpeg -i video.mp4 -map 0 -c copy video.mkv"
                          "  (legendas mov_text são convertidas para SRT, pois o MKV não as aceita).",
                     text_color=FG_MUTED, justify="left", wraplength=900).grid(
            row=1, column=0, pady=(4, 0), sticky="w")

        # --- seleção ---
        card = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        card.grid(row=1, column=0, padx=24, pady=8, sticky="ew")
        card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(card, text="Pasta", text_color=FG_MUTED).grid(
            row=0, column=0, padx=(16, 8), pady=12, sticky="w")
        self.folder_var = ctk.StringVar(value=str(self.app.settings.get("work_dir", "") or ""))
        ctk.CTkEntry(card, textvariable=self.folder_var,
                     placeholder_text="Pasta com os arquivos MP4...").grid(
            row=0, column=1, padx=8, pady=12, sticky="ew")
        ctk.CTkButton(card, text="Selecionar", width=100, command=self.pick_folder).grid(
            row=0, column=2, padx=8, pady=12)
        ctk.CTkButton(card, text="Listar MP4", width=100, fg_color=ACCENT,
                      command=self.refresh_files).grid(row=0, column=3, padx=(8, 16), pady=12)

        # --- opções ---
        opts = ctk.CTkFrame(self, fg_color="transparent")
        opts.grid(row=2, column=0, padx=24, pady=(0, 6), sticky="ew")
        ctk.CTkLabel(opts, text="Destino", text_color=FG_MUTED).grid(row=0, column=0, padx=(0, 8))
        self.dest_var = ctk.StringVar(value="Mesma pasta")
        ctk.CTkOptionMenu(opts, values=["Mesma pasta", "Subpasta MKV"], width=150,
                          variable=self.dest_var).grid(row=0, column=1, padx=(0, 16))
        self.overwrite_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(opts, text="Sobrescrever MKV existente", variable=self.overwrite_var,
                        checkbox_width=18, checkbox_height=18).grid(row=0, column=2, padx=(0, 16))
        self.start_btn = ctk.CTkButton(opts, text="Converter todos", height=38, fg_color=ACCENT,
                                       command=self.start)
        self.start_btn.grid(row=0, column=3, padx=(0, 8))
        self.cancel_btn = ctk.CTkButton(opts, text="Cancelar", height=38, state="disabled",
                                        fg_color="transparent", border_width=1,
                                        border_color="#3a3a42", command=self.cancel)
        self.cancel_btn.grid(row=0, column=4)

        # --- tabela ---
        table_frame = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        table_frame.grid(row=3, column=0, padx=24, pady=8, sticky="nsew")
        table_frame.grid_rowconfigure(0, weight=1)
        table_frame.grid_columnconfigure(0, weight=1)
        self.table = DataTable(table_frame, columns=("file", "size", "status"),
                               labels=("Arquivo MP4", "Tamanho", "Situação"),
                               widths=(620, 110, 220), height=12)
        self.table.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)

        # --- progresso ---
        self.progress = ctk.CTkProgressBar(self, height=10, progress_color=ACCENT)
        self.progress.set(0)
        self.progress.grid(row=4, column=0, padx=24, pady=(4, 2), sticky="ew")
        self.status_label = ctk.CTkLabel(self, text="Selecione uma pasta e clique em Listar MP4.",
                                         text_color=FG_MUTED)
        self.status_label.grid(row=5, column=0, padx=26, pady=(0, 4), sticky="w")

        self.logbox = LogBox(self, height=90)
        self.logbox.grid(row=6, column=0, padx=24, pady=(0, 18), sticky="ew")

    # ------------------------------------------------------------ helpers
    def log(self, message: str, level: str = "info") -> None:
        self.logbox.log(message, level)

    def reset_state(self) -> None:
        """Limpa pasta/listagem/resultados da temporada anterior."""
        if self._worker and self._worker.is_alive():
            self._cancel.set()
        self.folder_var.set("")
        self._files = []
        self._status_by_file = {}
        self.table.clear()
        self.progress.set(0)
        self.status_label.configure(text="Selecione uma pasta e clique em Listar MP4.",
                                    text_color=FG_MUTED)
        self.logbox.clear()

    def on_show(self) -> None:
        if self.app.scan is not None and not self.folder_var.get():
            self.folder_var.set(str(self.app.scan.folder))

    def pick_folder(self) -> None:
        path = filedialog.askdirectory(initialdir=self.folder_var.get() or None)
        if path:
            self.folder_var.set(path)
            self.refresh_files()

    def _set_row_status(self, filename: str, status: str) -> None:
        self._status_by_file[filename] = status
        rows, tags = [], []
        for path in self._files:
            st = self._status_by_file.get(path.name, "Pendente")
            rows.append((path.name, human_size(path.stat().st_size) if path.exists() else "—", st))
            tags.append("ok" if st.startswith("Concluído") else
                        "error" if st.startswith(("Erro", "Cancelado")) else
                        "muted" if st.startswith("Ignorado") else "")
        self.table.set_rows(rows, tags)

    def refresh_files(self) -> None:
        folder = self.folder_var.get().strip()
        if not folder or not Path(folder).is_dir():
            messagebox.showwarning("Pasta inválida", "Selecione uma pasta existente.")
            return
        try:
            self._files = find_remux_candidates(folder)
        except OSError as exc:
            messagebox.showerror("Erro", str(exc))
            return
        self._status_by_file = {
            p.name: ("Ignorado (MKV já existe)" if self._target_for(p).exists() else "Pendente")
            for p in self._files
        }
        self._render_rows()
        self.status_label.configure(
            text=f"{len(self._files)} arquivo(s) MP4 encontrado(s).", text_color=FG)
        self.log(f"{len(self._files)} MP4 encontrado(s) em {folder}")

    def _render_rows(self) -> None:
        rows, tags = [], []
        for path in self._files:
            st = self._status_by_file.get(path.name, "Pendente")
            rows.append((path.name, human_size(path.stat().st_size), st))
            tags.append("ok" if st.startswith("Concluído") else
                        "error" if st.startswith(("Erro", "Cancelado")) else
                        "muted" if st.startswith("Ignorado") else "")
        self.table.set_rows(rows, tags)

    def _target_for(self, src: Path) -> Path:
        base = src.parent / "MKV" if self.dest_var.get() == "Subpasta MKV" else src.parent
        return base / f"{src.stem}.mkv"

    # ---------------------------------------------------------- execução
    def start(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        if not self._files:
            self.refresh_files()
        if not self._files:
            messagebox.showinfo("Converter", "Nenhum arquivo MP4 para converter.")
            return

        pending = [p for p in self._files
                   if not (self._target_for(p).exists() and not self.overwrite_var.get())]
        if not pending:
            messagebox.showinfo("Converter", "Todos os destinos já existem. "
                                             "Marque 'Sobrescrever MKV existente' se desejar.")
            return
        if not messagebox.askyesno(
            "Confirmar remux",
            f"Converter {len(pending)} arquivo(s) MP4 para MKV sem perda?\n"
            f"Destino: {'subpasta MKV' if self.dest_var.get() == 'Subpasta MKV' else 'mesma pasta'}\n"
            "Os arquivos MP4 originais permanecem intactos.",
        ):
            return

        self._cancel.clear()
        self._status_by_file = {}
        self._render_rows()
        self.progress.set(0)
        self.start_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")

        ffmpeg = str(self.app.settings.get("ffmpeg_path") or "ffmpeg")
        ffprobe = str(self.app.settings.get("ffprobe_path") or "ffprobe")
        try:
            ensure_tool(ffmpeg, "FFmpeg")
            ensure_tool(ffprobe, "FFprobe")
        except RuntimeError as exc:
            self.log("FFmpeg/FFprobe não encontrado.")
            messagebox.showwarning("FFmpeg não encontrado", str(exc))
            return
        dest_dir = None
        if self.dest_var.get() == "Subpasta MKV":
            dest_dir = Path(self.folder_var.get()) / "MKV"
        overwrite = bool(self.overwrite_var.get())

        def on_start(idx: int, total: int, src: Path) -> None:
            self.after(0, lambda: self._ui_file_start(idx, total, src))

        def on_progress(idx: int, total: int, pct: float) -> None:
            overall = ((idx - 1) + pct / 100.0) / max(total, 1)
            self.after(0, lambda v=overall, i=idx, t=total, p=pct:
                       self._ui_progress(v, i, t, p))

        def on_done(idx: int, total: int, result: RemuxResult) -> None:
            self.after(0, lambda r=result: self._ui_file_done(r))

        def work() -> list[RemuxResult]:
            return remux_batch(
                pending, ffmpeg=ffmpeg, ffprobe=ffprobe, dest_dir=dest_dir,
                overwrite=overwrite, cancel=self._cancel,
                on_file_start=on_start, on_progress=on_progress, on_file_done=on_done,
            )

        def finish(results: list[RemuxResult]) -> None:
            ok = sum(1 for r in results if r.status == "ok")
            skipped = sum(1 for r in results if r.status == "skipped")
            cancelled = sum(1 for r in results if r.status == "cancelled")
            errors = [r for r in results if r.status == "error"]
            self.progress.set(1.0)
            self.start_btn.configure(state="normal")
            self.cancel_btn.configure(state="disabled")
            summary = f"Concluído: {ok} convertido(s)"
            if skipped:
                summary += f" | {skipped} ignorado(s)"
            if cancelled:
                summary += f" | {cancelled} cancelado(s)"
            if errors:
                summary += f" | {len(errors)} erro(s)"
            self.status_label.configure(text=summary, text_color=FG)
            self.log(summary)
            self.app.db.add_history(
                "remux", "ok" if not errors else "partial",
                folder=self.folder_var.get(), episode_count=ok,
                details=[{"src": str(r.src), "dest": str(r.dest), "status": r.status,
                          "message": r.message} for r in results],
                errors=[f"{r.src.name}: {r.message}" for r in errors],
            )
            if errors:
                messagebox.showwarning("Remux com erros",
                                       "\n".join(f"{r.src.name}: {r.message}" for r in errors[:8]))

        def target() -> None:
            try:
                results = work()
            except Exception as exc:  # noqa: BLE001
                self.after(0, lambda e=exc: self._ui_fatal(e))
                return
            self.after(0, lambda r=results: finish(r))

        self._worker = threading.Thread(target=target, daemon=True)
        self._worker.start()

    def cancel(self) -> None:
        self._cancel.set()
        self.log("Cancelamento solicitado; finalizando arquivo atual...")
        self.cancel_btn.configure(state="disabled")

    # ------------------------------------------------------ callbacks GUI
    def _ui_file_start(self, idx: int, total: int, src: Path) -> None:
        self.status_label.configure(text=f"[{idx}/{total}] Convertendo: {src.name}", text_color=FG)
        self.log(f"[{idx}/{total}] {src.name}")
        self._set_row_status(src.name, "Convertendo...")

    def _ui_progress(self, overall: float, idx: int, total: int, pct: float) -> None:
        self.progress.set(max(0.0, min(1.0, overall)))

    def _ui_file_done(self, result: RemuxResult) -> None:
        status_map = {"ok": "Concluído", "skipped": "Ignorado", "error": "Erro",
                      "cancelled": "Cancelado"}
        label = status_map.get(result.status, result.status)
        if result.status == "ok":
            label = f"Concluído ({human_size(result.size_after)})"
        elif result.message:
            label = f"{label}: {result.message[:60]}"
        self._set_row_status(result.src.name, label)
        if result.status == "error":
            self.log(f"ERRO em {result.src.name}: {result.message}")

    def _ui_fatal(self, exc: Exception) -> None:
        self.start_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self.status_label.configure(text=f"Erro inesperado: {exc}", text_color="#e5484d")
        messagebox.showerror("Erro", str(exc))
