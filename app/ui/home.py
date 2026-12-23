"""Ana ekran: arama, kategori filtreleri, araç kartları, sık kullanılanlar, dosya bırakma."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from ..core import CATEGORIES, TOOLS
from ..settings import settings
from . import icons
from .widgets import FlowLayout, ToolCard, icon_label, label, push


def _norm(s: str) -> str:
    table = str.maketrans("çğıöşüÇĞİÖŞÜI", "cgiosucgiosui")
    return s.translate(table).casefold()


class CardRow(QWidget):
    """Başlık + akış düzeninde araç kartları."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 6)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = label(title, "SectionTitle")
        self.count = label("", "SectionCount")
        head.addWidget(self.title)
        head.addWidget(self.count)
        head.addStretch(1)
        lay.addLayout(head)
        self.holder = QWidget()
        self.flow = FlowLayout(self.holder)
        lay.addWidget(self.holder)
        self.cards: list[ToolCard] = []

    def clear(self):
        while self.flow.count():
            it = self.flow.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.cards = []

    def add(self, card: ToolCard):
        self.flow.addWidget(card)
        self.cards.append(card)

    def relayout(self):
        self.holder.layout().invalidate()
        self.holder.updateGeometry()


class HomePage(QWidget):
    open_tool = Signal(str, list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.setAcceptDrops(True)
        self.dropped: list[Path] = []
        self.category: str | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 10)
        root.setSpacing(12)

        head = QHBoxLayout()
        tcol = QVBoxLayout()
        tcol.setSpacing(2)
        self.title = label("Tüm araçlar", "H1")
        tcol.addWidget(self.title)
        self.subtitle = label("", "Muted")
        tcol.addWidget(self.subtitle)
        head.addLayout(tcol, 1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Araç ara (ör: birleştir, sıkıştır, jpg)   Ctrl+K")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(360)
        self.search.setMinimumHeight(34)
        self._search_action = self.search.addAction(icons.themed("search", "muted", 16), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(self.refilter)
        self.search.returnPressed.connect(self._open_first)
        head.addWidget(self.search, 0, Qt.AlignBottom)
        root.addLayout(head)
        focus = QAction(self)
        focus.setShortcuts([QKeySequence("Ctrl+K"), QKeySequence.Find])
        focus.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        focus.triggered.connect(lambda: (self.search.setFocus(), self.search.selectAll()))
        self.addAction(focus)

        self.drop_banner = QWidget()
        self.drop_banner.setObjectName("DropBanner")
        self.drop_banner.setAttribute(Qt.WA_StyledBackground, True)
        dl = QHBoxLayout(self.drop_banner)
        dl.setContentsMargins(12, 8, 12, 8)
        dl.setSpacing(10)
        dl.addWidget(icon_label("file", "accent", 20))
        self.drop_text = label("", None, wrap=True)
        dl.addWidget(self.drop_text, 1)
        clr = push("Temizle", "close")
        clr.clicked.connect(self.clear_drop)
        dl.addWidget(clr)
        self.drop_banner.hide()
        root.addWidget(self.drop_banner)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        self.body_lay = QVBoxLayout(body)
        self.body_lay.setContentsMargins(0, 0, 8, 20)
        self.body_lay.setSpacing(6)

        self.pinned_row = CardRow("Sık kullanılanlar")
        self.recent_row = CardRow("Son kullanılanlar")
        self.body_lay.addWidget(self.pinned_row)
        self.body_lay.addWidget(self.recent_row)

        self.sections: list[tuple[str, CardRow]] = []
        for cid, cname, _ in CATEGORIES:
            tools = sorted((t for t in TOOLS.values() if t.category == cid), key=lambda t: t.number)
            if not tools:
                continue
            row = CardRow(cname)
            for t in tools:
                row.add(self._card(t))
            self.body_lay.addWidget(row)
            self.sections.append((cid, row))
        self.empty = label("Aramanıza uyan araç bulunamadı.", "Muted")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setMinimumHeight(120)
        self.empty.hide()
        self.body_lay.addWidget(self.empty)
        self.body_lay.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)
        self.refresh_recent()

    def _card(self, tool) -> ToolCard:
        c = ToolCard(tool)
        c.clicked.connect(self._card_clicked)
        c.pin_changed.connect(lambda _id: self.refresh_recent())
        return c

    def refresh_icons(self):
        """Tema değişince çağrılır."""
        self._search_action.setIcon(icons.themed("search", "muted", 16))
        for _, row in self.sections:
            for c in row.cards:
                c._refresh_star()
        self.refresh_recent()

    def refresh_recent(self):
        pinned = [TOOLS[t] for t in settings.get("pinned_tools") if t in TOOLS]
        self.pinned_row.clear()
        for t in pinned:
            self.pinned_row.add(self._card(t))
        pinned_ids = {t.id for t in pinned}
        recent = [TOOLS[t] for t in settings.get("recent_tools") if t in TOOLS and t not in pinned_ids][:4]
        self.recent_row.clear()
        for t in recent:
            self.recent_row.add(self._card(t))
        for _, row in self.sections:
            for c in row.cards:
                c._refresh_star()
        self.refilter()

    def set_category(self, cid: str | None):
        self.category = cid
        name = next((c[1] for c in CATEGORIES if c[0] == cid), "Tüm araçlar")
        self.title.setText(name)
        self.refilter()

    def _card_clicked(self, tool_id: str):
        self.open_tool.emit(tool_id, [str(p) for p in self.dropped])
        self.clear_drop()

    def _open_first(self):
        """Aramada Enter: görünen ilk aracı aç."""
        if not self.search.text().strip():
            return
        for _, row in self.sections:
            for c in row.cards:
                if not c.isHidden():
                    self._card_clicked(c.tool.id)
                    return

    def refilter(self):
        q = _norm(self.search.text().strip())
        filtering = bool(q or self.dropped or self.category)
        self.pinned_row.setVisible(not filtering and bool(self.pinned_row.cards))
        self.recent_row.setVisible(not filtering and bool(self.recent_row.cards))
        self.pinned_row.count.setText(str(len(self.pinned_row.cards)))
        self.recent_row.count.setText("")
        shown_total = 0
        for cid, row in self.sections:
            shown = 0
            for c in row.cards:
                t = c.tool
                ok = True
                if self.category and cid != self.category:
                    ok = False
                if ok and q:
                    hay = _norm(" ".join((t.name, t.description, t.keywords, " ".join(t.inputs))))
                    ok = all(part in hay for part in q.split())
                if ok and self.dropped:
                    ok = bool(t.inputs) and all(t.accepts(p) for p in self.dropped)
                c.setVisible(ok)
                shown += ok
            row.setVisible(shown > 0)
            row.count.setText(str(shown))
            row.relayout()
            shown_total += shown
        self.empty.setVisible(shown_total == 0)
        if self.dropped:
            self.subtitle.setText(f"{shown_total} araç bu dosyalarla çalışır.")
        elif q:
            self.subtitle.setText(f"“{self.search.text().strip()}” için {shown_total} araç bulundu. Enter ilkini açar.")
        else:
            self.subtitle.setText(f"{len(TOOLS)} araç · PDF, Office, fotoğraf ve resmî yazışma işlemleri — tamamı "
                                  "bilgisayarınızda, internete dosya gönderilmeden.")

    # ---------------------------------------------------------------- dosya bırakma
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        files = []
        for p in paths:
            files.extend(sorted(x for x in p.rglob("*") if x.is_file()) if p.is_dir() else [p])
        self.set_dropped(files)

    def set_dropped(self, files: list[Path]):
        self.dropped = [Path(f) for f in files if Path(f).is_file()]
        if not self.dropped:
            self.clear_drop()
            return
        names = ", ".join(p.name for p in self.dropped[:3]) + (f" ve {len(self.dropped) - 3} dosya daha"
                                                              if len(self.dropped) > 3 else "")
        self.drop_text.setText(f"<b>{len(self.dropped)} dosya hazır</b> ({names}). "
                               "Aşağıda bu dosyalarla kullanılabilecek araçlar gösteriliyor — birini seçin.")
        self.drop_banner.show()
        self.category = None
        self.title.setText("Bu dosyalarla neler yapabilirsiniz?")
        self.refilter()

    def clear_drop(self):
        self.dropped = []
        self.drop_banner.hide()
        self.set_category(self.category)
