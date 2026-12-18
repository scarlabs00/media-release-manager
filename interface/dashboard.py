"""Dashboard: seleção da temporada, análise, execução e acompanhamento."""
from __future__ import annotations

from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.media_probe import check_dual_folder, ensure_tool, mentions_dual, summarize_dual
from core.scanner import scan_folder
from interface.widgets import ACCENT, BG, BG_CARD, FG, FG_MUTED, DataTable, LogBox
from utils.helpers import VIDEO_EXTENSIONS, human_size


class DashboardPage(ctk.CTkFrame):
    def __init__(self, master: ctk.CTkFrame, app) -> None:
        super().__init__(master, fg_color=BG, corner_radius=0)
        self.app = app
        self._loaded_path: str | None = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        header = ctk.CTkLabel(self, text="Dashboard", font=("Segoe UI", 22, "bold"), text_color=FG)
        header.grid(row=0, column=0, padx=24, pady=(20, 10), sticky="w")

        # --- card 1: tipo de conteúdo e seleção (primeiro passo) ---
        card = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        card.grid(row=1, column=0, padx=24, pady=8, sticky="ew")
        card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(card, text="Tipo de conteúdo", text_color=FG_MUTED).grid(
            row=0, column=0, padx=(16, 8), pady=(12, 4), sticky="w")
        self.media_type_var = ctk.StringVar(
            value="Filme" if self.app.is_movie else "Seriado")
        ctk.CTkSegmentedButton(card, values=["Seriado", "Filme"],
                               variable=self.media_type_var,
                               command=self._on_media_type).grid(
            row=0, column=1, padx=8, pady=(12, 4), sticky="w")
        self.media_hint = ctk.CTkLabel(card, text="", text_color=FG_MUTED)
        self.media_hint.grid(row=0, column=2, columnspan=2, padx=(8, 16),
                             pady=(12, 4), sticky="w")

        self.path_label = ctk.CTkLabel(card, text="Pasta da temporada", text_color=FG_MUTED)
        self.path_label.grid(row=1, column=0, padx=(16, 8), pady=(4, 12), sticky="w")
        self.folder_var = ctk.StringVar(value=str(self.app.settings.get("work_dir", "") or ""))
        self.folder_entry = ctk.CTkEntry(card, textvariable=self.folder_var,
                                         placeholder_text="Selecione a pasta da temporada...")
        self.folder_entry.grid(row=1, column=1, padx=8, pady=(4, 12), sticky="ew")
        self.pick_btn = ctk.CTkButton(card, text="Selecionar pasta", width=150,
                                      command=self.pick_folder)
        self.pick_btn.grid(row=1, column=2, padx=8, pady=(4, 12))
        ctk.CTkButton(card, text="Analisar", width=110, fg_color=ACCENT,
                      command=self.analyze).grid(row=1, column=3, padx=(8, 16), pady=(4, 12))

        # --- card 2: parâmetros da temporada ---
        params = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        params.grid(row=2, column=0, padx=24, pady=8, sticky="ew")
        params.grid_columnconfigure(5, weight=1)

        ctk.CTkLabel(params, text="Série", text_color=FG_MUTED).grid(row=0, column=0, padx=(16, 6), pady=12)
        self.series_var = ctk.StringVar()
        self.series_entry = ctk.CTkEntry(params, textvariable=self.series_var, width=200)
        self.series_entry.grid(row=0, column=1, padx=6, pady=12)

        ctk.CTkLabel(params, text="Temporada", text_color=FG_MUTED).grid(row=0, column=2, padx=(12, 6), pady=12)
        self.season_var = ctk.StringVar()
        self.season_entry = ctk.CTkEntry(params, textvariable=self.season_var, width=60)
        self.season_entry.grid(row=0, column=3, padx=6, pady=12)

        ctk.CTkLabel(params, text="Tags de release", text_color=FG_MUTED).grid(row=0, column=4, padx=(12, 6), pady=12)
        self.tags_var = ctk.StringVar(value=str(self.app.settings.get("release_tags", "") or ""))
        ctk.CTkEntry(params, textvariable=self.tags_var,
                     placeholder_text="720p.WEB-DL.H.264.DUAL-Grupo").grid(
            row=0, column=5, padx=(6, 16), pady=12, sticky="ew")
        self._apply_mode_ui()

        # --- card: status ---
        self.status_label = ctk.CTkLabel(self, text="Nenhuma temporada analisada.", text_color=FG_MUTED,
                                         font=("Segoe UI", 12))
        self.status_label.grid(row=3, column=0, padx=26, pady=(4, 4), sticky="w")

        table_frame = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        table_frame.grid(row=4, column=0, padx=24, pady=8, sticky="nsew")
        table_frame.grid_rowconfigure(0, weight=1)
        table_frame.grid_columnconfigure(0, weight=1)
        self.table = DataTable(table_frame, columns=("ep", "file", "size", "source", "status"),
                               labels=("Episódio", "Arquivo", "Tamanho", "Origem", "Situação"),
                               widths=(90, 460, 100, 90, 160), height=14)
        self.table.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)

        # --- ações ---
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=5, column=0, padx=24, pady=(4, 8), sticky="ew")
        ctk.CTkButton(actions, text="Preparar prévia de renomeação", height=40, fg_color=ACCENT,
                      command=self.go_to_episodes).grid(row=0, column=0)

        self.logbox = LogBox(self, height=110)
        self.logbox.grid(row=6, column=0, padx=24, pady=(0, 20), sticky="ew")

    # ------------------------------------------------------------ ações
    def _on_media_type(self, value: str | None = None) -> None:
        label = value or self.media_type_var.get()
        self.app.settings.set("media_type", "movie" if label == "Filme" else "series")
        try:
            self.app.settings.save()
        except OSError as exc:
            self.log(f"AVISO: não foi possível salvar o tipo de conteúdo: {exc}")
        # o tipo mudou: descarta todo o estado da mídia anterior
        self.app.reset_workspace()
        current = self.folder_var.get().strip()
        if current:
            p = Path(current)
            if (self.app.is_movie and p.is_dir()) or (not self.app.is_movie and p.is_file()):
                self.folder_var.set("")
        self._apply_mode_ui()
        if label == "Filme":
            self.log("Modo Filme: selecione o arquivo do filme. Nenhuma pasta será "
                     "criada/renomeada; o torrent aponta para o arquivo.")
        else:
            self.log("Modo Seriado: selecione a pasta da temporada. A pasta será renomeada "
                     "no padrão Serie.Sxx.TAGS (uma temporada por torrent).")

    def _apply_mode_ui(self) -> None:
        """Ajusta rótulos/placeholders/estado conforme Seriado ou Filme."""
        if getattr(self, "path_label", None) is None:
            return
        movie = self.app.is_movie
        self.path_label.configure(text="Arquivo do filme" if movie else "Pasta da temporada")
        self.folder_entry.configure(
            placeholder_text="Selecione o arquivo do filme..." if movie
            else "Selecione a pasta da temporada...")
        self.pick_btn.configure(text="Selecionar arquivo" if movie else "Selecionar pasta")
        if getattr(self, "season_entry", None) is not None:
            self.season_entry.configure(state="disabled" if movie else "normal")
            self.series_entry.configure(state="disabled" if movie else "normal")
        if getattr(self, "media_hint", None) is not None:
            if movie:
                self.media_hint.configure(
                    text="Filme: escolha o arquivo do filme (sem pasta de temporada).")
            else:
                self.media_hint.configure(
                    text="Seriado: escolha a pasta da temporada (uma temporada por torrent).")

    def _update_media_hint(self) -> None:
        self._apply_mode_ui()

    def log(self, message: str, level: str = "info") -> None:
        self.logbox.log(message, level)

    def reset_state(self) -> None:
        """Limpa resultados/campos derivados da mídia anterior (mantém o caminho digitado)."""
        self._loaded_path = None
        self.series_var.set("")
        self.season_var.set("")
        self.tags_var.set(str(self.app.settings.get("release_tags", "") or ""))
        self.table.clear()
        self.status_label.configure(text="Nenhuma temporada analisada.", text_color=FG_MUTED)
        self.logbox.clear()

    @staticmethod
    def _same_path(a: str | Path, b: str | Path) -> bool:
        try:
            return Path(a).resolve() == Path(b).resolve()
        except OSError:
            return str(a) == str(b)

    def _reset_if_target_changed(self, new_path: str | Path) -> None:
        """Reseta o workspace quando o alvo selecionado é diferente do atual."""
        scan = self.app.scan
        movie = getattr(self.app, "movie_file", None)
        current: str | Path | None = self._loaded_path
        if movie is not None:
            current = movie
        elif scan is not None:
            current = scan.folder
        if current is not None and not self._same_path(new_path, current):
            self.app.reset_workspace()

    def pick_folder(self) -> None:
        if self.app.is_movie:
            path = filedialog.askopenfilename(
                initialdir=str(Path(self.folder_var.get()).parent)
                if self.folder_var.get().strip() else None,
                title="Selecione o arquivo do filme",
                filetypes=[("Vídeos", " ".join(f"*{e}" for e in sorted(VIDEO_EXTENSIONS))),
                           ("Todos os arquivos", "*")])
        else:
            path = filedialog.askdirectory(initialdir=self.folder_var.get() or None,
                                           title="Selecione a pasta da temporada")
        if path:
            self.folder_var.set(path)
            self.analyze()

    def analyze(self) -> None:
        raw = self.folder_var.get().strip()
        if self.app.is_movie:
            self._analyze_movie(raw)
            return
        if not raw or not Path(raw).is_dir():
            messagebox.showwarning("Pasta inválida", "Selecione uma pasta de temporada existente.")
            return
        self._reset_if_target_changed(raw)
        self.status_label.configure(text="Analisando...", text_color=FG_MUTED)
        self.log(f"Analisando pasta: {raw}")

        def work():
            return scan_folder(
                raw,
                min_size=int(self.app.settings.get("min_episode_bytes", 0) or 0),
                series_override=self.series_var.get().strip() or None,
                season_override=int(self.season_var.get()) if self.season_var.get().strip().isdigit() else None,
            )

        self.app.run_async(work, self._on_scan_done, self._on_scan_error)

    def _analyze_movie(self, raw: str) -> None:
        if not raw or not Path(raw).is_file():
            messagebox.showwarning("Arquivo inválido", "Selecione um arquivo de filme existente.")
            return
        movie = Path(raw)
        self._reset_if_target_changed(movie)
        size = movie.stat().st_size
        self.app.scan = None
        self.app.movie_file = movie
        self._loaded_path = str(movie)
        self.series_var.set("")
        self.season_var.set("")
        self.table.set_rows([("Filme", movie.name, human_size(size), "Arquivo", "OK")],
                            ["ok"])
        self.status_label.configure(
            text=f"Filme selecionado | {human_size(size)} | {movie.name}", text_color=FG)
        self.log(f"Filme selecionado: {movie} ({human_size(size)}) — sem pasta de temporada.")
        self.app.db.add_history(
            "scan", "ok", series=movie.stem, season=None, folder=str(movie.parent),
            episode_count=1, details={"file": str(movie)},
        )

    def _on_scan_error(self, exc: Exception) -> None:
        self.status_label.configure(text=f"Erro: {exc}", text_color="#e5484d")
        messagebox.showerror("Erro na análise", str(exc))

    def _on_scan_done(self, scan) -> None:
        self.app.scan = scan
        self.app.movie_file = None
        self._loaded_path = str(scan.folder)
        self.series_var.set(scan.series or "")
        self.season_var.set(str(scan.season) if scan.season is not None else "")

        ep_label = {ep.path: ep.label for ep in scan.episodes}
        dup_paths = {p for paths in scan.duplicates.values() for p in paths}
        rows, tags = [], []
        for ep in scan.sorted_episodes():
            status = "OK"
            tag = "ok"
            if ep.path in dup_paths:
                status, tag = "Duplicado", "error"
            elif ep.episode is None:
                status, tag = "Sem número", "warn"
            rows.append((ep.label, ep.path.name, human_size(ep.size), ep.source, status))
            tags.append(tag)
        for path in scan.unparsed:
            rows.append(("?", path.name, human_size(path.stat().st_size), "—", "Não reconhecido"))
            tags.append("warn")
        self.table.set_rows(rows, tags)

        total_size = sum(e.size for e in scan.episodes)
        self.status_label.configure(
            text=(f"{len(scan.episodes)} episódios encontrados | {human_size(total_size)} | "
                  f"Série: {scan.series or '—'} | Temporada: {scan.season or '—'} | "
                  f"{len(scan.warnings)} aviso(s)"),
            text_color=FG,
        )
        self.log("Análise concluída: " +
                 f"{len(scan.episodes)} episódios, {len(scan.duplicates)} duplicado(s).")
        if self._dual_flagged(scan):
            self.log("DUAL detectado nas tags/nomes: após processar, os episódios serão "
                     "verificados quanto a 2 idiomas de áudio.")
        for warning in scan.warnings:
            self.log(f"AVISO: {warning}")
        self.app.db.add_history(
            "scan", "ok", series=scan.series, season=scan.season, folder=str(scan.folder),
            episode_count=len(scan.episodes), errors=scan.warnings,
        )

    def go_to_episodes(self) -> None:
        page = self.app._pages.get("episodes") or self.app._create_page("episodes")
        self.app._pages["episodes"] = page
        self.app.show_page("episodes")
        if hasattr(page, "refresh_preview"):
            page.refresh_preview()  # type: ignore[attr-defined]

    # ------------------------------------------------------------- DUAL
    def _dual_flagged(self, scan) -> bool:
        tags = self.tags_var.get().strip() if hasattr(self, "tags_var") else ""
        names = [e.path.name for e in scan.episodes]
        return mentions_dual(tags, scan.folder.name, *names)

    def verify_dual(self, scan) -> None:
        """Verifica se todos os episódios têm 2 idiomas de áudio (DUAL)."""
        files = [e.path for e in scan.episodes]
        if not files:
            return
        ffprobe = str(self.app.settings.get("ffprobe_path") or "ffprobe")
        required = int(self.app.settings.get("dual_audio_tracks", 2) or 2)
        try:
            ensure_tool(ffprobe, "FFprobe")
        except RuntimeError as exc:
            self.log("Verificação DUAL não executada: FFprobe não encontrado.")
            messagebox.showwarning("FFprobe não encontrado", str(exc))
            return
        self.log(f"Verificando DUAL: {required} idiomas de áudio em {len(files)} episódio(s)...")

        def done(results) -> None:
            summary = summarize_dual(results)
            counts = summary["counts"]
            if summary["all_ok"]:
                msg = f"DUAL OK: todos os {summary['total']} episódio(s) têm {required} idiomas de áudio."
                self.log(msg)
            else:
                msg = (f"DUAL: {counts['ok']} OK | {counts['warn']} atenção | "
                       f"{counts['unconfirmed']} não confirmado(s) | {counts['error']} falha(s)")
                self.log(msg)
                for bad in summary["failing"]:
                    self.log(f"  - {bad.path.name}: {bad.message}")
                messagebox.showwarning(
                    "Verificação DUAL",
                    msg + "\n\n" + "\n".join(f"{b.path.name}: {b.message}"
                                             for b in summary["failing"][:10]))
            self.app.db.add_history(
                "dual_check", "ok" if summary["all_ok"] else "fail",
                series=scan.series, season=scan.season, folder=str(scan.folder),
                episode_count=summary["total"],
                details=[{"file": r.path.name, "audio": r.audio_count,
                          "languages": r.declared_languages, "status": r.status,
                          "message": r.message} for r in results],
                errors=[f"{b.path.name}: {b.message}" for b in summary["failing"]],
            )

        def on_error(exc: Exception) -> None:
            self.log(f"ERRO na verificação DUAL: {exc}")
            messagebox.showerror("Verificação DUAL", str(exc))

        self.app.run_async(
            lambda: check_dual_folder(files, ffprobe=ffprobe, required_languages=required),
            done, on_error,
        )
