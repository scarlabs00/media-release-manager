"""Janela principal: menu lateral + páginas independentes."""
from __future__ import annotations

import threading
from typing import Any, Callable

import customtkinter as ctk

from config.settings import Settings
from database.database import Database
from interface.widgets import ACCENT, BG, BG_CARD, FG, FG_MUTED, UiQueue
from utils.helpers import APP_TITLE, project_root
from utils.logger import get_logger

log = get_logger("app")

NAV_ITEMS = [
    ("dashboard", "Dashboard", "🏠"),
    ("episodes", "Episódios", "🎬"),
    ("remux", "MP4 → MKV", "🔄"),
    ("audio", "Áudio e Vídeo", "🎧"),
    ("mediainfo", "MediaInfo", "📄"),
    ("screenshots", "Screenshots", "🖼"),
    ("torrent", "Torrent", "🌱"),
    ("history", "Histórico", "📜"),
    ("settings", "Configurações", "⚙"),
]


class MSMApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        self.settings = Settings()
        self.db = Database()
        self.scan = None  # type: ignore[assignment]
        self.movie_file = None
        self._pages: dict[str, ctk.CTkFrame] = {}
        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        self._active_page: str | None = None
        self._ui = UiQueue(self)

        ctk.set_appearance_mode(self.settings.get("theme", "dark"))
        ctk.set_default_color_theme("blue")

        self.title(APP_TITLE)
        self.geometry("1180x760")
        self.minsize(980, 640)
        self.configure(fg_color=BG)
        self._apply_window_icon()

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_sidebar()
        self.content = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)

        self.show_page("dashboard")
        log.info("Aplicação iniciada")

    def _apply_window_icon(self) -> None:
        icon = project_root() / "resources" / "icons" / "app.ico"
        if not icon.is_file():
            return
        try:
            self.iconbitmap(str(icon))
        except Exception:  # noqa: BLE001 - ícone é cosmético
            log.debug("Não foi possível aplicar o ícone da janela", exc_info=True)

    # ----------------------------------------------------------- sidebar
    def _build_sidebar(self) -> None:
        sidebar = ctk.CTkFrame(self, width=210, fg_color=BG_CARD, corner_radius=0)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.grid_rowconfigure(len(NAV_ITEMS) + 2, weight=1)

        sidebar_title = APP_TITLE.rsplit(" ", 1)
        ctk.CTkLabel(sidebar, text="\n".join(sidebar_title), font=("Segoe UI", 16, "bold"),
                     text_color=FG, justify="left").grid(row=0, column=0, padx=18, pady=(20, 16), sticky="w")

        for idx, (key, label, icon) in enumerate(NAV_ITEMS, start=1):
            btn = ctk.CTkButton(
                sidebar, text=f"  {icon}   {label}", anchor="w", height=40,
                fg_color="transparent", hover_color="#2e2e34", text_color=FG,
                font=("Segoe UI", 12), corner_radius=8,
                command=lambda k=key: self.show_page(k),
            )
            btn.grid(row=idx, column=0, padx=10, pady=3, sticky="ew")
            self._nav_buttons[key] = btn

    def _refresh_nav(self, active: str) -> None:
        for key, btn in self._nav_buttons.items():
            btn.configure(fg_color=ACCENT if key == active else "transparent",
                          text_color="#ffffff" if key == active else FG)

    # ------------------------------------------------------------ pages
    def _create_page(self, key: str) -> ctk.CTkFrame:
        from interface import (audio, dashboard, episodes, history, mediainfo, remux,
                               screenshots, settings, torrent)
        factories: dict[str, Callable[[ctk.CTkFrame, "MSMApp"], ctk.CTkFrame]] = {
            "dashboard": dashboard.DashboardPage,
            "episodes": episodes.EpisodesPage,
            "remux": remux.RemuxPage,
            "audio": audio.AudioPage,
            "mediainfo": mediainfo.MediaInfoPage,
            "screenshots": screenshots.ScreenshotsPage,
            "torrent": torrent.TorrentPage,
            "history": history.HistoryPage,
            "settings": settings.SettingsPage,
        }
        return factories[key](self.content, self)

    def show_page(self, key: str) -> None:
        if key not in NAV_ITEMS_KEYS:
            return
        if self._active_page == key and key in self._pages:
            return
        for page in self._pages.values():
            page.grid_forget()
        if key not in self._pages:
            self._pages[key] = self._create_page(key)
        page = self._pages[key]
        page.grid(row=0, column=0, sticky="nsew")
        if hasattr(page, "on_show"):
            page.on_show()  # type: ignore[attr-defined]
        self._active_page = key
        self._refresh_nav(key)

    # -------------------------------------------------------- utilidades
    def reset_workspace(self) -> None:
        """Limpa todo o estado da pasta/arquivo atual (scan e páginas).

        Chamado pela Dashboard quando o usuário troca de pasta/arquivo ou de tipo
        de conteúdo, para não sobrar dados da mídia anterior em nenhuma página.
        Histórico e Configurações são preservados.
        """
        self.scan = None
        self.movie_file = None
        for key, page in self._pages.items():
            if key in ("history", "settings"):
                continue
            reset = getattr(page, "reset_state", None)
            if callable(reset):
                try:
                    reset()
                except Exception:  # noqa: BLE001 - uma página não deve travar as outras
                    log.exception("Falha ao resetar página %s", key)

    @property
    def media_type(self) -> str:
        """'series' (padrão) ou 'movie' — definido na primeira tela (Dashboard)."""
        return str(self.settings.get("media_type", "series") or "series")

    @property
    def is_movie(self) -> bool:
        return self.media_type == "movie"

    def run_async(self, work: Callable[[], Any], on_done: Callable[[Any], None],
                  on_error: Callable[[Exception], None] | None = None) -> None:
        """Executa trabalho em thread e devolve o resultado na thread da GUI."""
        def target() -> None:
            try:
                result = work()
            except Exception as exc:  # noqa: BLE001
                log.exception("Erro em tarefa assíncrona")
                if on_error:
                    self._ui.post(on_error, exc)
                return
            self._ui.post(on_done, result)
        threading.Thread(target=target, daemon=True).start()

    def toast(self, message: str, level: str = "info") -> None:
        page = self._pages.get(self._active_page or "")
        if page is not None and hasattr(page, "log"):
            page.log(message, level)  # type: ignore[attr-defined]
        log.info("%s", message)


NAV_ITEMS_KEYS = {k for k, _, _ in NAV_ITEMS}
