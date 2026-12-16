"""Página de criação de torrent privado (padrão mktorrent -p -l 22 -a URL)."""
from __future__ import annotations

import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.torrent_creator import (
    DEFAULT_OUTPUT_DIRNAME,
    DEFAULT_PIECE_LENGTH,
    TorrentResult,
    build_mktorrent_command,
    create_torrent,
    verify_torrent,
)
from interface.widgets import ACCENT, BG, BG_CARD, FG, FG_MUTED, LogBox
from utils.helpers import human_size, sanitize_filename
from utils.validators import validate_piece_length, validate_tracker_url

PIECE_OPTIONS = {
    "4 MiB (2^22) — padrão": 1 << 22,
    "2 MiB (2^21)": 1 << 21,
    "1 MiB (2^20)": 1 << 20,
    "8 MiB (2^23)": 1 << 23,
    "512 KiB (2^19)": 1 << 19,
    "256 KiB (2^18)": 1 << 18,
}


class TorrentPage(ctk.CTkFrame):
    def __init__(self, master: ctk.CTkFrame, app) -> None:
        super().__init__(master, fg_color=BG, corner_radius=0)
        self.app = app
        self._worker: threading.Thread | None = None
        self._last_result: TorrentResult | None = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=24, pady=(20, 6), sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text="Criar torrent privado", font=("Segoe UI", 22, "bold"),
                     text_color=FG).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            header,
            text="Equivalente a: mktorrent -p -l 22 -a \"<tracker>\" "
                 "-o \"Torrents/<nome>.torrent\" \"<pasta da temporada>\". "
                 "Na pasta da temporada entram somente os episódios (vídeos); "
                 "filme é compartilhado como arquivo único, sem pasta.",
            text_color=FG_MUTED, justify="left", wraplength=900,
        ).grid(row=1, column=0, pady=(4, 0), sticky="w")

        # --- origem ---
        card = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        card.grid(row=1, column=0, padx=24, pady=8, sticky="ew")
        card.grid_columnconfigure(1, weight=1)
        card.grid_columnconfigure(3, weight=1)

        self.target_label = ctk.CTkLabel(card, text="Pasta a compartilhar", text_color=FG_MUTED)
        self.target_label.grid(row=0, column=0, padx=(16, 8), pady=10, sticky="w")
        self.target_var = ctk.StringVar()
        self.target_entry = ctk.CTkEntry(
            card, textvariable=self.target_var,
            placeholder_text="Ex.: .../Serie/Serie.S01.720p.WEB-DL.H.264.DUAL-Grupo")
        self.target_entry.grid(row=0, column=1, columnspan=2, padx=8, pady=10, sticky="ew")
        self.pick_btn = ctk.CTkButton(card, text="Selecionar pasta", width=130,
                                      command=self.pick_target)
        self.pick_btn.grid(row=0, column=3, padx=(8, 16), pady=10, sticky="e")

        ctk.CTkLabel(card, text="Nome do torrent", text_color=FG_MUTED).grid(
            row=1, column=0, padx=(16, 8), pady=8, sticky="w")
        self.name_var = ctk.StringVar()
        self.name_entry = ctk.CTkEntry(card, textvariable=self.name_var,
                                       placeholder_text="Serie.S01.720p.WEB-DL.H.264.DUAL-Grupo")
        self.name_entry.grid(row=1, column=1, padx=8, pady=8, sticky="ew")
        self.name_btn = ctk.CTkButton(card, text="Usar nome da pasta", width=130,
                                      command=self._use_folder_name)
        self.name_btn.grid(row=1, column=2, padx=8, pady=8, sticky="w")
        # O nome do torrent, em séries, é sempre o nome da pasta da temporada
        # (sem botão de sugestão a partir das tags).

        ctk.CTkLabel(card, text="Pasta de saída", text_color=FG_MUTED).grid(
            row=2, column=0, padx=(16, 8), pady=8, sticky="w")
        self.out_dir_var = ctk.StringVar(
            value=str(self.app.settings.get("torrent_output_dir", DEFAULT_OUTPUT_DIRNAME)))
        ctk.CTkEntry(card, textvariable=self.out_dir_var,
                     placeholder_text="Torrents (relativa à pasta acima) ou caminho absoluto").grid(
            row=2, column=1, columnspan=2, padx=8, pady=8, sticky="ew")
        self.out_preview = ctk.CTkLabel(card, text="", text_color=FG_MUTED)
        self.out_preview.grid(row=3, column=0, columnspan=4, padx=16, pady=(0, 10), sticky="w")
        self.out_dir_var.trace_add("write", lambda *_: self._update_previews())
        self.name_var.trace_add("write", lambda *_: self._update_previews())
        self.target_var.trace_add("write", lambda *_: self._on_target_changed())

        # --- tracker ---
        tracker = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        tracker.grid(row=2, column=0, padx=24, pady=8, sticky="ew")
        tracker.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(tracker, text="Tracker (announce URL)", text_color=FG_MUTED).grid(
            row=0, column=0, padx=(16, 8), pady=10, sticky="w")
        self.tracker_var = ctk.StringVar(value=str(self.app.settings.get("tracker_url", "") or ""))
        ctk.CTkEntry(tracker, textvariable=self.tracker_var,
                     placeholder_text="https://tracker.example/announce.php").grid(
            row=0, column=1, columnspan=3, padx=8, pady=10, sticky="ew")

        self.private_var = ctk.BooleanVar(value=bool(self.app.settings.get("torrent_private", True)))
        ctk.CTkCheckBox(tracker, text="Torrent privado (-p)", variable=self.private_var,
                        checkbox_width=18, checkbox_height=18).grid(
            row=1, column=1, padx=8, pady=(0, 12), sticky="w")

        ctk.CTkLabel(tracker, text="Piece length (-l)", text_color=FG_MUTED).grid(
            row=1, column=0, padx=(16, 8), pady=(0, 12), sticky="w")
        current_piece = int(self.app.settings.get("piece_length", DEFAULT_PIECE_LENGTH) or DEFAULT_PIECE_LENGTH)
        default_label = next((k for k, v in PIECE_OPTIONS.items() if v == current_piece),
                             list(PIECE_OPTIONS)[0])
        self.piece_var = ctk.StringVar(value=default_label)
        ctk.CTkOptionMenu(tracker, values=list(PIECE_OPTIONS), variable=self.piece_var,
                          width=220).grid(row=1, column=2, padx=8, pady=(0, 12), sticky="w")

        # --- ações ---
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=3, column=0, padx=24, pady=(2, 6), sticky="ew")
        self.create_btn = ctk.CTkButton(actions, text="Criar torrent", height=40,
                                        fg_color=ACCENT, command=self.create)
        self.create_btn.grid(row=0, column=0, padx=(0, 10))
        self.verify_btn = ctk.CTkButton(actions, text="Conferir metadados", height=40,
                                        fg_color="transparent", border_width=1,
                                        border_color="#3a3a42", command=self.verify_last)
        self.verify_btn.grid(row=0, column=1, padx=(0, 10))
        self.status_label = ctk.CTkLabel(actions, text="", text_color=FG_MUTED)
        self.status_label.grid(row=0, column=2, sticky="w")

        # --- resultado ---
        self.output_box = ctk.CTkTextbox(self, fg_color=BG_CARD, text_color=FG,
                                         font=("Consolas", 10), corner_radius=10, height=210)
        self.output_box.grid(row=4, column=0, padx=24, pady=6, sticky="nsew")
        self.output_box.insert("1.0", "Os metadados do torrent criado aparecerão aqui.\n")
        self.output_box.configure(state="disabled")

        self.logbox = LogBox(self, height=80)
        self.logbox.grid(row=5, column=0, padx=24, pady=(0, 18), sticky="ew")

    # ------------------------------------------------------------- helpers
    def log(self, message: str, level: str = "info") -> None:
        self.logbox.log(message, level)

    def _write_output(self, text: str) -> None:
        self.output_box.configure(state="normal")
        self.output_box.delete("1.0", "end")
        self.output_box.insert("1.0", text)
        self.output_box.configure(state="disabled")

    def reset_state(self) -> None:
        """Limpa alvo, nome, resultado e metadados da mídia anterior."""
        self.target_var.set("")
        self.name_var.set("")
        self._last_result = None
        self._write_output("Os metadados do torrent criado aparecerão aqui.\n")
        self.status_label.configure(text="", text_color=FG_MUTED)
        self.logbox.clear()

    def on_show(self) -> None:
        self._sync_media_type()
        if not self.target_var.get():
            scan = self.app.scan
            if scan is not None and not self.app.is_movie:
                self.target_var.set(str(scan.folder))
        self._update_previews()

    def _sync_media_type(self) -> None:
        if getattr(self, "target_label", None) is None:
            return
        if self.app.is_movie:
            self.target_label.configure(text="Arquivo do filme")
            self.target_entry.configure(placeholder_text="Ex.: .../Serie.S03E17.720p...DUAL-NoGroup.mkv")
            self.pick_btn.configure(text="Selecionar arquivo")
            # Filme: nome editável (padrão = nome do arquivo).
            self.name_entry.configure(state="normal")
            self.name_btn.configure(text="Usar nome do arquivo")
            self.name_btn.grid()
        else:
            self.target_label.configure(text="Pasta a compartilhar")
            self.target_entry.configure(
                placeholder_text="Ex.: .../Serie/Serie.S01.720p.WEB-DL.H.264.DUAL-Grupo")
            self.pick_btn.configure(text="Selecionar pasta")
            # Seriado: o nome do torrent é sempre o nome da pasta (não editável).
            self.name_entry.configure(state="disabled")
            self.name_btn.grid_remove()
            self._use_folder_name()

    def _on_target_changed(self) -> None:
        if not self.app.is_movie:
            self._use_folder_name()
        self._update_previews()

    def pick_target(self) -> None:
        if self.app.is_movie:
            path = filedialog.askopenfilename(
                title="Selecione o arquivo do filme",
                filetypes=[("Vídeo", "*.mkv *.mp4 *.avi *.mov *.m4v *.ts *.m2ts"),
                           ("Todos os arquivos", "*")],
            )
        else:
            path = filedialog.askdirectory(initialdir=self.target_var.get() or None,
                                           title="Selecione a pasta a compartilhar (temporada)")
        if path:
            self.target_var.set(path)
            self._use_folder_name()
            self._update_previews()

    def _use_folder_name(self) -> None:
        raw = self.target_var.get().strip()
        if raw:
            target = Path(raw)
            name = target.stem if target.is_file() else target.name
            self.name_var.set(sanitize_filename(name))

    def _effective_name(self) -> str:
        """Nome do torrent: em séries sempre o nome da pasta; filme, o campo/nome do arquivo."""
        raw = self.target_var.get().strip()
        target = Path(raw) if raw else None
        if not self.app.is_movie:
            return sanitize_filename(target.name) if target else ""
        if target is not None:
            return sanitize_filename(self.name_var.get().strip()
                                     or (target.stem if target.is_file() else target.name))
        return sanitize_filename(self.name_var.get().strip())

    def _resolve_output(self) -> Path:
        raw_out = self.out_dir_var.get().strip() or DEFAULT_OUTPUT_DIRNAME
        out_dir = Path(raw_out).expanduser()
        if not out_dir.is_absolute():
            target = self.target_var.get().strip()
            base = Path(target).parent if target else Path.cwd()
            out_dir = base / out_dir
        name = self._effective_name() or "torrent"
        return out_dir / f"{sanitize_filename(name)}.torrent"

    def _update_previews(self) -> None:
        label = getattr(self, "out_preview", None)
        if label is None:
            return
        if not self.target_var.get().strip():
            label.configure(text="Selecione o arquivo do filme." if self.app.is_movie
                            else "Selecione a pasta da temporada.")
            return
        label.configure(text=f"Torrent: {self._resolve_output()}")

    # ---------------------------------------------------------- criar
    def create(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        target = self.target_var.get().strip()
        if not target or not Path(target).exists():
            messagebox.showwarning(
                "Alvo inválido",
                "Selecione o arquivo do filme existente." if self.app.is_movie
                else "Selecione a pasta da temporada existente.")
            return
        tracker = self.tracker_var.get().strip()
        ok, msg = validate_tracker_url(tracker)
        if not ok:
            messagebox.showwarning("Tracker", msg)
            return
        piece_length = PIECE_OPTIONS.get(self.piece_var.get(), DEFAULT_PIECE_LENGTH)
        if not validate_piece_length(piece_length):
            messagebox.showerror("Piece length", "Valor inválido.")
            return

        target_path = Path(target)
        name = self._effective_name()
        if not name:
            name = "torrent"
        output = self._resolve_output()
        if output.exists() and not messagebox.askyesno(
            "Já existe", f"{output.name} já existe. Sobrescrever?"):
            self.log("Criação cancelada: arquivo .torrent já existe.")
            return

        self.app.settings.set("tracker_url", tracker)
        self.app.settings.set("piece_length", piece_length)
        self.app.settings.set("torrent_private", bool(self.private_var.get()))
        self.app.settings.set("torrent_output_dir", self.out_dir_var.get().strip() or DEFAULT_OUTPUT_DIRNAME)
        try:
            self.app.settings.save()
        except OSError as exc:
            self.log(f"AVISO: não foi possível salvar configurações: {exc}")

        self.create_btn.configure(state="disabled")
        self.status_label.configure(text="Calculando peças e criando torrent...", text_color=FG_MUTED)
        self.log(f"Criando torrent: {name}")

        def work() -> TorrentResult:
            return create_torrent(
                target, announce=tracker, name=name, output=output,
                private=bool(self.private_var.get()), piece_length=piece_length,
                include_aux=False, overwrite=True,
            )

        def done(result: TorrentResult) -> None:
            self.create_btn.configure(state="normal")
            self._last_result = result
            if result.status != "ok":
                self.status_label.configure(text=f"Erro: {result.message}", text_color="#e5484d")
                self.log(f"ERRO: {result.message}")
                messagebox.showerror("Torrent", result.message)
                return
            self.status_label.configure(
                text=f"Torrent criado: {result.torrent_path.name} "
                     f"({result.file_count} arquivos, {human_size(result.total_size)}, "
                     f"{result.piece_count} peças)", text_color=FG)
            self.log(f"Torrent criado em {result.torrent_path}")
            self._show_metadata(result)
            self.app.db.add_history(
                "torrent", "ok", torrent_name=result.torrent_path.name,
                folder=str(target), episode_count=result.file_count,
                details={"info_hash": result.info_hash, "name": result.name,
                         "announce": result.announce, "private": result.private,
                         "piece_length": result.piece_length, "total_size": result.total_size,
                         "backend": result.backend},
            )

        def on_error(exc: Exception) -> None:
            self.create_btn.configure(state="normal")
            self.status_label.configure(text=f"Erro: {exc}", text_color="#e5484d")
            messagebox.showerror("Erro", str(exc))

        self.app.run_async(work, done, on_error)

    def _show_metadata(self, result: TorrentResult) -> None:
        ok, problems, meta = verify_torrent(result.torrent_path)
        lines = [
            f"Arquivo        : {result.torrent_path}",
            f"Nome (root)    : {result.name}",
            f"Announce       : {result.announce}",
            f"Privado        : {'sim' if result.private else 'não'}",
            f"Piece length   : {result.piece_length} bytes "
            f"(2^{result.piece_length.bit_length() - 1})",
            f"Peças          : {result.piece_count}",
            f"Arquivos       : {result.file_count}",
            f"Tamanho total  : {human_size(result.total_size)} ({result.total_size} bytes)",
            f"info_hash      : {result.info_hash}",
            f"Backend        : {result.backend}",
            f"Verificação    : {'OK' if ok else '; '.join(problems)}",
            "",
            "Comando mktorrent equivalente:",
            build_mktorrent_command(
                name=result.name,
                announce=(result.announce if result.announce else ""),
                output=result.torrent_path.name,
                piece_length=result.piece_length,
                private=result.private,
            ),
        ]
        self._write_output("\n".join(lines))

    def verify_last(self) -> None:
        if self._last_result is None or not self._last_result.torrent_path.is_file():
            path = filedialog.askopenfilename(title="Escolha um .torrent",
                                              filetypes=[("Torrent", "*.torrent")])
            if not path:
                return
            torrent_path = Path(path)
        else:
            torrent_path = self._last_result.torrent_path
        try:
            ok, problems, meta = verify_torrent(torrent_path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Conferir torrent", str(exc))
            return
        lines = [
            f"Arquivo        : {meta['path']}",
            f"Nome (root)    : {meta['name']}",
            f"Announce       : {meta['announce']}",
            f"Privado        : {'sim' if meta['private'] else 'não'}",
            f"Piece length   : {meta['piece_length']} bytes",
            f"Peças          : {meta['piece_count']} (esperado {meta['expected_piece_count']})",
            f"Arquivos       : {meta['file_count']}",
            f"Tamanho total  : {human_size(meta['total_size'])}",
            f"info_hash      : {meta['info_hash']}",
            f"Verificação    : {'OK' if ok else '; '.join(problems)}",
        ]
        self._write_output("\n".join(lines))
        self.status_label.configure(text="Metadados conferidos." if ok else "Metadados com problemas.",
                                    text_color=FG if ok else "#e0a800")
        if not ok:
            self.log("Problemas: " + "; ".join(problems))
