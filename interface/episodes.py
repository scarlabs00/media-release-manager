"""Página de renomeação: prévia antiga -> nova, validação e aplicação."""
from __future__ import annotations

from tkinter import messagebox

import customtkinter as ctk

from core.naming import DEFAULT_TEMPLATE, FOLDER_DEFAULT_TEMPLATE, parse_example, resolve_example_season
from core.renamer import (
    apply_folder_rename,
    apply_plan,
    plan_folder_rename,
    plan_renames,
)
from interface.widgets import ACCENT, BG, BG_CARD, FG, FG_MUTED, DataTable, LogBox


class EpisodesPage(ctk.CTkFrame):
    def __init__(self, master: ctk.CTkFrame, app) -> None:
        super().__init__(master, fg_color=BG, corner_radius=0)
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self._plan = None
        self._folder_pair = None

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=24, pady=(20, 6), sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text="Renomeação de episódios", font=("Segoe UI", 22, "bold"),
                     text_color=FG).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(header,
                     text="A prévia é obrigatória: nada é renomeado sem confirmação e nunca há sobrescrita.",
                     text_color=FG_MUTED).grid(row=1, column=0, pady=(4, 0), sticky="w")

        bar = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        bar.grid(row=1, column=0, padx=24, pady=8, sticky="ew")
        bar.grid_columnconfigure(6, weight=1)
        ctk.CTkLabel(bar, text="Série", text_color=FG_MUTED).grid(row=0, column=0, padx=(16, 6), pady=12)
        self.series_var = ctk.StringVar()
        ctk.CTkEntry(bar, textvariable=self.series_var, width=180).grid(row=0, column=1, padx=6, pady=12)
        ctk.CTkLabel(bar, text="Temporada", text_color=FG_MUTED).grid(row=0, column=2, padx=(10, 6), pady=12)
        self.season_var = ctk.StringVar()
        ctk.CTkEntry(bar, textvariable=self.season_var, width=55).grid(row=0, column=3, padx=6, pady=12)
        ctk.CTkLabel(bar, text="Template", text_color=FG_MUTED).grid(row=0, column=4, padx=(10, 6), pady=12)
        self.template_var = ctk.StringVar(value=str(self.app.settings.get("naming_template")))
        ctk.CTkEntry(bar, textvariable=self.template_var, width=260).grid(row=0, column=5, padx=6, pady=12)
        ctk.CTkButton(bar, text="Atualizar prévia", width=130, fg_color=ACCENT,
                      command=self.refresh_preview).grid(row=0, column=6, padx=(6, 16), pady=12, sticky="e")

        ctk.CTkLabel(bar, text="Colar exemplo", text_color=FG_MUTED).grid(
            row=1, column=0, padx=(16, 6), pady=(0, 12), sticky="w")
        self.example_var = ctk.StringVar()
        ctk.CTkEntry(bar, textvariable=self.example_var, width=430,
                     placeholder_text="Serie.S03E17.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup").grid(
            row=1, column=1, columnspan=3, padx=6, pady=(0, 12), sticky="ew")
        ctk.CTkButton(bar, text="Usar este padrão", width=140, fg_color=ACCENT,
                      command=self.apply_example).grid(row=1, column=4, columnspan=2,
                                                       padx=6, pady=(0, 12), sticky="w")
        # As tags vêm do exemplo colado (não há campo separado de tags adicionais).
        self.tags_var = ctk.StringVar(value=str(self.app.settings.get("release_tags", "") or ""))

        table_frame = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        table_frame.grid(row=2, column=0, padx=24, pady=8, sticky="nsew")
        table_frame.grid_rowconfigure(0, weight=1)
        table_frame.grid_columnconfigure(0, weight=1)
        self.table = DataTable(table_frame, columns=("old", "new", "status", "message"),
                               labels=("Nome atual", "Novo nome", "Situação", "Observação"),
                               widths=(420, 420, 110, 240), height=16)
        self.table.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=3, column=0, padx=24, pady=(4, 8), sticky="ew")
        self.apply_btn = ctk.CTkButton(actions, text="Aplicar renomeação", height=40, fg_color=ACCENT,
                                       command=self.apply)
        self.apply_btn.grid(row=0, column=0, padx=(0, 12))
        self.summary = ctk.CTkLabel(actions, text="Analise uma temporada no Dashboard.", text_color=FG_MUTED)
        self.summary.grid(row=0, column=1, sticky="w")

        self.logbox = LogBox(self, height=100)
        self.logbox.grid(row=4, column=0, padx=24, pady=(0, 20), sticky="ew")

    def log(self, message: str, level: str = "info") -> None:
        self.logbox.log(message, level)

    def reset_state(self) -> None:
        """Descarta prévia/template/exemplo da temporada anterior."""
        self._plan = None
        self._folder_pair = None
        self.series_var.set("")
        self.season_var.set("")
        self.template_var.set(str(self.app.settings.get("naming_template") or DEFAULT_TEMPLATE))
        self.example_var.set("")
        self.tags_var.set(str(self.app.settings.get("release_tags", "") or ""))
        self.table.clear()
        self.summary.configure(text="Analise uma temporada no Dashboard.", text_color=FG_MUTED)
        self.logbox.clear()

    def on_show(self) -> None:
        scan = self.app.scan
        if scan is not None and not self.series_var.get():
            self.series_var.set(scan.series or "")
            self.season_var.set(str(scan.season) if scan.season is not None else "")
        self.refresh_preview()

    def apply_example(self) -> None:
        """Interpreta o nome colado e aplica série, temporada, template e tags a todos.

        A temporada analisada na pasta (ex.: 's08') prevalece sobre a do exemplo;
        o exemplo (ex.: um release da S07) serve só para extrair template e tags.
        """
        try:
            pattern = parse_example(self.example_var.get())
        except ValueError as exc:
            messagebox.showwarning("Exemplo inválido", str(exc))
            return
        scan = self.app.scan
        scan_season = scan.season if scan is not None else None
        season = resolve_example_season(pattern, scan_season)
        if pattern.series:
            self.series_var.set(pattern.series)
        if season is not None:
            self.season_var.set(str(season))
        self.template_var.set(pattern.template)
        self.tags_var.set(pattern.tags)
        self.log(
            f"Padrão aplicado: série={pattern.series or '—'}, temporada={season}, "
            f"tags={pattern.tags or '—'}"
        )
        self.refresh_preview()

    def refresh_preview(self) -> None:
        scan = self.app.scan
        if scan is None:
            self.table.clear()
            return
        if not self.series_var.get() and scan.series:
            self.series_var.set(scan.series)
        if not self.season_var.get() and scan.season is not None:
            self.season_var.set(str(scan.season))

        season = int(self.season_var.get()) if self.season_var.get().strip().isdigit() else scan.season
        self._plan = plan_renames(
            scan,
            series=self.series_var.get().strip(),
            season=season,
            template=self.template_var.get().strip() or str(self.app.settings.get("naming_template")),
            tags=self.tags_var.get().strip(),
        )
        self._folder_pair = None
        if not self.app.is_movie:
            self._folder_pair = plan_folder_rename(
                scan.folder,
                series=self.series_var.get().strip() or (scan.series or ""),
                season=season,
                tags=self.tags_var.get().strip(),
                template=str(self.app.settings.get("folder_template")
                             or FOLDER_DEFAULT_TEMPLATE),
            )

        status_label = {"ok": "Renomear", "same": "Sem mudança", "conflict": "Conflito", "error": "Erro"}
        tag_map = {"ok": "ok", "same": "muted", "conflict": "error", "error": "error"}
        rows, tags = [], []
        for pair in self._plan.pairs:
            rows.append((pair.old.name, pair.new.name, status_label.get(pair.status, pair.status), pair.message))
            tags.append(tag_map.get(pair.status, "warn"))
        if self._folder_pair is not None:
            rows.append((self._folder_pair.old.name, self._folder_pair.new.name,
                         f"Pasta: {status_label.get(self._folder_pair.status, self._folder_pair.status)}",
                         self._folder_pair.message))
            tags.append(tag_map.get(self._folder_pair.status, "warn"))
        self.table.set_rows(rows, tags)

        actionable = len(self._plan.actionable)
        conflicts = sum(1 for p in self._plan.pairs if p.status == "conflict")
        errors = len(self._plan.errors)
        if self.app.is_movie:
            folder_note = " | Filme: sem pasta"
        elif self._folder_pair is not None:
            folder_note = f" | Pasta: {self._folder_pair.status}"
        else:
            folder_note = ""
        self.summary.configure(
            text=f"{actionable} para renomear | {conflicts} conflito(s) | {errors} erro(s){folder_note}",
            text_color=FG if not (conflicts or errors) else "#e0a800",
        )

    def apply(self) -> None:
        plan = self._plan
        if plan is None or not self.app.scan:
            messagebox.showinfo("Prévia", "Analise uma temporada no Dashboard primeiro.")
            return
        scan = self.app.scan
        actionable = plan.actionable

        folder_pair = None
        if not self.app.is_movie:
            folder_pair = self._folder_pair
            if folder_pair is None:
                season = (int(self.season_var.get())
                          if self.season_var.get().strip().isdigit() else scan.season)
                folder_pair = plan_folder_rename(
                    scan.folder, series=self.series_var.get().strip() or (scan.series or ""),
                    season=season, tags=self.tags_var.get().strip(),
                    template=str(self.app.settings.get("folder_template")
                                 or FOLDER_DEFAULT_TEMPLATE),
                )
        folder_actionable = (folder_pair is not None and folder_pair.status == "ok"
                             and folder_pair.changes)

        if not actionable and not folder_actionable:
            messagebox.showinfo("Renomeação", "Nenhum arquivo ou pasta será renomeado.")
            return

        preview_lines = [f"{p.old.name}  ->  {p.new.name}" for p in actionable[:8]]
        if len(actionable) > 8:
            preview_lines.append(f"... e mais {len(actionable) - 8}")
        if folder_actionable:
            preview_lines.append(f"[Pasta] {folder_pair.old.name}  ->  {folder_pair.new.name}")
        preview = "\n".join(preview_lines)

        if actionable:
            question = f"Renomear {len(actionable)} arquivo(s)?"
            if folder_actionable:
                question += "\nA pasta da temporada também será renomeada."
        else:
            question = "Renomear a pasta da temporada?"
        if not messagebox.askyesno("Confirmar", f"{question}\n\n{preview}"):
            self.log("Renomeação cancelada.")
            return

        results = apply_plan(plan)
        ok = sum(1 for r in results if r["status"] == "ok")
        errs = [f"{r['old']}: {r['message']}" for r in results if r["status"] != "ok"]
        self.log(f"{ok} arquivo(s) renomeado(s), {len(errs)} falha(s).")
        history_details = list(results)
        new_folder = scan.folder
        if not errs and not self.app.is_movie and folder_pair is not None:
            if folder_pair.status == "ok":
                folder_res = apply_folder_rename(folder_pair)
                history_details.append(folder_res)
                if folder_res["status"] == "ok":
                    new_folder = folder_pair.new
                    self.log(f"Pasta renomeada: {folder_pair.old.name} -> {folder_pair.new.name}")
                else:
                    errs.append(f"Pasta: {folder_res.get('message') or folder_res['status']}")
            elif folder_pair.status == "conflict":
                self.log(f"AVISO pasta: {folder_pair.message} ({folder_pair.new.name})")
            elif folder_pair.status == "error":
                self.log(f"AVISO pasta: {folder_pair.message}")
        elif self.app.is_movie:
            self.log("Modo Filme: nenhuma pasta é renomeada (filme sem pasta).")
        self.app.db.add_history(
            "rename", "ok" if not errs else "partial", series=self.series_var.get() or scan.series,
            season=scan.season, folder=str(new_folder), episode_count=ok,
            details=history_details, errors=errs,
        )
        from core.scanner import scan_folder
        self.app.scan = scan_folder(new_folder, min_size=int(self.app.settings.get("min_episode_bytes", 0) or 0))
        dash = getattr(self.app, "_pages", {}).get("dashboard")
        if dash is not None and hasattr(dash, "folder_var"):
            dash.folder_var.set(str(new_folder))
        self.refresh_preview()
