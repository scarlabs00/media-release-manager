"""Página de screenshots: séries (episódios sorteados) e filmes (tempos sorteados).

Sempre grava em pasta própria (fora da pasta da mídia); nada é criado dentro
da pasta da série/filme. Permite escolher intervalo (slider de duas pontas),
quantidade de imagens, ver/editar episódios sorteados (série) ou minutos (filme).
"""
from __future__ import annotations

import os
import random
import subprocess
import sys
import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.media_probe import ensure_tool
from core.remuxer import probe_duration
from core.screenshot_generator import (
    ScreenshotResult,
    ensure_outside_media,
    format_time_text,
    generate_screenshots,
    name_prefix_for,
    output_dir_for,
    parse_time_text,
    plan_shot_episodes,
    resolve_screenshots_root,
    stratified_positions,
)
from core.scanner import scan_folder
from interface.widgets import ACCENT, BG, BG_CARD, FG, FG_MUTED, LogBox, RangeSlider, UiQueue
from utils.helpers import VIDEO_EXTENSIONS

try:
    from PIL import Image
except ImportError:  # Pillow é opcional para a galeria
    Image = None  # type: ignore[assignment]

THUMB_SIZE = (240, 135)
MAX_SHOTS = 30


class ScreenshotsPage(ctk.CTkFrame):
    def __init__(self, master: ctk.CTkFrame, app) -> None:
        super().__init__(master, fg_color=BG, corner_radius=0)
        self.app = app
        self._cancel = threading.Event()
        self._worker: threading.Thread | None = None
        self._ui = UiQueue(self)
        self._image_refs: list[ctk.CTkImage] = []
        self._results: list[ScreenshotResult] = []
        self._episodes: list[Path] = []
        self._movie_path: Path | None = None
        self._movie_duration: float | None = None
        self._gallery_slots: list[ctk.CTkButton] = []
        self._slot_results: list[ScreenshotResult | None] = []
        self._plan_mode: str | None = None
        self._series_choices: list[ctk.StringVar] = []
        self._movie_times: list[ctk.StringVar] = []
        self._plan_widgets: list[ctk.CTkBaseClass] = []

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(6, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=24, pady=(20, 6), sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text="Screenshots", font=("Segoe UI", 22, "bold"),
                     text_color=FG).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            header,
            text="Escolha o intervalo de tempo (slider de duas pontas) e quantas imagens. "
                 "Séries: sorteia episódios e você pode trocar cada escolha. Filmes: sorteia "
                 "minutos e você pode editar cada tempo. As imagens vão para uma pasta separada "
                 "— nada é criado na pasta da série ou do filme.",
            text_color=FG_MUTED, justify="left", wraplength=900,
        ).grid(row=1, column=0, pady=(4, 0), sticky="w")

        # --- configuração ---
        card = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        card.grid(row=1, column=0, padx=24, pady=6, sticky="ew")
        card.grid_columnconfigure(1, weight=1)
        card.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(card, text="Tipo", text_color=FG_MUTED).grid(
            row=0, column=0, padx=(16, 8), pady=10, sticky="w")
        self.mode_var = ctk.StringVar(value="Série (pasta)")
        ctk.CTkSegmentedButton(card, values=["Série (pasta)", "Filme (arquivo)"],
                               variable=self.mode_var, command=self._on_mode_change).grid(
            row=0, column=1, padx=8, pady=10, sticky="w")

        ctk.CTkLabel(card, text="Série / arquivo", text_color=FG_MUTED).grid(
            row=1, column=0, padx=(16, 8), pady=6, sticky="w")
        self.path_var = ctk.StringVar(value=str(self.app.settings.get("work_dir", "") or ""))
        ctk.CTkEntry(card, textvariable=self.path_var,
                     placeholder_text="Pasta da temporada (série) ou arquivo do filme").grid(
            row=1, column=1, padx=8, pady=6, sticky="ew")
        self.pick_btn = ctk.CTkButton(card, text="Selecionar pasta", width=140,
                                      command=self.pick_path)
        self.pick_btn.grid(row=1, column=2, padx=(8, 16), pady=6, sticky="e")

        ctk.CTkLabel(card, text="Nome exibido", text_color=FG_MUTED).grid(
            row=2, column=0, padx=(16, 8), pady=6, sticky="w")
        self.name_var = ctk.StringVar()
        ctk.CTkEntry(card, textvariable=self.name_var,
                     placeholder_text="Preenchido automaticamente (ou edite)").grid(
            row=2, column=1, columnspan=2, padx=8, pady=6, sticky="ew")

        ctk.CTkLabel(card, text="Temporada", text_color=FG_MUTED).grid(
            row=3, column=0, padx=(16, 8), pady=6, sticky="w")
        self.season_var = ctk.StringVar()
        ctk.CTkEntry(card, textvariable=self.season_var, width=70).grid(
            row=3, column=1, padx=8, pady=6, sticky="w")

        ctk.CTkLabel(card, text="Quantidade de imagens", text_color=FG_MUTED).grid(
            row=3, column=2, padx=(8, 6), pady=6, sticky="e")
        self.count_var = ctk.StringVar(
            value=str(self.app.settings.get("screenshot_count", 6) or 6))
        ctk.CTkEntry(card, textvariable=self.count_var, width=60).grid(
            row=3, column=3, padx=(0, 16), pady=6, sticky="w")
        card.grid_columnconfigure(3, weight=0)

        # intervalo de tempo (duas pontas)
        ctk.CTkLabel(card, text="Intervalo de tempo", text_color=FG_MUTED).grid(
            row=4, column=0, padx=(16, 8), pady=(4, 8), sticky="w")
        start = max(0.0, min(100.0, float(self.app.settings.get("screenshot_range_start", 10))))
        end = max(0.0, min(100.0, float(self.app.settings.get("screenshot_range_end", 90))))
        self.range_slider = RangeSlider(card, values=(start, end), minimum=0, maximum=100,
                                        command=self._on_range_change)
        self.range_slider.grid(row=4, column=1, columnspan=2, padx=8, pady=(4, 8), sticky="ew")
        self.range_label = ctk.CTkLabel(card, text="", text_color=FG_MUTED)
        self.range_label.grid(row=4, column=3, padx=(0, 16), pady=(4, 8), sticky="w")

        # destino
        dest = ctk.CTkFrame(card, fg_color="transparent")
        dest.grid(row=5, column=0, columnspan=4, padx=10, pady=(2, 8), sticky="ew")
        dest.grid_columnconfigure(2, weight=1)
        ctk.CTkLabel(dest, text="Pasta dos screenshots (relativa = acima da mídia)",
                     text_color=FG_MUTED).grid(
            row=0, column=0, padx=(6, 8), sticky="w")
        self.root_var = ctk.StringVar(value=str(self.app.settings.get("screenshots_dir", "screenshots")))
        ctk.CTkEntry(dest, textvariable=self.root_var).grid(row=0, column=1, columnspan=2,
                                                            padx=8, sticky="ew")
        ctk.CTkButton(dest, text="...", width=36,
                      command=lambda: self._pick_dir(self.root_var)).grid(row=0, column=3, padx=(0, 8))
        ctk.CTkButton(dest, text="Padrão (ao lado)", width=150, fg_color="transparent",
                      border_width=1, border_color="#3a3a42",
                      command=lambda: self.root_var.set("screenshots")).grid(
            row=0, column=4, padx=(0, 8))
        self.dest_preview = ctk.CTkLabel(card, text="", text_color=FG_MUTED, justify="left")
        self.dest_preview.grid(row=6, column=0, columnspan=4, padx=16, pady=(0, 8), sticky="w")

        self.path_var.trace_add("write", lambda *_: self._update_dest_preview())
        self.root_var.trace_add("write", lambda *_: self._update_dest_preview())
        self.name_var.trace_add("write", lambda *_: self._update_dest_preview())
        self.season_var.trace_add("write", lambda *_: self._update_dest_preview())
        self.mode_var.trace_add("write", lambda *_: self._update_dest_preview())
        self.count_var.trace_add("write", lambda *_: self._on_count_change())

        # --- plano de capturas (episódios ou minutos) ---
        plan_card = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=10)
        plan_card.grid(row=2, column=0, padx=24, pady=6, sticky="ew")
        plan_card.grid_columnconfigure(0, weight=1)
        self.plan_title = ctk.CTkLabel(plan_card, text="Capturas planejadas",
                                       text_color=FG, font=("Segoe UI", 12, "bold"))
        self.plan_title.grid(row=0, column=0, padx=(16, 8), pady=(8, 2), sticky="w")
        self.resample_btn = ctk.CTkButton(plan_card, text="Sortear novamente", width=150,
                                          fg_color="transparent", border_width=1,
                                          border_color="#3a3a42", command=self.randomize_plan)
        self.resample_btn.grid(row=0, column=1, padx=(0, 16), pady=(8, 2), sticky="e")
        self.plan_hint = ctk.CTkLabel(
            plan_card, text="", text_color=FG_MUTED, justify="left")
        self.plan_hint.grid(row=1, column=0, columnspan=2, padx=16, pady=(0, 4), sticky="w")
        self.plan_scroll = ctk.CTkScrollableFrame(plan_card, height=120, fg_color=BG)
        self.plan_scroll.grid(row=2, column=0, columnspan=2, padx=16, pady=(0, 10), sticky="ew")
        self.plan_scroll.grid_columnconfigure(1, weight=1)

        # --- ações ---
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=3, column=0, padx=24, pady=(2, 2), sticky="ew")
        self.generate_btn = ctk.CTkButton(actions, text="Gerar screenshots", height=40,
                                          fg_color=ACCENT, command=self.start)
        self.generate_btn.grid(row=0, column=0, padx=(0, 10))
        self.cancel_btn = ctk.CTkButton(actions, text="Cancelar", height=40, state="disabled",
                                        fg_color="transparent", border_width=1,
                                        border_color="#3a3a42", command=self.cancel)
        self.cancel_btn.grid(row=0, column=1, padx=(0, 10))
        self.regen_btn = ctk.CTkButton(actions, text="Gerar novamente", height=40,
                                       fg_color="transparent", border_width=1,
                                       border_color="#3a3a42", command=self.start)
        self.regen_btn.grid(row=0, column=2)

        # --- progresso ---
        self.progress = ctk.CTkProgressBar(self, height=10, progress_color=ACCENT)
        self.progress.set(0)
        self.progress.grid(row=4, column=0, padx=24, pady=(2, 2), sticky="ew")
        self.status_label = ctk.CTkLabel(self, text="Selecione uma série ou filme.",
                                         text_color=FG_MUTED)
        self.status_label.grid(row=5, column=0, padx=26, pady=(0, 2), sticky="w")

        # --- galeria ---
        self.gallery = ctk.CTkScrollableFrame(self, fg_color=BG_CARD, corner_radius=10)
        self.gallery.grid(row=6, column=0, padx=24, pady=4, sticky="nsew")
        for col in range(3):
            self.gallery.grid_columnconfigure(col, weight=1)

        self.logbox = LogBox(self, height=70)
        self.logbox.grid(row=7, column=0, padx=24, pady=(0, 14), sticky="ew")

        self._ensure_gallery_slots(self._count())
        self._update_range_label()

    # ------------------------------------------------------------- helpers
    def log(self, message: str, level: str = "info") -> None:
        self.logbox.log(message, level)

    def _count(self) -> int:
        raw = self.count_var.get().strip()
        try:
            value = int(raw)
        except ValueError:
            value = 6
        return max(1, min(MAX_SHOTS, value))

    def _range_fractions(self) -> tuple[float, float]:
        lo, hi = self.range_slider.get()
        lo = max(0.0, min(99.0, lo))
        hi = max(lo + 1.0, min(100.0, hi))
        return lo / 100.0, hi / 100.0

    def _update_range_label(self) -> None:
        lo, hi = self.range_slider.get()
        text = f"{lo:.0f}% – {hi:.0f}%"
        if self._mode_is_movie() and self._movie_duration:
            lo_s = self._movie_duration * lo / 100.0
            hi_s = self._movie_duration * hi / 100.0
            text += f"  ({format_time_text(lo_s)} – {format_time_text(hi_s)})"
        self.range_label.configure(text=text)

    def _on_range_change(self, _lo: float, _hi: float) -> None:
        self._update_range_label()
        # em filmes, mantém os minutos sorteados coerentes com o novo intervalo
        if self._mode_is_movie() and self._movie_duration:
            self._fill_movie_times(resample=True)

    def _on_count_change(self) -> None:
        if not hasattr(self, "gallery"):
            return
        count = self._count()
        self._ensure_gallery_slots(count)
        if self._plan_mode is not None:
            self._rebuild_plan_rows(resample=False)

    def reset_state(self) -> None:
        """Limpa caminho, plano de capturas e galeria da mídia anterior."""
        if self._worker and self._worker.is_alive():
            self._cancel.set()
        self.path_var.set("")
        self.name_var.set("")
        self.season_var.set("")
        self._episodes = []
        self._movie_path = None
        self._movie_duration = None
        self._results = []
        self._plan_mode = None
        self._clear_plan_widgets()
        self._clear_gallery()
        self.mode_var.set("Filme (arquivo)" if self.app.is_movie else "Série (pasta)")
        self._on_mode_change()
        self._clear_plan_widgets()
        self._plan_mode = None
        self.plan_hint.configure(
            text="Selecione a pasta da temporada para listar os episódios."
            if not self.app.is_movie else "Selecione o arquivo do filme.")
        self.progress.set(0)
        self.status_label.configure(text="Selecione uma série ou filme.", text_color=FG_MUTED)
        self.logbox.clear()
        self._update_dest_preview()
        self._update_range_label()

    def on_show(self) -> None:
        scan = self.app.scan
        if self.app.is_movie and not self.path_var.get():
            self.mode_var.set("Filme (arquivo)")
            self._on_mode_change()
        if scan is not None and not self.path_var.get() and not self.app.is_movie:
            self.path_var.set(str(scan.folder))
            self.name_var.set(scan.series or "")
            self.season_var.set(str(scan.season) if scan.season is not None else "")
        self._update_dest_preview()
        self._update_range_label()
        self._ensure_plan_ready()

    def _mode_is_movie(self) -> bool:
        return self.mode_var.get().startswith("Filme")

    def _on_mode_change(self, _value: str | None = None) -> None:
        movie = self._mode_is_movie()
        self.pick_btn.configure(text="Selecionar filme" if movie else "Selecionar pasta")
        self.season_var.configure(state="disabled" if movie else "normal")
        self._update_range_label()
        self._update_dest_preview()
        self._rebuild_plan_rows(resample=True)

    def pick_path(self) -> None:
        if self._mode_is_movie():
            path = filedialog.askopenfilename(
                title="Selecione o filme",
                filetypes=[("Vídeos", " ".join(f"*{e}" for e in sorted(VIDEO_EXTENSIONS)))])
            if path:
                self.path_var.set(path)
                p = Path(path)
                self.name_var.set(p.stem)
                self._load_movie(p)
        else:
            path = filedialog.askdirectory(initialdir=self.path_var.get() or None)
            if path:
                self.path_var.set(path)
                self._load_series(path)
        self._update_dest_preview()
        self._update_range_label()

    def _pick_dir(self, var: ctk.StringVar) -> None:
        path = filedialog.askdirectory(initialdir=var.get() or None)
        if path:
            var.set(path)
            self._update_dest_preview()

    def _load_movie(self, path: Path) -> None:
        self._movie_path = path
        self._episodes = [path]
        ffprobe = str(self.app.settings.get("ffprobe_path") or "ffprobe")
        try:
            self._movie_duration = probe_duration(path, ffprobe)
        except Exception:  # noqa: BLE001
            self._movie_duration = None
        self._rebuild_plan_rows(resample=True)
        if self._movie_duration:
            self.status_label.configure(
                text=f"Filme: {path.name} ({format_time_text(self._movie_duration)})")
            self.log(f"Filme carregado: {path.name} — duração "
                     f"{format_time_text(self._movie_duration)}")
        else:
            self.status_label.configure(text=f"Filme: {path.name} (duração não identificada)")
            self.log(f"AVISO: não foi possível obter a duração de {path.name}")

    def _load_series(self, folder: str) -> None:
        try:
            scan = scan_folder(folder, min_size=int(self.app.settings.get("min_episode_bytes", 0) or 0))
        except (OSError, NotADirectoryError) as exc:
            messagebox.showerror("Erro", str(exc))
            return
        self.app.scan = scan
        self._episodes = [e.path for e in scan.episodes]
        self.name_var.set(scan.series or "")
        self.season_var.set(str(scan.season) if scan.season is not None else "")
        self._rebuild_plan_rows(resample=True)
        self.status_label.configure(text=f"{len(self._episodes)} episódio(s) em {folder}")
        self.log(f"Temporada carregada: {scan.series or '?'} S{scan.season or '?'} "
                 f"({len(self._episodes)} episódios)")

    def _media_base_dir(self) -> Path | None:
        """Pasta um nível acima da mídia (temporada ou pasta do filme)."""
        raw = self.path_var.get().strip()
        if not raw:
            return None
        p = Path(raw)
        if self._mode_is_movie():
            return p.parent.parent if p.parent != p else p.parent
        return p.parent

    def _screenshots_root(self) -> Path:
        return resolve_screenshots_root(self.root_var.get(), base_dir=self._media_base_dir())

    def _update_dest_preview(self) -> None:
        label = getattr(self, "dest_preview", None)
        if label is None:
            return
        try:
            root = self._screenshots_root()
            movie = self._mode_is_movie()
            count = self._count()
            if movie:
                name = self.name_var.get().strip() or "Filme"
                out = output_dir_for(root, movie=name)
                prefix = name_prefix_for(movie=name)
            else:
                name = self.name_var.get().strip() or "Serie"
                season_txt = self.season_var.get().strip()
                season = int(season_txt) if season_txt.isdigit() else None
                out = output_dir_for(root, series=name, season=season)
                prefix = name_prefix_for(series=name, season=season)
            label.configure(
                text=f"Será salvo em: {out}   ({prefix}-01.jpg … {prefix}-{count:02d}.jpg)",
                text_color=FG_MUTED)
        except (OSError, ValueError) as exc:
            label.configure(text=str(exc), text_color="#e5484d")

    # ------------------------------------------------------- plano de capturas
    def _clear_plan_widgets(self) -> None:
        for widget in self._plan_widgets:
            widget.destroy()
        self._plan_widgets.clear()
        self._series_choices = []
        self._movie_times = []

    def _rebuild_plan_rows(self, *, resample: bool = False) -> None:
        if not hasattr(self, "plan_scroll"):
            return
        movie = self._mode_is_movie()
        count = self._count()
        if self._plan_mode != self.mode_var.get():
            resample = True
        self._clear_plan_widgets()
        self._plan_mode = self.mode_var.get()
        self.plan_scroll.grid_columnconfigure(1, weight=1)

        if movie:
            self.plan_title.configure(text="Minutos sorteados por imagem (editável)")
            self.plan_hint.configure(
                text="Edite no formato MM:SS ou em minutos (ex.: 12.5). "
                     "Use 'Sortear novamente' ou mude o intervalo para sortear outros tempos.")
            self.resample_btn.configure(text="Sortear tempos")
            path_txt = self.path_var.get().strip()
            if path_txt and (self._movie_path is None
                             or Path(path_txt) != self._movie_path):
                p = Path(path_txt)
                if p.is_file():
                    self._load_movie(p)
                    return
            self._fill_movie_times(resample=True)
        else:
            self.plan_title.configure(text="Episódios sorteados por imagem (editável)")
            self.plan_hint.configure(
                text="Cada imagem usa o episódio escolhido no menu; ajuste como quiser e "
                     "use 'Sortear novamente' para sortear outra combinação.")
            self.resample_btn.configure(text="Sortear episódios")
            folder_txt = self.path_var.get().strip()
            if folder_txt and Path(folder_txt).is_dir() and not self._episodes:
                self._load_series(folder_txt)
                return
            self._fill_series_choices(resample=True)

    def _ensure_plan_ready(self) -> None:
        if self._plan_mode != self.mode_var.get() or (
                self._mode_is_movie() and len(self._movie_times) != self._count()) or (
                not self._mode_is_movie() and len(self._series_choices) != self._count()):
            self._rebuild_plan_rows(resample=True)
        self._update_plan_header()

    def _fill_series_choices(self, *, resample: bool = False) -> None:
        count = self._count()
        files = list(self._episodes)
        previous = [v.get() for v in self._series_choices]
        if not files:
            self._series_choices = []
            self._plan_hint.configure(text="Selecione a pasta da temporada para listar os episódios.")
            return
        rng = random.Random()
        picks = plan_shot_episodes(files, count, rng)
        names = [p.name for p in picks]
        if resample:
            chosen = names
        else:
            valid = {p.name for p in files}
            kept = [name for name in previous[:count] if name in valid]
            chosen = kept + names[len(kept):]
        options = [p.name for p in sorted(files, key=lambda p: p.name.lower())]
        for idx in range(count):
            var = ctk.StringVar(value=chosen[idx] if idx < len(chosen) else options[0])
            self._series_choices.append(var)
            lbl = ctk.CTkLabel(self.plan_scroll, text=f"Imagem {idx + 1:02d}",
                               text_color=FG_MUTED, width=90, anchor="w")
            lbl.grid(row=idx, column=0, padx=(4, 8), pady=3, sticky="w")
            menu = ctk.CTkOptionMenu(self.plan_scroll, values=options, variable=var,
                                     width=460, dynamic_resizing=False)
            menu.grid(row=idx, column=1, padx=4, pady=3, sticky="w")
            self._plan_widgets.extend([lbl, menu])
        self._update_plan_header()

    def _fill_movie_times(self, *, resample: bool = False) -> None:
        count = self._count()
        previous = [v.get() for v in self._movie_times]
        self._clear_plan_widgets()
        duration = self._movie_duration
        lo, hi = self._range_fractions()
        times: list[float] = []
        if duration and duration > 0:
            rng = random.Random()
            times = stratified_positions(count, duration, rng, lo, hi)
        for idx in range(count):
            if not resample and idx < len(previous):
                value = previous[idx]
            elif idx < len(times):
                value = format_time_text(times[idx])
            else:
                value = "00:00"
            var = ctk.StringVar(value=value)
            self._movie_times.append(var)
            lbl = ctk.CTkLabel(self.plan_scroll, text=f"Imagem {idx + 1:02d}",
                               text_color=FG_MUTED, width=90, anchor="w")
            lbl.grid(row=idx, column=0, padx=(4, 8), pady=3, sticky="w")
            entry = ctk.CTkEntry(self.plan_scroll, textvariable=var, width=110)
            entry.grid(row=idx, column=1, padx=4, pady=3, sticky="w")
            hint = ctk.CTkLabel(
                self.plan_scroll,
                text=("MM:SS (minuto sorteado)" if duration
                      else "informe o tempo (duração não detectada)"),
                text_color=FG_MUTED)
            hint.grid(row=idx, column=2, padx=8, pady=3, sticky="w")
            self._plan_widgets.extend([lbl, entry, hint])
        self._update_plan_header()

    def _update_plan_header(self) -> None:
        if getattr(self, "plan_scroll", None) is None:
            return
        count = self._count()
        lo, hi = self.range_slider.get()
        self.plan_scroll.grid_columnconfigure(1, weight=0)
        self.plan_scroll.grid_columnconfigure(2, weight=1)
        if self._mode_is_movie():
            dur = (f" | duração {format_time_text(self._movie_duration)}"
                   if self._movie_duration else "")
            self.status_label.configure(
                text=f"{count} imagem(ns) | intervalo {lo:.0f}%–{hi:.0f}%{dur}",
                text_color=FG_MUTED)

    def randomize_plan(self) -> None:
        self._rebuild_plan_rows(resample=True)
        self.log("Plano de capturas sorteado novamente.")
        self._update_range_label()

    # ------------------------------------------------------------- execução
    def start(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        movie = self._mode_is_movie()
        raw_path = self.path_var.get().strip()
        if not raw_path:
            messagebox.showwarning("Seleção", "Selecione a pasta da série ou o arquivo do filme.")
            return
        count_raw = self.count_var.get().strip()
        if not count_raw.isdigit() or not (1 <= int(count_raw) <= MAX_SHOTS):
            messagebox.showwarning(
                "Quantidade", f"Informe um número de imagens entre 1 e {MAX_SHOTS}.")
            return
        count = int(count_raw)
        lo_frac, hi_frac = self._range_fractions()
        if hi_frac - lo_frac < 0.01:
            messagebox.showwarning("Intervalo", "Escolha um intervalo de tempo válido.")
            return

        shot_plan: list[tuple[Path, float | None]] = []
        if movie:
            media_file = Path(raw_path)
            if not media_file.is_file():
                messagebox.showwarning("Arquivo inválido", "Selecione um arquivo de vídeo existente.")
                return
            if self._movie_path != media_file or self._movie_duration is None:
                self._load_movie(media_file)
            media_dir = media_file.parent
            files = [media_file]
            title = self.name_var.get().strip() or media_file.stem
            season = None
            self._ensure_plan_ready()
            for idx in range(count):
                text = self._movie_times[idx].get() if idx < len(self._movie_times) else ""
                try:
                    seconds = parse_time_text(text, self._movie_duration)
                except ValueError as exc:
                    messagebox.showwarning("Tempo inválido",
                                           f"Imagem {idx + 1:02d}: {exc}")
                    return
                shot_plan.append((media_file, seconds))
        else:
            media_dir = Path(raw_path)
            if not media_dir.is_dir():
                messagebox.showwarning("Pasta inválida", "Selecione uma pasta existente.")
                return
            if not self._episodes or self._episodes[0].parent.resolve() != media_dir.resolve():
                self._load_series(str(media_dir))
            if not self._episodes:
                messagebox.showwarning("Sem episódios", "Nenhum episódio reconhecido na pasta.")
                return
            files = list(self._episodes)
            title = self.name_var.get().strip()
            if not title:
                messagebox.showwarning("Nome", "Informe o nome da série/filme.")
                return
            season_txt = self.season_var.get().strip()
            if not season_txt.isdigit():
                messagebox.showwarning("Temporada", "Informe o número da temporada.")
                return
            season = int(season_txt)
            self._ensure_plan_ready()
            by_name = {p.name: p for p in self._episodes}
            for idx in range(count):
                name = self._series_choices[idx].get() if idx < len(self._series_choices) else ""
                chosen = by_name.get(name)
                if chosen is None:
                    messagebox.showwarning(
                        "Episódio inválido",
                        f"Imagem {idx + 1:02d}: selecione um episódio válido.")
                    return
                shot_plan.append((chosen, None))

        root = resolve_screenshots_root(self.root_var.get(),
                                        base_dir = media_dir.parent)
        try:
            ensure_outside_media(root, media_dir)
            out_dir = (output_dir_for(root, movie=title) if movie
                       else output_dir_for(root, series=title, season=season))
            ensure_outside_media(out_dir, media_dir)
        except ValueError as exc:
            messagebox.showerror("Destino inválido", str(exc))
            return

        if movie:
            plan_summary = ", ".join(format_time_text(t or 0.0) for _, t in shot_plan)
            origin = f"filme {files[0].name}"
        else:
            names = [p.name for p, _ in shot_plan]
            unique = list(dict.fromkeys(names))
            extra = f" ({len(unique)} episódio(s) distintos)" if len(unique) < len(names) else ""
            plan_summary = "\n".join(f"{i:02d}. {n}" for i, n in enumerate(names, start=1))
            origin = f"{len(unique)} episódio(s) distintos{extra}"

        if not messagebox.askyesno(
            "Confirmar",
            f"Gerar {count} screenshots?\n\nSaída: {out_dir}\n"
            f"Intervalo: {lo_frac * 100:.0f}% – {hi_frac * 100:.0f}%\n"
            f"Origem: {origin}\n\n"
            + (f"Minutos: {plan_summary}" if movie else f"Episódios:\n{plan_summary}")
            + "\n\nNada será gravado na pasta da mídia."
        ):
            return

        # persiste preferências do usuário
        for key, value in (("screenshot_count", count),
                           ("screenshot_range_start", self.range_slider.get()[0]),
                           ("screenshot_range_end", self.range_slider.get()[1])):
            self.app.settings.set(key, value)
        try:
            self.app.settings.save()
        except OSError as exc:
            self.log(f"AVISO: não foi possível salvar configurações: {exc}")

        self._cancel.clear()
        self.progress.set(0)
        self.generate_btn.configure(state="disabled")
        self.regen_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self._clear_gallery()

        ffmpeg = str(self.app.settings.get("ffmpeg_path") or "ffmpeg")
        ffprobe = str(self.app.settings.get("ffprobe_path") or "ffprobe")
        try:
            ensure_tool(ffmpeg, "FFmpeg")
            ensure_tool(ffprobe, "FFprobe")
        except RuntimeError as exc:
            self.generate_btn.configure(state="normal")
            self.regen_btn.configure(state="normal")
            self.cancel_btn.configure(state="disabled")
            self.log("FFmpeg/FFprobe não encontrado.")
            messagebox.showwarning("FFmpeg não encontrado", str(exc))
            return
        width = int(self.app.settings.get("screenshot_width", 0) or 0)
        quality = int(self.app.settings.get("screenshot_quality", 100) or 100)
        prefix = (name_prefix_for(movie=title) if movie
                  else name_prefix_for(series=title, season=season))

        def on_progress(done: int, total: int, message: str) -> None:
            self._ui.post(self._ui_progress, done, total, message)

        def work() -> list[ScreenshotResult]:
            return generate_screenshots(
                files, out_dir, count=count, quality=quality, width=width,
                ffmpeg=ffmpeg, ffprobe=ffprobe, name_prefix=prefix,
                on_progress=on_progress, cancel=self._cancel,
                range_start=lo_frac, range_end=hi_frac, shot_plan=shot_plan,
            )

        def finish(results: list[ScreenshotResult]) -> None:
            self._results = results
            ok = [r for r in results if r.status == "ok"]
            cancelled = sum(1 for r in results if r.status == "cancelled")
            errors = [r for r in results if r.status == "error"]
            self.generate_btn.configure(state="normal")
            self.regen_btn.configure(state="normal")
            self.cancel_btn.configure(state="disabled")
            self.progress.set(1.0 if not cancelled else 0.0)
            summary = f"{len(ok)} screenshot(s) gerado(s) em {out_dir}"
            if cancelled:
                summary += f" | {cancelled} cancelado(s)"
            if errors:
                summary += f" | {len(errors)} erro(s)"
            self.status_label.configure(text=summary,
                                        text_color=FG if not errors else "#e0a800")
            self.log(summary)
            for r in results:
                if r.status == "error":
                    self.log(f"ERRO: {r.source.name if r.source else '?'}: {r.message}")
                elif r.message:
                    self.log(f"AVISO: {r.path.name}: {r.message}")
            self._fill_gallery(ok)
            self.app.db.add_history(
                "screenshots", "ok" if not errors else "partial",
                series=title if not movie else None, season=season, folder=str(media_dir),
                episode_count=len(ok),
                details=[{"path": str(r.path), "source": str(r.source) if r.source else None,
                          "timestamp": round(r.timestamp, 2), "status": r.status} for r in results],
                errors=[f"{r.path.name}: {r.message}" for r in results if r.message],
            )
            if errors:
                messagebox.showwarning("Screenshots com erros",
                                       "\n".join(r.message for r in errors[:6]))

        def target() -> None:
            try:
                results = work()
            except Exception as exc:  # noqa: BLE001
                self._ui.post(self._ui_fatal, exc)
                return
            self._ui.post(finish, results)

        self._worker = threading.Thread(target=target, daemon=True)
        self._worker.start()

    def cancel(self) -> None:
        self._cancel.set()
        self.log("Cancelamento solicitado...")
        self.cancel_btn.configure(state="disabled")

    # --------------------------------------------------------- callbacks GUI
    def _ui_progress(self, done: int, total: int, message: str) -> None:
        self.progress.set(done / max(total, 1))
        self.status_label.configure(text=f"[{done}/{total}] {message}", text_color=FG)

    def _ui_fatal(self, exc: Exception) -> None:
        self.generate_btn.configure(state="normal")
        self.regen_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self.status_label.configure(text=f"Erro inesperado: {exc}", text_color="#e5484d")
        messagebox.showerror("Erro", str(exc))

    def _ensure_gallery_slots(self, count: int) -> None:
        for btn in self._gallery_slots:
            btn.destroy()
        self._gallery_slots = []
        self._slot_results = [None] * count
        self._image_refs.clear()
        for idx in range(count):
            btn = ctk.CTkButton(self.gallery, text=f"Imagem {idx + 1}", width=THUMB_SIZE[0],
                                height=THUMB_SIZE[1], fg_color=BG, hover_color="#2e2e34",
                                text_color=FG_MUTED, command=lambda i=idx: self._open_image(i))
            btn.grid(row=idx // 3, column=idx % 3, padx=10, pady=10, sticky="nsew")
            self._gallery_slots.append(btn)

    def _clear_gallery(self) -> None:
        self._image_refs.clear()
        self._slot_results = [None] * len(self._gallery_slots)
        for idx, btn in enumerate(self._gallery_slots):
            btn.configure(image=None, text=f"Imagem {idx + 1}")

    def _fill_gallery(self, results: list[ScreenshotResult]) -> None:
        if len(self._gallery_slots) != self._count():
            self._ensure_gallery_slots(max(self._count(), len(results)))
        self._clear_gallery()
        for idx, result in enumerate(results[:len(self._gallery_slots)]):
            btn = self._gallery_slots[idx]
            self._slot_results[idx] = result
            if Image is not None and result.path.is_file():
                try:
                    with Image.open(result.path) as img:
                        thumb = img.convert("RGB")
                        thumb.thumbnail(THUMB_SIZE)
                        ctk_img = ctk.CTkImage(light_image=thumb, dark_image=thumb,
                                               size=thumb.size)
                    self._image_refs.append(ctk_img)
                    btn.configure(image=ctk_img, text="")
                except OSError:
                    btn.configure(text=result.path.name)
            else:
                btn.configure(text=result.path.name)

    def _open_image(self, idx: int) -> None:
        if idx >= len(self._slot_results):
            return
        result = self._slot_results[idx]
        if result is None:
            return
        path = result.path
        if not path.is_file():
            return
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError as exc:
            messagebox.showerror("Abrir imagem", str(exc))
