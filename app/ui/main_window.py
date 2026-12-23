"""Ana pencere: kenar çubuğu + sayfalar."""
from __future__ import annotations

from importlib import import_module

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from .. import APP_NAME, VERSION, shell
from ..core import CATEGORIES, TOOLS
from ..settings import settings
from . import icons, theme
from .home import HomePage
from .tool_page import ToolPage
from .widgets import label

# Kendi ekranı olan araçlar: özel sayfa anahtarı → (modül, sınıf)
CUSTOM_PAGES = {
    "form": ("form_fill", "FormPage"),
    "workflows": ("workflows", "WorkflowPage"),
    "scan": ("scan_page", "ScanPage"),
    "rename": ("rename_page", "RenamePage"),
    "bookmarks": ("bookmark_page", "BookmarkPage"),
}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(shell.icon_path())))
        self.resize(1360, 860)
        self.setMinimumSize(1040, 660)
        self.tool_pages: dict[str, ToolPage] = {}
        self.custom_pages: dict[str, QWidget] = {}
        self._pending: dict[str | None, list[str]] = {}
        self._pending_timer = QTimer(self)
        self._pending_timer.setSingleShot(True)
        self._pending_timer.timeout.connect(self._flush_pending)

        central = QWidget()
        h = QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(240)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(12, 16, 12, 10)
        sv.setSpacing(2)
        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(QIcon(str(shell.icon_path())).pixmap(30, 30))
        brand.addWidget(logo)
        brand.addWidget(label(APP_NAME, "AppTitle"))
        brand.addStretch(1)
        sv.addLayout(brand)
        sv.addSpacing(14)
        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        self._nav_btn("Tüm araçlar", None, "home", sv, checked=True)
        sv.addWidget(label("KATEGORİLER", "SideCaption"))
        used = {t.category for t in TOOLS.values()}
        for cid, name, _ in CATEGORIES:
            if cid in used:
                self._nav_btn(name, cid, icons.CATEGORY_ICONS.get(cid, "file"), sv)
        sv.addStretch(1)
        sb = QPushButton("  Ayarlar")
        sb.setObjectName("NavButton")
        sb.setCheckable(True)
        icons.bind(sb, "settings", "text", 18)
        self.nav.addButton(sb)
        sb.clicked.connect(lambda: self._show_custom("settings"))
        sv.addWidget(sb)
        self.settings_btn = sb
        ver = label(f"Sürüm {VERSION} · internetsiz çalışır", "Help")
        ver.setContentsMargins(12, 6, 0, 0)
        sv.addWidget(ver)
        h.addWidget(side)

        self.stack = QStackedWidget()
        self.home = HomePage()
        self.home.open_tool.connect(self.open_tool)
        self.stack.addWidget(self.home)
        h.addWidget(self.stack, 1)
        self.setCentralWidget(central)

    def _nav_btn(self, text, cid, icon_name, lay, checked=False):
        b = QPushButton("  " + text)
        b.setObjectName("NavButton")
        b.setCheckable(True)
        b.setChecked(checked)
        icons.bind(b, icon_name, "text", 18)
        b.clicked.connect(lambda: self.show_category(cid))
        self.nav.addButton(b)
        lay.addWidget(b)
        return b

    # ---------------------------------------------------------------- gezinme
    def show_category(self, cid):
        self.home.set_category(cid)
        self.go_home(keep_nav=True)

    def go_home(self, keep_nav: bool = False):
        self.home.refresh_recent()
        self.stack.setCurrentWidget(self.home)
        if not keep_nav:
            btn = self.nav.buttons()[0]
            btn.setChecked(True)
            self.home.set_category(None)

    def _apply_theme(self, key: str):
        theme.apply(QApplication.instance(), key)
        self.home.refresh_icons()
        for page in list(self.custom_pages.values()) + list(self.tool_pages.values()):
            fn = getattr(page, "refresh_icons", None)
            if fn:
                fn()

    def _custom(self, key: str) -> QWidget:
        if key == "context_menu":
            key = "settings"
        if key not in self.custom_pages:
            if key in ("editor", "sign"):
                from .editor import EditorPage
                page = EditorPage(sign_mode=key == "sign")
            elif key in CUSTOM_PAGES:
                mod, cls = CUSTOM_PAGES[key]
                page = getattr(import_module(f"{__package__}.{mod}"), cls)()
            else:
                from .settings_page import SettingsPage
                page = SettingsPage()
                page.theme_changed.connect(self._apply_theme)
            page.back.connect(self.go_home)
            if hasattr(page, "open_tool"):
                page.open_tool.connect(self.open_tool)
            self.stack.addWidget(page)
            self.custom_pages[key] = page
        return self.custom_pages[key]

    def _show_custom(self, key: str):
        self.stack.setCurrentWidget(self._custom(key))

    def open_tool(self, tool_id: str, files: list):
        tool = TOOLS.get(tool_id)
        if tool is None:
            return
        settings.remember_tool(tool_id)
        if tool.custom == "organize":  # ayrı program: PDF Sayfa Düzenleyici
            shell.launch_studio(files)
            return
        if tool.custom:
            page = self._custom(tool.custom)
            if files:
                opener = getattr(page, "open_files", None) or getattr(page, "load_files", None)
                if opener:
                    opener(files)
        else:
            page = self.tool_pages.get(tool_id)
            if page is None:
                page = ToolPage(tool)
                page.back.connect(self.go_home)
                page.open_tool.connect(self.open_tool)
                self.stack.addWidget(page)
                self.tool_pages[tool_id] = page
            if files:
                page.load_files(files)
        self.stack.setCurrentWidget(page)

    # ---------------------------------------------------------------- dışarıdan gelen istekler (sağ tık)
    def queue_request(self, tool: str | None, files: list[str]):
        self._pending.setdefault(tool, []).extend(files)
        self._pending_timer.start(400)

    def _flush_pending(self):
        pending, self._pending = self._pending, {}
        for tool, files in pending.items():
            if tool and tool in TOOLS:
                self.open_tool(tool, files)
            elif files:
                self.go_home()
                self.home.set_dropped(files)
        self.bring_to_front()

    def bring_to_front(self):
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        busy = any(p.worker is not None for p in self.tool_pages.values())
        busy = busy or any(getattr(p, "worker", None) is not None for p in self.custom_pages.values())
        unsaved = [p for p in self.custom_pages.values() if getattr(p, "dirty", False)]
        if busy and QMessageBox.question(self, "İşlem sürüyor", "Bir işlem hâlâ çalışıyor. Yine de çıkılsın mı?") \
                != QMessageBox.Yes:
            e.ignore()
            return
        if unsaved:
            names = ", ".join(getattr(p, "page_title", "PDF düzenleyici") for p in unsaved)
            if QMessageBox.question(self, "Kaydedilmemiş değişiklikler",
                                    f"Kaydedilmemiş değişiklikler var ({names}). Çıkılsın mı?") != QMessageBox.Yes:
                e.ignore()
                return
        for p in self.tool_pages.values():
            if p.worker is not None:
                p.worker.job.cancel()
                p.worker.wait(3000)
        for p in self.custom_pages.values():
            stop = getattr(p, "shutdown", None)
            if stop:
                stop()
        e.accept()
