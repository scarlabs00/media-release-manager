"""Página de configurações persistentes."""
from __future__ import annotations

from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.naming import infer_pattern, preset_names, preset_template, preview_example
from interface.widgets import ACCENT, BG, BG_CARD, FG, FG_MUTED
from utils.helpers import hidden_process_kwargs
from utils.validators import validate_piece_length, validate_tracker_url

FIELDS = [
    ("work_dir", "Diretório padrão de trabalho", "dir"),
    ("screenshots_dir", "Pasta de screenshots (relativa ou absoluta)", "text"),
    ("torrent_output_dir", "Pasta de torrents", "text"),
    ("naming_template", "Template de nomenclatura", "text"),
    ("folder_template", "Template da pasta da temporada", "text"),
    ("release_tags", "Tags de release padrão", "text"),
    ("screenshot_count", "Quantidade de screenshots", "int"),
    ("screenshot_quality", "Qualidade JPG (1-100; 100 = máxima, sem compressão extra)", "int"),
    ("screenshot_width", "Largura máx. das screenshots (px; 0 = resolução do vídeo)", "int"),
    ("torrent_private", "Torrent privado", "bool"),
    ("tracker_url", "URL do tracker", "text"),
    ("piece_length", "Piece length (bytes)", "int"),
    ("ffmpeg_path", "Executável FFmpeg", "file"),
    ("ffprobe_path", "Executável FFprobe", "file"),
    ("mediainfo_path", "Executável MediaInfo CLI (opcional; 'auto' detecta)", "file"),
    ("min_episode_bytes", "Tamanho mínimo de episódio (bytes; 0 = sem filtro)", "int"),
    ("dual_audio_tracks", "Idiomas de áudio exigidos quando DUAL", "int"),
]


class SettingsPage(ctk.CTkFrame):
    def __init__(self, master: ctk.CTkFrame, app) -> None:
        super().__init__(master, fg_color=BG, corner_radius=0)
        self.app = app
        self.vars: dict[str, ctk.Variable] = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(self, text="Configurações", font=("Segoe UI", 22, "bold"), text_color=FG).grid(
            row=0, column=0, padx=24, pady=(20, 8), sticky="w")

        scroll = ctk.CTkScrollableFrame(self, fg_color=BG_CARD, corner_radius=10)
        scroll.grid(row=1, column=0, padx=24, pady=8, sticky="nsew")
        scroll.grid_columnconfigure(1, weight=1)

        row = 0
        ctk.CTkLabel(scroll, text="Tema", text_color=FG_MUTED).grid(row=row, column=0, padx=16, pady=8, sticky="w")
        self.theme_var = ctk.StringVar(value=str(self.app.settings.get("theme", "dark")))
        ctk.CTkOptionMenu(scroll, values=["dark", "light", "system"], variable=self.theme_var,
                          width=160).grid(row=row, column=1, padx=8, pady=8, sticky="w")
        row += 1

        self.vars: dict[str, ctk.Variable] = {}
        for key, _label, kind in FIELDS:
            if kind == "bool":
                self.vars[key] = ctk.BooleanVar(value=bool(self.app.settings.get(key)))
            else:
                self.vars[key] = ctk.StringVar(value=str(self.app.settings.get(key, "")))

        row = self._build_naming_section(scroll, row)

        for key, label, kind in FIELDS:
            ctk.CTkLabel(scroll, text=label, text_color=FG_MUTED).grid(
                row=row, column=0, padx=16, pady=8, sticky="w")
            var = self.vars[key]
            if kind == "bool":
                ctk.CTkSwitch(scroll, variable=var, text="").grid(row=row, column=1, padx=8, pady=8, sticky="w")
            else:
                entry = ctk.CTkEntry(scroll, textvariable=var, width=420)
                entry.grid(row=row, column=1, padx=8, pady=8, sticky="ew")
                if kind in ("dir", "file"):
                    ctk.CTkButton(scroll, text="...", width=36,
                                  command=lambda v=var, k=kind: self._pick_path(v, k)).grid(
                        row=row, column=2, padx=(0, 8), pady=8)
                if key == "ffmpeg_path":
                    ctk.CTkButton(scroll, text="Testar FFmpeg/FFprobe", width=170,
                                  command=self._test_tools).grid(row=row, column=3, padx=(0, 16), pady=8)
            row += 1

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=2, column=0, padx=24, pady=(4, 20), sticky="ew")
        ctk.CTkButton(actions, text="Salvar configurações", height=40, fg_color=ACCENT,
                      command=self.save).grid(row=0, column=0, padx=(0, 12))
        ctk.CTkButton(actions, text="Restaurar padrões", fg_color="transparent",
                      border_width=1, border_color="#3a3a42",
                      command=self.reset).grid(row=0, column=1)

    def _build_naming_section(self, parent: ctk.CTkFrame, row: int) -> int:
        """Card de padrão de nomenclatura: presets, exemplo e prévia ao vivo."""
        ctk.CTkLabel(parent, text="Padrão de nomenclatura", text_color=FG,
                     font=("Segoe UI", 13, "bold")).grid(
            row=row, column=0, columnspan=3, padx=16, pady=(16, 2), sticky="w")
        row += 1

        ctk.CTkLabel(parent, text="Preset", text_color=FG_MUTED).grid(
            row=row, column=0, padx=16, pady=8, sticky="w")
        self.preset_var = ctk.StringVar(value=preset_names()[0])
        preset_menu = ctk.CTkOptionMenu(parent, values=preset_names(), variable=self.preset_var,
                                        width=260, command=self._on_preset)
        preset_menu.grid(row=row, column=1, padx=8, pady=8, sticky="w")
        row += 1

        ctk.CTkLabel(parent, text="Exemplo de nome final", text_color=FG_MUTED).grid(
            row=row, column=0, padx=16, pady=8, sticky="w")
        self.example_var = ctk.StringVar()
        ctk.CTkEntry(parent, textvariable=self.example_var,
                     placeholder_text="Serie.S01E07.1080p.WEB-DL.H.264.DUAL-Grupo.mp4"
                     ).grid(row=row, column=1, padx=8, pady=8, sticky="ew")
        ctk.CTkButton(parent, text="Usar este padrão", width=140, fg_color=ACCENT,
                      command=self._apply_example).grid(row=row, column=2, padx=(0, 16), pady=8)
        row += 1

        ctk.CTkLabel(parent, text="Prévia do padrão", text_color=FG_MUTED).grid(
            row=row, column=0, padx=16, pady=(4, 10), sticky="w")
        self.preview_label = ctk.CTkLabel(parent, text="", text_color=FG, justify="left",
                                          wraplength=520)
        self.preview_label.grid(row=row, column=1, columnspan=2, padx=8, pady=(4, 10), sticky="w")
        row += 1

        self.vars["naming_template"].trace_add("write", lambda *_: self._update_preview())
        self.vars["release_tags"].trace_add("write", lambda *_: self._update_preview())
        self._update_preview()
        return row

    def _on_preset(self, label: str) -> None:
        self.vars["naming_template"].set(preset_template(label))
        self._update_preview()

    def _apply_example(self) -> None:
        try:
            template, tags = infer_pattern(self.example_var.get())
        except ValueError as exc:
            messagebox.showwarning("Exemplo inválido", str(exc))
            return
        self.vars["naming_template"].set(template)
        self.vars["release_tags"].set(tags)
        self._update_preview()

    def _update_preview(self) -> None:
        label = getattr(self, "preview_label", None)
        if label is None:
            return
        try:
            text = preview_example(
                self.vars["naming_template"].get(),
                self.vars["release_tags"].get(),
                series="Serie", season=1, episode=7,
            )
            label.configure(text=text, text_color=FG)
        except ValueError as exc:
            label.configure(text=f"Padrão inválido: {exc}", text_color="#e5484d")

    def _pick_path(self, var: ctk.StringVar, kind: str = "dir") -> None:
        if kind == "file":
            path = filedialog.askopenfilename(
                title="Selecione o executável",
                filetypes=[("Executável", "*.exe"), ("Todos os arquivos", "*")],
            )
        else:
            path = filedialog.askdirectory()
        if not path:
            return
        var.set(path)
        # ao escolher o ffmpeg, preenche o ffprobe da mesma pasta se existir
        if kind == "file" and Path(path).stem.lower() == "ffmpeg":
            probe = Path(path).with_name("ffprobe" + Path(path).suffix)
            if probe.is_file() and "ffprobe_path" in self.vars:
                self.vars["ffprobe_path"].set(str(probe))

    def _test_tools(self) -> None:
        """Testa se FFmpeg/FFprobe (e o MediaInfo CLI, se houver) respondem."""
        import subprocess

        from core.media_probe import missing_tool_message, tool_path
        from core.mediainfo import find_mediainfo_cli
        results: list[str] = []
        ok_all = True
        for label, key in (("FFmpeg", "ffmpeg_path"), ("FFprobe", "ffprobe_path")):
            value = str(self.vars[key].get()).strip() or label.lower()
            resolved = tool_path(value)
            if not resolved:
                ok_all = False
                results.append(f"{label}: NÃO ENCONTRADO ({value})")
                continue
            try:
                proc = subprocess.run([resolved, "-version"], capture_output=True,
                                      text=True, encoding="utf-8", errors="replace", timeout=15,
                                      **hidden_process_kwargs())
                first = (proc.stdout or proc.stderr or "").splitlines()
                results.append(f"{label}: OK — {resolved} — {first[0][:60] if first else ''}")
            except (OSError, subprocess.SubprocessError) as exc:
                ok_all = False
                results.append(f"{label}: erro ao executar — {exc}")
        mi_value = str(self.vars["mediainfo_path"].get()).strip() or "mediainfo"
        mi_exe = find_mediainfo_cli(mi_value)
        if mi_exe:
            results.append(f"MediaInfo CLI: OK — {mi_exe} (relatório idêntico ao MediaInfo)")
        else:
            results.append("MediaInfo CLI: não encontrado — o relatório será gerado pelo "
                           "FFprobe no mesmo formato do MediaInfo.")
        if ok_all:
            messagebox.showinfo("FFmpeg", "\n".join(results))
        else:
            messagebox.showwarning(
                "FFmpeg", "\n".join(results) + "\n\n"
                + missing_tool_message(str(self.vars["ffmpeg_path"].get()).strip() or "ffmpeg"))

    def log(self, message: str, level: str = "info") -> None:
        pass

    def save(self) -> None:
        data = {"theme": self.theme_var.get()}
        errors: list[str] = []
        for key, label, kind in FIELDS:
            var = self.vars[key]
            if kind == "bool":
                data[key] = bool(var.get())
            elif kind == "int":
                raw = str(var.get()).strip()
                if not raw.isdigit():
                    errors.append(f"{label}: informe um número inteiro.")
                    continue
                data[key] = int(raw)
            else:
                data[key] = str(var.get()).strip()
        if errors:
            messagebox.showerror("Valores inválidos", "\n".join(errors))
            return
        if data.get("piece_length") is not None and not validate_piece_length(data["piece_length"]):
            messagebox.showerror("Piece length", "Use potência de 2 entre 16 KiB e 64 MiB (ex.: 4194304).")
            return
        if data.get("tracker_url"):
            ok, msg = validate_tracker_url(data["tracker_url"])
            if not ok:
                messagebox.showerror("Tracker", msg)
                return
        for key, value in data.items():
            self.app.settings.set(key, value)
        try:
            self.app.settings.save()
        except OSError as exc:
            messagebox.showerror("Erro", f"Não foi possível salvar: {exc}")
            return
        ctk.set_appearance_mode(str(data.get("theme", "dark")))
        messagebox.showinfo("Configurações", "Configurações salvas com sucesso.")

    def reset(self) -> None:
        if not messagebox.askyesno("Restaurar", "Restaurar todas as configurações padrão?"):
            return
        self.app.settings.reset()
        messagebox.showinfo("Restaurar", "Padrões restaurados. Reabra a página para recarregar.")
