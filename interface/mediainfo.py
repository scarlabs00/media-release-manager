"""Página MediaInfo: gera relatório estilo MediaInfo de um filme ou temporada."""
from __future__ import annotations

import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.media_probe import ensure_tool
from core.mediainfo import build_mediainfo_many, discover_media, find_mediainfo_cli
from interface.widgets import ACCENT, BG, BG_CARD, FG, FG_MUTED, LogBox
from utils.helpers import VIDEO_EXTENSIONS

ALL_EPISODES = "Todos os episódios"


class MediaInfoPage(ctk.CTkFrame):
    def __init__(self, master: ctk.CTkFrame, app) -> None:
        super().__init__(master, fg_color=BG, corner_radius=0)
        self.app = app
        self._worker: threading.Thread | None = None
        self._cancel = threading.Event()
        self._files: list[Path] = []
        self._text = ""
        self._discovered: list[Path] = []

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=24, pady=(20, 6), sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text="MediaInfo", font=("Segoe UI", 22, "bold"),
                     text_color=FG).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            header,
            text="Gera o relatório no mesmo formato do MediaInfo (Geral / Vídeo / "
                 "Áudio / Texto / Imagem) do filme (arquivo único), de um episódio "
                 "específico ou de todos os episódios da temporada. Usa o MediaInfo CLI quando instalado "
                 "(relatório idêntico ao programa) e, se não houver, o FFprobe com "
                 "os mesmos campos e dados reais. Nada é gravado na pasta da mídia.",
            text_color=FG_MUTED, justify="left", wraplength=900,
        ).grid(row=1, column=0, pady=(4, 0), sticky="w")

        card = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        card.grid(row=1, column=0, padx=24, pady=8, sticky="ew")
        card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(card, text="Tipo", text_color=FG_MUTED).grid(
            row=0, column=0, padx=(16, 8), pady=10, sticky="w")
        self.mode_var = ctk.StringVar(value="Filme (arquivo)" if self.app.is_movie
                                      else "Série (pasta)")
        ctk.CTkSegmentedButton(card, values=["Série (pasta)", "Filme (arquivo)"],
                               variable=self.mode_var, command=self._on_mode_change).grid(
            row=0, column=1, padx=8, pady=10, sticky="w")

        self.path_label = ctk.CTkLabel(card, text="Pasta da temporada", text_color=FG_MUTED)
        self.path_label.grid(row=1, column=0, padx=(16, 8), pady=8, sticky="w")
        self.path_var = ctk.StringVar()
        self.path_entry = ctk.CTkEntry(
            card, textvariable=self.path_var,
            placeholder_text="Selecione a pasta da temporada (série) ou o filme (arquivo)")
        self.path_entry.grid(row=1, column=1, padx=8, pady=8, sticky="ew")
        self.pick_btn = ctk.CTkButton(card, text="Selecionar", width=130,
                                      command=self.pick_path)
        self.pick_btn.grid(row=1, column=2, padx=(8, 16), pady=8)

        self.episode_label = ctk.CTkLabel(card, text="Episódio", text_color=FG_MUTED)
        self.episode_label.grid(row=2, column=0, padx=(16, 8), pady=(0, 8), sticky="w")
        self.episode_var = ctk.StringVar(value=ALL_EPISODES)
        self.episode_menu = ctk.CTkOptionMenu(
            card, values=[ALL_EPISODES], variable=self.episode_var,
            width=420, dynamic_resizing=False, state="disabled")
        self.episode_menu.grid(row=2, column=1, columnspan=2, padx=8, pady=(0, 8), sticky="w")

        self.info_label = ctk.CTkLabel(card, text="", text_color=FG_MUTED, justify="left")
        self.info_label.grid(row=3, column=0, columnspan=3, padx=16, pady=(0, 10), sticky="w")

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=2, column=0, padx=24, pady=(2, 4), sticky="ew")
        self.generate_btn = ctk.CTkButton(actions, text="Gerar MediaInfo", height=40,
                                          fg_color=ACCENT, command=self.generate)
        self.generate_btn.grid(row=0, column=0, padx=(0, 10))
        self.copy_btn = ctk.CTkButton(actions, text="Copiar", height=40,
                                      fg_color="transparent", border_width=1,
                                      border_color="#3a3a42", command=self.copy)
        self.copy_btn.grid(row=0, column=1, padx=(0, 10))
        self.save_btn = ctk.CTkButton(actions, text="Salvar .txt...", height=40,
                                      fg_color="transparent", border_width=1,
                                      border_color="#3a3a42", command=self.save)
        self.save_btn.grid(row=0, column=2, padx=(0, 10))
        self.status_label = ctk.CTkLabel(actions, text="Selecione o filme ou a temporada.",
                                         text_color=FG_MUTED)
        self.status_label.grid(row=0, column=3, padx=8, sticky="w")

        self.output = ctk.CTkTextbox(self, fg_color=BG_CARD, text_color=FG,
                                     font=("Consolas", 10), corner_radius=10)
        self.output.grid(row=3, column=0, padx=24, pady=6, sticky="nsew")
        self.output.insert("1.0", "O MediaInfo gerado aparecerá aqui.\n")
        self.output.configure(state="disabled")

        self.logbox = LogBox(self, height=70)
        self.logbox.grid(row=4, column=0, padx=24, pady=(0, 16), sticky="ew")

        self._on_mode_change()
        self.path_var.trace_add("write", lambda *_: self._update_info())

    # ------------------------------------------------------------- helpers
    def log(self, message: str, level: str = "info") -> None:
        self.logbox.log(message, level)

    def reset_state(self) -> None:
        """Limpa caminho, relatório gerado e status da mídia anterior."""
        if self._worker and self._worker.is_alive():
            self._cancel.set()
        self.path_var.set("")
        self._files = []
        self._discovered = []
        self.episode_var.set(ALL_EPISODES)
        self._set_output("O MediaInfo gerado aparecerá aqui.\n")
        self.info_label.configure(text="")
        self.mode_var.set("Filme (arquivo)" if self.app.is_movie else "Série (pasta)")
        self._on_mode_change()
        self.status_label.configure(text="Selecione o filme ou a temporada.", text_color=FG_MUTED)
        self.logbox.clear()

    def _mode_is_movie(self) -> bool:
        return self.mode_var.get().startswith("Filme")

    def _on_mode_change(self, _value: str | None = None) -> None:
        movie = self._mode_is_movie()
        self.path_label.configure(text="Arquivo do filme" if movie else "Pasta da temporada")
        self.pick_btn.configure(text="Selecionar filme" if movie else "Selecionar pasta")
        self.path_entry.configure(
            placeholder_text="Selecione o filme (arquivo)" if movie
            else "Selecione a pasta da temporada (série)")
        if movie:
            self._set_discovered([])
        self._update_info()

    def _update_info(self) -> None:
        if getattr(self, "info_label", None) is None:
            return
        raw = self.path_var.get().strip()
        if not raw:
            self.info_label.configure(text="")
            self._set_discovered([])
            return
        p = Path(raw)
        if self._mode_is_movie():
            self.info_label.configure(
                text=f"Filme: {p.name}" if p.is_file() else "Arquivo não encontrado.")
        else:
            if not p.is_dir():
                self.info_label.configure(text="Pasta não encontrada.")
                self._set_discovered([])
                return
            try:
                files = discover_media(p)
                self.info_label.configure(
                    text=f"Temporada: {len(files)} arquivo(s) de vídeo encontrados.")
                self._set_discovered(files)
            except (OSError, FileNotFoundError) as exc:
                self.info_label.configure(text=str(exc))
                self._set_discovered([])

    def _set_discovered(self, files: list[Path]) -> None:
        """Atualiza o seletor de episódios com os arquivos encontrados na pasta."""
        self._discovered = list(files)
        if self._mode_is_movie():
            self.episode_label.grid_remove()
            self.episode_menu.grid_remove()
            self.episode_var.set(ALL_EPISODES)
            return
        self.episode_label.grid()
        self.episode_menu.grid()
        names = [p.name for p in files]
        values = [ALL_EPISODES] + names
        self.episode_menu.configure(values=values,
                                   state="normal" if files else "disabled")
        if self.episode_var.get() not in values:
            self.episode_var.set(ALL_EPISODES)

    def _selected_episode(self) -> Path | None:
        choice = self.episode_var.get()
        if not choice or choice == ALL_EPISODES:
            return None
        for p in self._discovered:
            if p.name == choice:
                return p
        return None

    def on_show(self) -> None:
        if self.app.is_movie:
            self.mode_var.set("Filme (arquivo)")
            self._on_mode_change()
        scan = self.app.scan
        if scan is not None and not self.path_var.get() and not self.app.is_movie:
            self.path_var.set(str(scan.folder))
        self._update_info()

    def pick_path(self) -> None:
        if self._mode_is_movie():
            path = filedialog.askopenfilename(
                title="Selecione o filme",
                filetypes=[("Vídeos", " ".join(f"*{e}" for e in sorted(VIDEO_EXTENSIONS))),
                           ("Todos os arquivos", "*")])
        else:
            path = filedialog.askdirectory(initialdir=self.path_var.get() or None,
                                           title="Selecione a pasta da temporada")
        if path:
            self.path_var.set(path)
            self._update_info()

    def _set_output(self, text: str) -> None:
        self._text = text
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("1.0", text)
        self.output.configure(state="disabled")

    # ------------------------------------------------------------- ações
    def generate(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        raw = self.path_var.get().strip()
        if not raw:
            messagebox.showwarning("Seleção", "Selecione o filme ou a pasta da temporada.")
            return
        path = Path(raw)
        if self._mode_is_movie():
            if not path.is_file():
                messagebox.showwarning("Arquivo inválido", "Selecione um arquivo de filme existente.")
                return
            files = [path]
            media_dir = path.parent
        else:
            if not path.is_dir():
                messagebox.showwarning("Pasta inválida", "Selecione uma pasta de temporada existente.")
                return
            try:
                files = discover_media(path)
            except (OSError, FileNotFoundError) as exc:
                messagebox.showwarning("Sem arquivos", str(exc))
                return
            selected = self._selected_episode()
            if selected is not None:
                files = [selected]
            media_dir = path
        if not files:
            messagebox.showwarning("Sem arquivos", "Nenhum arquivo de vídeo encontrado.")
            return

        ffprobe = str(self.app.settings.get("ffprobe_path") or "ffprobe")
        ffmpeg = str(self.app.settings.get("ffmpeg_path") or "ffmpeg")
        mediainfo_exe = str(self.app.settings.get("mediainfo_path") or "mediainfo")
        try:
            ensure_tool(ffprobe, "FFprobe")
        except RuntimeError as exc:
            messagebox.showwarning("FFprobe não encontrado", str(exc))
            return

        self._files = files
        self._cancel.clear()
        self.generate_btn.configure(state="disabled")
        self.status_label.configure(text=f"Gerando MediaInfo de {len(files)} arquivo(s)...",
                                    text_color=FG_MUTED)
        self.log(f"MediaInfo: analisando {len(files)} arquivo(s)...")

        def on_progress(done: int, total: int, current: Path) -> None:
            self.after(0, lambda d=done, t=total, c=current: self._ui_progress(d, t, c))

        def work() -> tuple[str, str]:
            cli = find_mediainfo_cli(mediainfo_exe)
            if cli:
                note = f"MediaInfo CLI: {cli} (relatório idêntico ao programa MediaInfo)."
            else:
                note = ("MediaInfo CLI não encontrado — usando FFprobe no mesmo "
                        "formato (dados reais de cada faixa).")
            text = build_mediainfo_many(files, ffprobe=ffprobe,
                                        mediainfo_exe=mediainfo_exe, ffmpeg=ffmpeg,
                                        on_progress=on_progress, cancel=self._cancel)
            return text, note

        def done(text: str, note: str) -> None:
            self.generate_btn.configure(state="normal")
            self.log(note)
            self._set_output(text)
            summary = (f"MediaInfo gerado: {len(files)} arquivo(s), "
                       f"{len(text.splitlines())} linha(s).")
            self.status_label.configure(text=summary, text_color=FG)
            self.log(summary)
            self.app.db.add_history(
                "mediainfo", "ok",
                series=self.app.scan.series if (self.app.scan and not self._mode_is_movie()) else None,
                season=self.app.scan.season if (self.app.scan and not self._mode_is_movie()) else None,
                folder=str(media_dir), episode_count=len(files),
                details={"files": [f.name for f in files], "lines": len(text.splitlines())},
            )

        def on_error(exc: Exception) -> None:
            self.generate_btn.configure(state="normal")
            self.status_label.configure(text=f"Erro: {exc}", text_color="#e5484d")
            self.log(f"ERRO: {exc}")
            messagebox.showerror("MediaInfo", str(exc))

        def target() -> None:
            try:
                text, note = work()
            except Exception as exc:  # noqa: BLE001
                self.after(0, lambda e=exc: on_error(e))
                return
            self.after(0, lambda t=text, n=note: done(t, n))

        self._worker = threading.Thread(target=target, daemon=True)
        self._worker.start()

    def _ui_progress(self, done: int, total: int, current: Path) -> None:
        self.status_label.configure(
            text=f"[{done}/{total}] {current.name}", text_color=FG)

    def copy(self) -> None:
        if not self._text:
            messagebox.showinfo("Copiar", "Gere o MediaInfo primeiro.")
            return
        self.clipboard_clear()
        self.clipboard_append(self._text)
        self.log("MediaInfo copiado para a área de transferência.")
        self.status_label.configure(text="Copiado para a área de transferência.", text_color=FG)

    def save(self) -> None:
        if not self._text:
            messagebox.showinfo("Salvar", "Gere o MediaInfo primeiro.")
            return
        raw = self.path_var.get().strip()
        initial_dir = None
        initial_file = "MediaInfo.txt"
        if raw:
            p = Path(raw)
            base = p.parent if self._mode_is_movie() else p.parent
            if base.is_dir():
                initial_dir = str(base)
            if self._mode_is_movie():
                initial_file = f"{p.stem}.MediaInfo.txt"
            elif len(self._files) == 1:
                initial_file = f"{self._files[0].stem}.MediaInfo.txt"
            else:
                initial_file = f"{p.name}.MediaInfo.txt"
        path = filedialog.asksaveasfilename(
            title="Salvar MediaInfo",
            defaultextension=".txt",
            filetypes=[("Texto", "*.txt"), ("Todos os arquivos", "*")],
            initialdir=initial_dir,
            initialfile=initial_file,
        )
        if not path:
            return
        try:
            Path(path).write_text(self._text, encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("Erro ao salvar", str(exc))
            return
        self.log(f"MediaInfo salvo em: {path}")
        messagebox.showinfo("MediaInfo", f"Salvo em:\n{path}")
