"""Página de áudio e vídeo: FFprobe por episódio + verificação DUAL."""
from __future__ import annotations

import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.media_probe import (
    DualCheckResult,
    MediaInfo,
    check_dual_audio,
    ensure_tool,
    mentions_dual,
    probe_file,
    summarize_dual,
)
from core.scanner import scan_folder
from interface.widgets import ACCENT, BG, BG_CARD, FG, FG_MUTED, DataTable, LogBox, UiQueue
from utils.helpers import VIDEO_EXTENSIONS, human_duration, human_size

STATUS_LABEL = {"ok": "OK", "warn": "Atenção", "unconfirmed": "Não confirmado", "error": "Falha"}
STATUS_TAG = {"ok": "ok", "warn": "warn", "unconfirmed": "warn", "error": "error"}


class AudioPage(ctk.CTkFrame):
    def __init__(self, master: ctk.CTkFrame, app) -> None:
        super().__init__(master, fg_color=BG, corner_radius=0)
        self.app = app
        self._episodes: list[Path] = []
        self._infos: dict[str, MediaInfo] = {}
        self._dual: dict[str, DualCheckResult] = {}
        self._cancel = threading.Event()
        self._worker: threading.Thread | None = None
        self._ui = UiQueue(self)
        self._dual_detected = False

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=24, pady=(20, 6), sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text="Áudio e vídeo", font=("Segoe UI", 22, "bold"),
                     text_color=FG).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            header,
            text="Analisa a pasta da temporada (série) ou o arquivo do filme com FFprobe: idiomas "
                 "declarados nas faixas (por/pob/pt, eng), codec, canais, sample rate; no vídeo: "
                 "codec, resolução, FPS, duração, HDR e perfil; e nas legendas: idiomas e codecs.",
            text_color=FG_MUTED, justify="left", wraplength=900,
        ).grid(row=1, column=0, pady=(4, 0), sticky="w")

        card = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        card.grid(row=1, column=0, padx=24, pady=6, sticky="ew")
        card.grid_columnconfigure(1, weight=1)
        self.path_label = ctk.CTkLabel(card, text="Pasta da temporada / filme", text_color=FG_MUTED)
        self.path_label.grid(row=0, column=0, padx=(16, 8), pady=12, sticky="w")
        self.folder_var = ctk.StringVar(value=str(self.app.settings.get("work_dir", "") or ""))
        self.path_entry = ctk.CTkEntry(card, textvariable=self.folder_var,
                                       placeholder_text="Pasta da temporada ou arquivo do filme...")
        self.path_entry.grid(row=0, column=1, padx=8, pady=12, sticky="ew")
        self.pick_btn = ctk.CTkButton(card, text="Selecionar", width=120, command=self.pick_folder)
        self.pick_btn.grid(row=0, column=2, padx=8, pady=12)
        self.analyze_btn = ctk.CTkButton(card, text="Analisar", width=110, fg_color=ACCENT,
                                         command=self.analyze)
        self.analyze_btn.grid(row=0, column=3, padx=(8, 8), pady=12)
        self.cancel_btn = ctk.CTkButton(card, text="Cancelar", width=100, state="disabled",
                                        fg_color="transparent", border_width=1,
                                        border_color="#3a3a42", command=self.cancel)
        self.cancel_btn.grid(row=0, column=4, padx=(0, 16), pady=12)
        self._apply_mode_texts()

        self.dual_banner = ctk.CTkLabel(self, text="", font=("Segoe UI", 12, "bold"),
                                        text_color=FG_MUTED, anchor="w")
        self.dual_banner.grid(row=2, column=0, padx=26, pady=(2, 2), sticky="w")
        self.progress = ctk.CTkProgressBar(self, height=10, progress_color=ACCENT)
        self.progress.set(0)
        self.progress.grid(row=3, column=0, padx=24, pady=(2, 4), sticky="ew")

        table_frame = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        table_frame.grid(row=4, column=0, padx=24, pady=6, sticky="nsew")
        table_frame.grid_rowconfigure(0, weight=1)
        table_frame.grid_columnconfigure(0, weight=1)
        self.table = DataTable(
            table_frame,
            columns=("ep", "tracks", "langs", "summary", "subs"),
            labels=("Episódio", "Faixas", "Idiomas declarados", "Resumo", "Legendas"),
            widths=(95, 65, 180, 360, 200), height=12,
        )
        self.table.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        self.table.tree.bind("<<TreeviewSelect>>", self._on_select)

        self.details = ctk.CTkTextbox(self, height=120, fg_color=BG_CARD, text_color=FG,
                                      font=("Consolas", 10), corner_radius=10)
        self.details.grid(row=5, column=0, padx=24, pady=(0, 6), sticky="ew")
        self.details.insert("1.0", "Selecione um episódio na tabela para ver os detalhes das faixas.\n")
        self.details.configure(state="disabled")

        self.logbox = LogBox(self, height=70)
        self.logbox.grid(row=6, column=0, padx=24, pady=(0, 16), sticky="ew")

    # ------------------------------------------------------------- helpers
    def log(self, message: str, level: str = "info") -> None:
        self.logbox.log(message, level)

    def reset_state(self) -> None:
        """Limpa caminho, tabela, detalhes e faixas DUAL da mídia anterior."""
        if self._worker and self._worker.is_alive():
            self._cancel.set()
        self.folder_var.set("")
        self._episodes = []
        self._infos = {}
        self._dual = {}
        self._dual_detected = False
        self.table.clear()
        self.dual_banner.configure(text="")
        self.progress.set(0)
        self._set_details("Selecione um episódio na tabela para ver os detalhes das faixas.\n")
        self.logbox.clear()

    def _apply_mode_texts(self) -> None:
        if getattr(self, "path_label", None) is None:
            return
        if self.app.is_movie:
            self.path_label.configure(text="Arquivo do filme")
            self.path_entry.configure(placeholder_text="Selecione o arquivo do filme...")
            self.pick_btn.configure(text="Selecionar arquivo")
        else:
            self.path_label.configure(text="Pasta da temporada / filme")
            self.path_entry.configure(placeholder_text="Pasta da temporada ou arquivo do filme...")
            self.pick_btn.configure(text="Selecionar")

    def on_show(self) -> None:
        self._apply_mode_texts()
        scan = self.app.scan
        movie_file = getattr(self.app, "movie_file", None)
        if self.app.is_movie:
            if movie_file is not None and not self.folder_var.get():
                self.folder_var.set(str(movie_file))
        elif scan is not None and not self.folder_var.get():
            self.folder_var.set(str(scan.folder))

    def pick_folder(self) -> None:
        if self.app.is_movie:
            path = filedialog.askopenfilename(
                title="Selecione o arquivo do filme",
                filetypes=[("Vídeos", " ".join(f"*{e}" for e in sorted(VIDEO_EXTENSIONS))),
                           ("Todos os arquivos", "*")])
        else:
            path = filedialog.askdirectory(initialdir=self.folder_var.get() or None)
        if path:
            self.folder_var.set(path)

    def _set_details(self, text: str) -> None:
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", text)
        self.details.configure(state="disabled")

    # ---------------------------------------------------------- análise
    def analyze(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        folder = self.folder_var.get().strip()
        if not folder:
            messagebox.showwarning("Seleção", "Selecione a pasta da temporada ou o arquivo do filme.")
            return
        if self.app.is_movie or Path(folder).is_file():
            media_file = Path(folder)
            if not media_file.is_file():
                messagebox.showwarning("Arquivo inválido", "Selecione um arquivo de filme existente.")
                return
            self.app.movie_file = media_file
            self._episodes = [media_file]
            dual_texts = [media_file.name, media_file.parent.name]
        else:
            if not Path(folder).is_dir():
                messagebox.showwarning("Pasta inválida", "Selecione uma pasta existente.")
                return
            try:
                scan = scan_folder(folder,
                                   min_size=int(self.app.settings.get("min_episode_bytes", 0) or 0))
            except (OSError, NotADirectoryError) as exc:
                messagebox.showerror("Erro", str(exc))
                return
            if not scan.episodes:
                messagebox.showinfo("Análise", "Nenhum episódio reconhecido na pasta.")
                return
            self.app.scan = scan
            self._episodes = [e.path for e in scan.sorted_episodes()]
            dual_texts = [scan.folder.name, *(p.name for p in self._episodes)]

        self._dual_detected = mentions_dual(*dual_texts)
        if self._dual_detected:
            self.dual_banner.configure(
                text=f"DUAL detectado — verificando 2 idiomas de áudio em {len(self._episodes)} arquivo(s)...",
                text_color=FG)
            self.log("DUAL detectado nos nomes: exigindo 2 idiomas de áudio por arquivo.")
        else:
            self.dual_banner.configure(
                text="Sem marcação DUAL: mostrando idiomas declarados de cada arquivo.",
                text_color=FG_MUTED)

        ffprobe = str(self.app.settings.get("ffprobe_path") or "ffprobe")
        required = int(self.app.settings.get("dual_audio_tracks", 2) or 2)
        try:
            ensure_tool(ffprobe, "FFprobe")
        except RuntimeError as exc:
            self.log("FFprobe não encontrado; instale o FFmpeg ou configure o caminho em Configurações.")
            messagebox.showwarning("FFprobe não encontrado", str(exc))
            return
        self._cancel.clear()
        self.analyze_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.progress.set(0)
        self._infos.clear()
        self._dual.clear()
        self.table.clear()

        def on_progress(done: int, total: int, info: MediaInfo) -> None:
            self._ui.post(self._ui_progress, done, total, info)

        def work() -> list[MediaInfo]:
            results: list[MediaInfo] = []
            total = len(self._episodes)
            for idx, path in enumerate(self._episodes, start=1):
                if self._cancel.is_set():
                    results.append(MediaInfo(path=path, error="Cancelado."))
                else:
                    results.append(probe_file(path, ffprobe=ffprobe))
                on_progress(idx, total, results[-1])
            return results

        def done(infos: list[MediaInfo]) -> None:
            self._finish(infos, required)

        def on_error(exc: Exception) -> None:
            self.analyze_btn.configure(state="normal")
            self.cancel_btn.configure(state="disabled")
            messagebox.showerror("Erro", str(exc))

        self._worker = threading.Thread(
            target=lambda: self._run_target(work, done, on_error), daemon=True)
        self._worker.start()

    def _run_target(self, work, done, on_error) -> None:
        try:
            results = work()
        except Exception as exc:  # noqa: BLE001
            self._ui.post(on_error, exc)
            return
        self._ui.post(done, results)

    def _finish(self, infos: list[MediaInfo], required: int) -> None:
        self.analyze_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self.progress.set(1.0)

        rows, tags, dual_results = [], [], []
        for info in infos:
            name = info.path.name
            self._infos[name] = info
            dual = check_dual_audio(info, required)
            self._dual[name] = dual
            dual_results.append(dual)
            ep_label = self._episode_label(name)
            if info.ok:
                summary = f"{info.video_summary} | áudio: {info.audio_codecs_summary}"
                subs = info.subtitle_summary
            else:
                summary = "erro"
                subs = "—"
            rows.append((
                ep_label,
                info.audio_count,
                ", ".join(info.declared_languages) or "—",
                summary,
                subs,
            ))
            tags.append(STATUS_TAG.get(dual.status, ""))
        self.table.set_rows(rows, tags)

        if self._dual_detected:
            summary = summarize_dual(dual_results)
            counts = summary["counts"]
            if summary["all_ok"]:
                text = (f"DUAL OK — todos os {summary['total']} episódio(s) têm "
                        f"{required} idiomas de áudio declarados.")
                color = "#2f9e44"
            else:
                text = (f"DUAL: {counts['ok']} OK | {counts['warn']} atenção | "
                        f"{counts['unconfirmed']} não confirmado(s) | {counts['error']} falha(s) "
                        f"de {summary['total']}")
                color = "#e0a800" if counts["error"] == 0 else "#e5484d"
            self.dual_banner.configure(text=text, text_color=color)
            self.log(text)
            for bad in summary["failing"]:
                self.log(f"  - {bad.path.name}: {bad.message}")
            self.app.db.add_history(
                "dual_check", "ok" if summary["all_ok"] else "fail",
                folder=self.folder_var.get(), episode_count=summary["total"],
                details=[{"file": r.path.name, "audio": r.audio_count,
                          "languages": r.declared_languages, "status": r.status,
                          "message": r.message} for r in dual_results],
                errors=[f"{r.path.name}: {r.message}" for r in summary["failing"]],
            )
        else:
            ok = sum(1 for r in dual_results if r.status == "ok")
            self.dual_banner.configure(
                text=f"{ok}/{len(dual_results)} episódio(s) com 2+ idiomas declarados.",
                text_color=FG_MUTED)

    def _episode_label(self, filename: str) -> str:
        if getattr(self, "_episodes", None) and len(self._episodes) == 1 and self._episodes[0].is_file():
            return "Filme"
        from core.scanner import parse_episode
        season, ep, _ = parse_episode(filename)
        if season is not None and ep is not None:
            return f"S{season:02d}E{ep:02d}"
        if ep is not None:
            return f"E{ep:02d}"
        return filename

    def _ui_progress(self, done: int, total: int, info: MediaInfo) -> None:
        self.progress.set(done / max(total, 1))
        state = "erro" if info.error else f"áudio: {info.audio_count} faixa(s)"
        self.dual_banner.configure(text=f"[{done}/{total}] {info.path.name} — {state}",
                                   text_color=FG)

    def cancel(self) -> None:
        self._cancel.set()
        self.log("Cancelamento solicitado...")
        self.cancel_btn.configure(state="disabled")

    # --------------------------------------------------------- detalhes
    def _on_select(self, _event=None) -> None:
        values = self.table.selected_values()
        if not values:
            return
        label = str(values[0])
        for name, info in self._infos.items():
            if self._episode_label(name) == label:
                self._set_details(self._format_details(info))
                return

    def _format_details(self, info: MediaInfo) -> str:
        lines = [
            f"Arquivo : {info.path.name}",
            f"Container: {info.container} | Duração: {human_duration(info.duration)} | "
            f"Tamanho: {human_size(info.path.stat().st_size) if info.path.exists() else '—'}",
        ]
        if info.error:
            lines.append(f"ERRO: {info.error}")
            return "\n".join(lines)
        if info.video:
            v = info.video[0]
            lines.append(
                f"Vídeo   : {v.codec} {v.resolution} {v.fps or '?'}fps | perfil: {v.profile or '—'} | "
                f"HDR: {'sim' if v.hdr else 'não'} | bitrate: "
                f"{f'{v.bitrate // 1000} kbps' if v.bitrate else '—'} | pix_fmt: {v.pix_fmt or '—'}")
        lines.append(f"Áudio ({info.audio_count} faixa(s)):")
        for t in info.audio:
            lines.append(
                f"  #{t.index} idioma={t.language or '—'} ({t.language_name}) | título={t.title or '—'} | "
                f"codec={t.codec} | canais={t.channels or '—'} | "
                f"sample_rate={t.sample_rate or '—'} | "
                f"bitrate={f'{t.bitrate // 1000} kbps' if t.bitrate else '—'} | "
                f"{'default' if t.default else ''}")
        if info.subtitles:
            lines.append(f"Legendas ({len(info.subtitles)} faixa(s)):")
            for s in info.subtitles:
                lines.append(
                    f"  #{s.index} idioma={s.language or '—'} ({s.language_name}) | "
                    f"título={s.title or '—'} | codec={s.codec}")
        elif info.subtitle_codecs:
            lines.append(f"Legendas: {', '.join(info.subtitle_codecs)}")
        dual = self._dual.get(info.path.name)
        if dual:
            lines.append(f"DUAL    : {STATUS_LABEL.get(dual.status, dual.status)} — {dual.message}")
        return "\n".join(lines)
