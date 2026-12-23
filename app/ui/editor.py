"""30-31: PDF düzenleyici ve imzalama.

Sayfalar PyMuPDF ile çizilir; eklenen öğeler (editor_items) kaydederken PDF'e işlenir. Kaynak dosya değişmez.
Özellikler: yerinde yazı yazma, mevcut yazıyı değiştirme/silme, resim, imza, damga, şekiller, serbest çizim,
yazıyı izleyen vurgu/altı çizili/üstü çizili, not, beyazlatma, karartma, sayfa küçük resimleri, belgede bulma,
geri al/yinele, kopyala-yapıştır, tüm sayfalara kopyalama.
"""
from __future__ import annotations

import copy
import tempfile
import time
from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import QEvent, QLineF, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QIcon, QKeySequence, QPainter, QPen, QPixmap, QTransform)
from PySide6.QtWidgets import (QApplication, QButtonGroup, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog, QFrame,
                               QGraphicsRectItem, QGraphicsScene, QGraphicsView, QGridLayout, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox, QSpinBox,
                               QSplitter, QStackedWidget, QToolButton, QVBoxLayout, QWidget, QWidgetAction)

from ..core import ToolError, unique_path
from ..paths import FONT_FAMILIES, match_family
from ..settings import settings
from ..utils import fix_text_maps, open_pdf
from . import icons, theme
from .editor_items import (DEFAULTS, PAD_X, PROP_KEYS, STAMP_PRESETS, BoxItem, EdItem, InkItem, LineItem,
                           MarkupItem, PageItem, apply_items, make_item, snap_angle, stamp_size, today_text)
from .signature import SignatureDialog
from .widgets import label, pixmap_from_fitz, push, reveal, tool_button, toolbar_sep

GAP = 24
THUMB_W = 116
TOOL_GROUPS = [
    [("select", "cursor", "Seç ve taşı (Esc)"),
     ("text", "type", "Yazı ekle — sayfada yazmak istediğiniz yere tıklayın"),
     ("textedit", "text_edit", "Mevcut yazıyı düzenle — değiştirmek ya da silmek istediğiniz satıra tıklayın")],
    [("image", "image", "Resim ekle"), ("sign", "signature", "İmza ekle"), ("stamp", "stamp", "Damga ekle")],
    [("rect", "rect", "Dikdörtgen"), ("ellipse", "ellipse", "Elips"), ("line", "line", "Çizgi (Shift: düz)"),
     ("arrow", "arrow", "Ok (Shift: düz)"), ("ink", "ink", "Serbest çizim")],
    [("highlight", "highlighter", "Vurgula — yazının üzerinden sürükleyin"),
     ("underline", "underline", "Altını çiz — yazının üzerinden sürükleyin"),
     ("strike", "strike", "Üstünü çiz — yazının üzerinden sürükleyin"), ("note", "note", "Not ekle")],
    [("whiteout", "eraser", "Beyazla kapat (alttaki yazı görünmez olur; kalıcı silmek için Karart)"),
     ("redact", "redact", "Karart — altındaki yazı ve resim kalıcı olarak silinir")],
]
SIGN_TOOLS = ("select", "sign", "text", "stamp", "ink")
HINTS = {
    "select": "Öğeye tıklayıp taşıyın, köşelerinden boyutlandırın. Yazıya çift tıklayınca düzenlenir. Sağ tık: diğer işlemler.",
    "text": "Yazmak istediğiniz yere tıklayın. Bitirmek için başka yere tıklayın ya da Esc.",
    "textedit": "Değiştirmek istediğiniz satıra tıklayın. Satırı tamamen silmek için yazıyı boşaltın.",
    "image": "Resmin yerleşeceği yere tıklayın.",
    "sign": "İmzanın yerleşeceği yere tıklayın.",
    "stamp": "Damganın yerleşeceği yere tıklayın.",
    "note": "Notun yerleşeceği yere tıklayın.",
    "highlight": "Vurgulanacak yazının üzerinden sürükleyin (yazısız sayfada serbest alan çizilir).",
    "underline": "Altı çizilecek yazının üzerinden sürükleyin.",
    "strike": "Üstü çizilecek yazının üzerinden sürükleyin.",
    "redact": "Karartılacak alanı sürükleyerek çizin. Kaydedince altındaki içerik kalıcı olarak silinir.",
    "whiteout": "Kapatılacak alanı sürükleyerek çizin.",
}


# ------------------------------------------------------------------ geri al / yinele komutları
class AddCmd:
    def __init__(self, pairs):
        self.pairs = list(pairs)  # [(öğe, sayfa)]

    def undo(self):
        for it, _ in self.pairs:
            it.detach()

    def redo(self):
        for it, page in self.pairs:
            it.attach(page)


class RemoveCmd(AddCmd):
    def undo(self):
        AddCmd.redo(self)

    def redo(self):
        AddCmd.undo(self)


class StateCmd:
    def __init__(self, changes, tag: str = ""):
        self.changes = list(changes)  # [(öğe, önce, sonra)]
        self.tag = tag
        self.when = time.monotonic()

    def undo(self):
        for it, before, _ in self.changes:
            it.set_state(before)

    def redo(self):
        for it, _, after in self.changes:
            it.set_state(after)


# ------------------------------------------------------------------ renk düğmesi
class SwatchButton(QToolButton):
    changed = Signal(str)
    PALETTE = ["#000000", "#52627A", "#FFFFFF", "#D92D20", "#E8930C", "#FFE300",
               "#1E7B34", "#0EA5B7", "#2B7DE9", "#1A3A8F", "#8B5CF6", "#DB4C8F"]

    def __init__(self, color: str = "#000000", allow_none: bool = False, tip: str = ""):
        super().__init__()
        self._color = color
        self.allow_none = allow_none
        self.setToolTip(tip)
        self.setFixedSize(34, 30)
        self.setFocusPolicy(Qt.NoFocus)
        self.clicked.connect(self._popup)

    def color(self) -> str:
        return self._color

    def set_color(self, c: str):
        self._color = QColor(c).name().upper() if c else ""
        self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(8, 6, 18, 18)
        p.setPen(QPen(QColor(theme.C["border_strong"]), 1))
        if self._color:
            p.setBrush(QColor(self._color))
            p.drawRoundedRect(r, 4, 4)
        else:
            p.setBrush(QColor("#FFFFFF"))
            p.drawRoundedRect(r, 4, 4)
            p.setPen(QPen(QColor("#D92D20"), 1.6))
            p.drawLine(r.bottomLeft() + QPointF(2, -2), r.topRight() + QPointF(-2, 2))
        p.end()

    def _pick(self, c: str):
        self.set_color(c)
        self.changed.emit(self._color)

    def _popup(self):
        menu = QMenu(self)
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(8, 8, 8, 4)
        grid.setSpacing(4)
        for i, c in enumerate(self.PALETTE):
            b = QToolButton()
            b.setFixedSize(26, 26)
            b.setStyleSheet(f"QToolButton {{ background: {c}; border: 1px solid {theme.C['border_strong']}; "
                            f"border-radius: 5px; }} QToolButton:hover {{ border: 2px solid {theme.C['accent']}; }}")
            b.clicked.connect(lambda _=False, col=c: (self._pick(col), menu.close()))
            grid.addWidget(b, i // 6, i % 6)
        wa = QWidgetAction(menu)
        wa.setDefaultWidget(holder)
        menu.addAction(wa)
        if self.allow_none:
            menu.addAction("Dolgu yok", lambda: self._pick(""))
        menu.addAction("Diğer renk…", self._custom)
        menu.exec(self.mapToGlobal(self.rect().bottomLeft()))

    def _custom(self):
        c = QColorDialog.getColor(QColor(self._color or "#FFFFFF"), self, "Renk seçin")
        if c.isValid():
            self._pick(c.name())


# ------------------------------------------------------------------ görünüm
class EditorView(QGraphicsView):
    def __init__(self, editor: "EditorPage"):
        super().__init__()
        self.ed = editor
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.creating = None
        self.origin: QPointF | None = None
        self.creation_page: PageItem | None = None
        self._snap: dict = {}
        self._pan = None
        self._hdrag = None
        self.last_scene_pos: QPointF | None = None

    def page_at(self, scene_pt: QPointF) -> PageItem | None:
        for pg in self.ed.pages:
            if pg.sceneBoundingRect().contains(scene_pt):
                return pg
        return None

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.ed.zoom_by(1.15 if e.angleDelta().y() > 0 else 1 / 1.15)
            return
        super().wheelEvent(e)

    # --- sürükle-bırak: PDF aç, resim ekle
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasUrls():
            files = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
            self.ed.files_dropped(files, self.mapToScene(e.position().toPoint()))
            e.acceptProposedAction()
        else:
            super().dropEvent(e)

    def _local(self, page: PageItem, scene_pt: QPointF) -> QPointF:
        q = page.mapFromScene(scene_pt)
        r = page.rect()
        return QPointF(min(max(q.x(), 0), r.width()), min(max(q.y(), 0), r.height()))

    def mousePressEvent(self, e):
        ed = self.ed
        sp = self.mapToScene(e.position().toPoint())
        self.last_scene_pos = sp
        if e.button() == Qt.MiddleButton:
            self._pan = e.position()
            self.viewport().setCursor(Qt.ClosedHandCursor)
            return
        editing = ed.editing_item
        if editing is not None and editing._inline is not None:
            if editing._inline.sceneBoundingRect().contains(sp):
                super().mousePressEvent(e)
                return
            editing._inline.finish()
            if ed.tool == "select" or e.button() != Qt.LeftButton:
                return
        tool = ed.tool
        if tool == "select" and e.button() == Qt.LeftButton:
            # seçili öğenin tutamacı, üstünde başka öğe olsa bile önce gelir
            for it in ed.selected_items():
                h = it.handle_hit(it.mapFromScene(sp))
                if h is not None:
                    self._snap = {it: it.state()}
                    self._hdrag = it
                    it.begin_handle(h)
                    return
        if tool == "select" or e.button() != Qt.LeftButton:
            super().mousePressEvent(e)
            self._snap = {it: it.state() for it in ed.selected_items()}
            return
        page = self.page_at(sp)
        if page is None:
            return
        local = self._local(page, sp)
        if tool == "text":
            ed.new_text(page, local)
        elif tool == "textedit":
            ed.edit_line_at(page, local)
        elif tool in ("image", "sign", "stamp"):
            ed.place_pending(tool, page, local)
        elif tool == "note":
            ed.new_note(page, local)
        elif tool in ("rect", "ellipse", "whiteout", "redact"):
            self.creating = BoxItem(tool, QRectF(local, local), ed.props_for(tool))
            self.origin = local
            self.creation_page = page
            self.creating.attach(page)
        elif tool in ("line", "arrow"):
            self.creating = LineItem(tool, local, local, ed.props_for(tool))
            self.origin = local
            self.creation_page = page
            self.creating.attach(page)
        elif tool == "ink":
            self.creating = InkItem([local], ed.props_for(tool))
            self.creation_page = page
            self.creating.attach(page)
        elif tool in ("highlight", "underline", "strike"):
            self.creating = MarkupItem(tool, [], ed.props_for(tool))
            self.origin = local
            self.creation_page = page
            self.creating.attach(page)

    def mouseMoveEvent(self, e):
        sp = self.mapToScene(e.position().toPoint())
        self.last_scene_pos = sp
        if self._pan is not None:
            d = e.position() - self._pan
            self._pan = e.position()
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - d.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - d.y()))
            return
        if self._hdrag is not None:
            self._hdrag.drag_handle(self._hdrag.mapFromScene(sp), bool(e.modifiers() & Qt.ShiftModifier))
            return
        c = self.creating
        if c is not None:
            local = self._local(self.creation_page, sp)
            if isinstance(c, BoxItem):
                if e.modifiers() & Qt.ShiftModifier:
                    side = max(abs(local.x() - self.origin.x()), abs(local.y() - self.origin.y()))
                    local = QPointF(self.origin.x() + (side if local.x() >= self.origin.x() else -side),
                                    self.origin.y() + (side if local.y() >= self.origin.y() else -side))
                r = QRectF(self.origin, local).normalized()
                c.setPos(r.topLeft())
                c.set_size(max(1.0, r.width()), max(1.0, r.height()))
            elif isinstance(c, LineItem):
                c.set_points(self.origin, snap_angle(self.origin, local) if e.modifiers() & Qt.ShiftModifier else local)
            elif isinstance(c, InkItem):
                c.add(local)
            elif isinstance(c, MarkupItem):
                rects = self.ed.select_words(self.creation_page, self.origin, local)
                c.prepareGeometryChange()
                if not rects and c.kind == "highlight":
                    rects = [QRectF(self.origin, local).normalized()]
                    c.free = True
                else:
                    c.free = False
                c.rects = rects
                c.update()
            return
        if self.ed.tool == "textedit" and self.ed.editing_item is None:
            page = self.page_at(sp)
            self.ed.hover_line(page, page.mapFromScene(sp) if page else None)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._pan is not None:
            self._pan = None
            self.viewport().setCursor(Qt.ArrowCursor if self.ed.tool == "select" else Qt.CrossCursor)
            return
        c = self.creating
        if c is not None:
            self.creating = None
            page = self.creation_page
            if isinstance(c, BoxItem):
                small = c.rect().width() < 4 or c.rect().height() < 4
            elif isinstance(c, LineItem):
                small = c.line().length() < 3
            elif isinstance(c, InkItem):
                small = len(c.points) < 2
            else:
                small = not c.rects or all(r.width() < 3 for r in c.rects)
            if small:
                c.detach()
                if isinstance(c, MarkupItem) and c.kind != "highlight":
                    self.ed.say("Bu noktada seçilebilir yazı bulunamadı (taranmış sayfa olabilir).")
                return
            if isinstance(c, MarkupItem) and getattr(c, "free", False):
                r = c.rects[0]
                c.detach()
                c = BoxItem("highlight", r, self.ed.props_for("highlight"))
                c.attach(page)
            self.ed.finish_creation(c, page)
            return
        if self._hdrag is not None:
            self._hdrag.end_handle()
            self._hdrag = None
        else:
            super().mouseReleaseEvent(e)
        changed = [(it, old, it.state()) for it, old in self._snap.items() if it.scene() is not None]
        changed = [(it, old, new) for it, old, new in changed if old != new]
        if changed:
            for it, old, new in changed:
                if it.kind == "textedit" and old["rect"][:2] != new["rect"][:2]:
                    it.props["free"] = True
            self.ed.push(StateCmd([(it, old, it.state()) for it, old, _ in changed], "move"))
        self._snap = {}

    def contextMenuEvent(self, e):
        self.ed.context_menu(self.mapToScene(e.pos()), e.globalPos())

    def keyPressEvent(self, e):
        ed = self.ed
        if ed.editing_item is None and e.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            if ed.selected_items():
                step = 10.0 if e.modifiers() & Qt.ShiftModifier else 1.0
                dx = {Qt.Key_Left: -step, Qt.Key_Right: step}.get(e.key(), 0.0)
                dy = {Qt.Key_Up: -step, Qt.Key_Down: step}.get(e.key(), 0.0)
                ed.nudge(dx, dy)
                return
        super().keyPressEvent(e)

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.ed.schedule_render()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.ed.schedule_render()


# ------------------------------------------------------------------ sayfa
class EditorPage(QWidget):
    back = Signal()

    def __init__(self, sign_mode: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.setAcceptDrops(True)
        self.sign_mode = sign_mode
        self.page_title = "PDF İmzala" if sign_mode else "PDF Düzenle"
        self.path: Path | None = None
        self.doc: fitz.Document | None = None
        self.pages: list[PageItem] = []
        self.zoom = 1.0
        self.tool = "select"
        self.undo_stack: list = []
        self.redo_stack: list = []
        self.dirty = False
        self.editing_item: BoxItem | None = None
        self.clipboard: list[dict] = []
        self._clip_fresh = False
        self.pending: dict = {}
        self._words: dict[int, list] = {}
        self._lines: dict[int, list] = {}
        self._pix1: dict[int, fitz.Pixmap] = {}
        self._hover: QGraphicsRectItem | None = None
        self._hits: list[tuple[int, QRectF]] = []
        self._hit_items: list[QGraphicsRectItem] = []
        self._hit_index = -1
        self._thumb_queue: list[int] = []
        self._current_page = 0
        self._loading_controls = False
        saved = settings.get("editor_defaults") or {}
        self.defaults = {k: dict(v, **{a: b for a, b in saved.get(k, {}).items() if a in v})
                         for k, v in DEFAULTS.items()}
        if sign_mode:
            self.defaults["text"]["color"] = "#1A3A8F"
        self.render_timer = QTimer(self)
        self.render_timer.setSingleShot(True)
        self.render_timer.timeout.connect(self._render_visible)
        self.thumb_timer = QTimer(self)
        self.thumb_timer.setInterval(15)
        self.thumb_timer.timeout.connect(self._render_thumbs)
        self.find_timer = QTimer(self)
        self.find_timer.setSingleShot(True)
        self.find_timer.timeout.connect(self.run_find)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 14, 24, 10)
        root.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        back = push("Tüm araçlar", "back", "accent")
        back.setObjectName("Link")
        back.clicked.connect(self.back)
        head.addWidget(back)
        head.addSpacing(8)
        self.title = label(self.page_title, "H2")
        self.title.setMinimumWidth(100)
        head.addWidget(self.title, 1)
        openb = push("PDF aç", "folder_open")
        openb.clicked.connect(self.open_dialog)
        head.addWidget(openb)
        self.save_btn = push("Kaydet", "save", primary=True, tip="Değişiklikleri yeni bir PDF olarak kaydet (Ctrl+S)")
        self.save_btn.clicked.connect(self.save)
        head.addWidget(self.save_btn)
        root.addLayout(head)

        root.addWidget(self._build_toolbar())
        self.find_bar = self._build_find_bar()
        self.find_bar.hide()
        root.addWidget(self.find_bar)

        self.scene = QGraphicsScene(self)
        self.scene.editor = self
        self.scene.selectionChanged.connect(self._selection_changed)
        self.view = EditorView(self)
        self.view.setScene(self.scene)
        self.thumbs = QListWidget()
        self.thumbs.setObjectName("Thumbs")
        self.thumbs.setViewMode(QListView.IconMode)
        self.thumbs.setFlow(QListView.TopToBottom)
        self.thumbs.setWrapping(False)
        self.thumbs.setMovement(QListView.Static)
        self.thumbs.setResizeMode(QListView.Adjust)
        self.thumbs.setIconSize(QSize(THUMB_W, int(THUMB_W * 1.42)))
        self.thumbs.setSpacing(6)
        self.thumbs.setFixedWidth(THUMB_W + 46)
        self.thumbs.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.thumbs.currentRowChanged.connect(self._thumb_clicked)
        self.thumbs.verticalScrollBar().valueChanged.connect(lambda *_: self._queue_thumbs())
        body = QWidget()
        bl = QHBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(8)
        bl.addWidget(self.thumbs)
        bl.addWidget(self.view, 1)
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_empty())
        self.stack.addWidget(body)
        root.addWidget(self.stack, 1)

        foot = QHBoxLayout()
        self.status = label("", "Muted")
        foot.addWidget(self.status, 1)
        self.page_lbl = label("", "Muted")
        foot.addWidget(self.page_lbl)
        root.addLayout(foot)

        self._shortcuts()
        QApplication.clipboard().dataChanged.connect(self._system_clipboard_changed)
        self.set_tool("select")
        self._update_title()

    # ---------------------------------------------------------------- arayüz kurulumu
    def _build_empty(self) -> QWidget:
        w = QFrame()
        w.setObjectName("Panel")
        v = QVBoxLayout(w)
        v.addStretch(1)
        ic = QLabel()
        ic.setPixmap(icons.tile("signature" if self.sign_mode else "pencil", "#10A37F", 72))
        ic.setAlignment(Qt.AlignCenter)
        v.addWidget(ic)
        t = label("İmzalanacak PDF'i seçin" if self.sign_mode else "Düzenlenecek PDF'i seçin", "H2")
        t.setAlignment(Qt.AlignCenter)
        v.addWidget(t)
        s = label("PDF'i bu alana sürükleyip bırakın ya da aşağıdaki düğmeye tıklayın. Kaynak dosya değişmez; "
                  "sonuç yeni bir PDF olarak kaydedilir.", "Muted", wrap=True)
        s.setAlignment(Qt.AlignCenter)
        v.addWidget(s)
        row = QHBoxLayout()
        row.addStretch(1)
        b = push("PDF aç", "folder_open", primary=True)
        b.clicked.connect(self.open_dialog)
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(2)
        return w

    def _build_toolbar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("ToolBar")
        v = QVBoxLayout(bar)
        v.setContentsMargins(8, 6, 8, 6)
        v.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(2)
        self.thumb_btn = tool_button("sidebar", "Sayfa küçük resimlerini göster/gizle", checkable=True)
        self.thumb_btn.setChecked(True)
        self.thumb_btn.toggled.connect(lambda on: self.thumbs.setVisible(on))
        row.addWidget(self.thumb_btn)
        row.addWidget(toolbar_sep())
        self.tool_buttons: dict[str, QToolButton] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        for gi, grp in enumerate(TOOL_GROUPS):
            shown = [t for t in grp if not self.sign_mode or t[0] in SIGN_TOOLS]
            if not shown:
                continue
            for key, icon_name, tip in shown:
                b = tool_button(icon_name, tip, checkable=True)
                b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
                group.addButton(b)
                row.addWidget(b)
                self.tool_buttons[key] = b
            row.addWidget(toolbar_sep())
        row.addStretch(1)
        self.undo_btn = tool_button("undo", "Geri al (Ctrl+Z)")
        self.undo_btn.clicked.connect(self.undo)
        self.redo_btn = tool_button("redo", "Yinele (Ctrl+Y)")
        self.redo_btn.clicked.connect(self.redo)
        dele = tool_button("trash", "Seçili öğeleri sil (Delete)")
        dele.clicked.connect(self.delete_selected)
        find = tool_button("search", "Belgede bul (Ctrl+F)")
        find.clicked.connect(self.show_find)
        for b in (self.undo_btn, self.redo_btn, dele):
            row.addWidget(b)
        row.addWidget(toolbar_sep())
        row.addWidget(find)
        row.addWidget(toolbar_sep())
        zo = tool_button("zoom_out", "Uzaklaştır (Ctrl + tekerlek)")
        zo.clicked.connect(lambda: self.zoom_by(1 / 1.2))
        self.zoom_btn = QToolButton()
        self.zoom_btn.setText("100%")
        self.zoom_btn.setFixedWidth(54)
        self.zoom_btn.setToolTip("Yakınlaştırma")
        self.zoom_btn.setFocusPolicy(Qt.NoFocus)
        zm = QMenu(self.zoom_btn)
        for pct in (50, 75, 100, 125, 150, 200, 300):
            zm.addAction(f"%{pct}", lambda p=pct: self.set_zoom(p / 100))
        zm.addSeparator()
        zm.addAction("Genişliğe sığdır", self.fit_width)
        zm.addAction("Sayfaya sığdır", self.fit_page)
        self.zoom_btn.setMenu(zm)
        self.zoom_btn.setPopupMode(QToolButton.InstantPopup)
        zi = tool_button("zoom_in", "Yakınlaştır (Ctrl + tekerlek)")
        zi.clicked.connect(lambda: self.zoom_by(1.2))
        fw = tool_button("fit_width", "Genişliğe sığdır")
        fw.clicked.connect(self.fit_width)
        for b in (zo, self.zoom_btn, zi, fw):
            row.addWidget(b)
        v.addLayout(row)

        # özellikler satırı
        props = QHBoxLayout()
        props.setSpacing(6)
        self.groups: dict[str, QWidget] = {}

        def grp(key: str, caption: str, *widgets) -> QWidget:
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 6, 0)
            h.setSpacing(4)
            if caption:
                h.addWidget(label(caption, "ToolBarLabel"))
            for x in widgets:
                h.addWidget(x)
            self.groups[key] = w
            props.addWidget(w)
            return w

        self.color_btn = SwatchButton("#000000", tip="Renk")
        self.color_btn.changed.connect(lambda c: self._prop_changed("color", c))
        grp("color", "Renk", self.color_btn)
        self.fill_btn = SwatchButton("", allow_none=True, tip="Dolgu rengi")
        self.fill_btn.changed.connect(lambda c: self._prop_changed("fill", c))
        grp("fill", "Dolgu", self.fill_btn)
        self.width_spin = QDoubleSpinBox()
        self.width_spin.setRange(0.5, 24)
        self.width_spin.setSingleStep(0.5)
        self.width_spin.setDecimals(1)
        self.width_spin.setSuffix(" pt")
        self.width_spin.setFixedWidth(84)
        self.width_spin.valueChanged.connect(lambda val: self._prop_changed("width", float(val)))
        grp("width", "Kalınlık", self.width_spin)
        self.opacity_spin = QSpinBox()
        self.opacity_spin.setRange(0, 90)
        self.opacity_spin.setSingleStep(10)
        self.opacity_spin.setPrefix("%")
        self.opacity_spin.setFixedWidth(72)
        self.opacity_spin.setToolTip("Saydamlık: %0 tam görünür, %90 neredeyse görünmez")
        self.opacity_spin.valueChanged.connect(lambda val: self._prop_changed("opacity", round(1 - val / 100, 2)))
        grp("opacity", "Saydamlık", self.opacity_spin)
        self.font_combo = QComboBox()
        for key, (shown, _qt, _files) in FONT_FAMILIES.items():
            self.font_combo.addItem(shown, key)
        self.font_combo.setMinimumWidth(176)
        self.font_combo.setToolTip("Yazı tipi")
        self.font_combo.currentIndexChanged.connect(
            lambda *_: self._prop_changed("family", self.font_combo.currentData()))
        self.size_spin = QDoubleSpinBox()
        self.size_spin.setRange(4, 200)
        self.size_spin.setDecimals(1)
        self.size_spin.setSingleStep(1)
        self.size_spin.setSuffix(" pt")
        self.size_spin.setFixedWidth(84)
        self.size_spin.setToolTip("Yazı boyutu")
        self.size_spin.valueChanged.connect(lambda val: self._prop_changed("size", float(val)))
        self.bold_btn = tool_button("bold", "Kalın", checkable=True, size=17)
        self.bold_btn.toggled.connect(lambda on: self._prop_changed("bold", on))
        self.italic_btn = tool_button("italic", "İtalik", checkable=True, size=17)
        self.italic_btn.toggled.connect(lambda on: self._prop_changed("italic", on))
        self.under_btn = tool_button("underline", "Altı çizili", checkable=True, size=17)
        self.under_btn.toggled.connect(lambda on: self._prop_changed("underline", on))
        self.align_btns: dict[str, QToolButton] = {}
        ag = QButtonGroup(self)
        ag.setExclusive(True)
        aligns = []
        for key, ic, tip in (("left", "align_left", "Sola hizala"), ("center", "align_center", "Ortala"),
                             ("right", "align_right", "Sağa hizala")):
            b = tool_button(ic, tip, checkable=True, size=17)
            b.clicked.connect(lambda _=False, k=key: self._prop_changed("align", k))
            ag.addButton(b)
            self.align_btns[key] = b
            aligns.append(b)
        grp("font", "", self.font_combo, self.size_spin, self.bold_btn, self.italic_btn, self.under_btn, *aligns)
        self.hint = label("", "ToolBarLabel")
        props.addWidget(self.hint, 1)
        v.addLayout(props)

        # damga menüsü
        if "stamp" in self.tool_buttons:
            sb = self.tool_buttons["stamp"]
            sm = QMenu(sb)
            self.stamp_date = sm.addAction("Altına bugünün tarihini ekle")
            self.stamp_date.setCheckable(True)
            sm.addSeparator()
            for text, col in STAMP_PRESETS:
                sm.addAction(text, lambda t=text, c=col: self.choose_stamp(t, c))
            sm.addSeparator()
            sm.addAction(f"Yalnızca tarih ({today_text()})", lambda: self.choose_stamp(today_text(), "#1A3A8F", False))
            sm.addAction("Özel yazı…", self._custom_stamp)
            sb.setMenu(sm)
            sb.setPopupMode(QToolButton.InstantPopup)
            sb.setFixedWidth(sb.width() + 4)
        return bar

    def _build_find_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("FindBar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(10, 6, 8, 6)
        h.setSpacing(6)
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("Belgede bul…")
        self.find_edit.setClearButtonEnabled(True)
        self.find_edit.addAction(icons.themed("search", "muted", 16), QLineEdit.LeadingPosition)
        self.find_edit.textChanged.connect(lambda *_: self.find_timer.start(280))
        self.find_edit.returnPressed.connect(lambda: self.find_step(
            -1 if QApplication.keyboardModifiers() & Qt.ShiftModifier else 1))
        self.find_edit.installEventFilter(self)
        h.addWidget(self.find_edit, 1)
        self.find_count = label("", "Muted")
        self.find_count.setMinimumWidth(110)
        h.addWidget(self.find_count)
        prev = tool_button("chevron_up", "Önceki (Shift+Enter)")
        prev.clicked.connect(lambda: self.find_step(-1))
        nxt = tool_button("chevron_down", "Sonraki (Enter)")
        nxt.clicked.connect(lambda: self.find_step(1))
        self.find_mark = push("Bulunanları vurgula", "highlighter", tip="Bulunan tüm yerleri kalıcı olarak vurgular")
        self.find_mark.clicked.connect(self.mark_hits)
        close = tool_button("close", "Kapat (Esc)")
        close.clicked.connect(self.hide_find)
        for b in (prev, nxt, self.find_mark, close):
            h.addWidget(b)
        return bar

    def _shortcuts(self):
        def act(seqs, fn):
            a = QAction(self)
            a.setShortcuts(seqs if isinstance(seqs, list) else [seqs])
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            a.triggered.connect(fn)
            self.addAction(a)

        act(QKeySequence.Undo, self.undo)
        act([QKeySequence.Redo, QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")], self.redo)
        act(QKeySequence.Delete, self.delete_selected)
        act(QKeySequence.Save, self.save)
        act(QKeySequence.Copy, self.copy)
        act(QKeySequence.Cut, self.cut)
        act(QKeySequence.Paste, self.paste)
        act(QKeySequence("Ctrl+D"), self.duplicate)
        act(QKeySequence.Find, self.show_find)
        act(QKeySequence.SelectAll, self.select_all)
        act(QKeySequence("F3"), lambda: self.find_step(1))
        act(QKeySequence("Shift+F3"), lambda: self.find_step(-1))
        act(QKeySequence(Qt.Key_Escape), self._escape)
        act(QKeySequence.Open, self.open_dialog)

    def eventFilter(self, obj, ev):
        if obj is self.find_edit and ev.type() == QEvent.KeyPress and ev.key() == Qt.Key_Escape:
            self.hide_find()
            return True
        return super().eventFilter(obj, ev)

    def refresh_icons(self):
        self.update()

    # ---------------------------------------------------------------- dosya
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.files_dropped([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()], None)

    def files_dropped(self, files: list[str], scene_pos):
        pdfs = [f for f in files if f.lower().endswith(".pdf")]
        if pdfs:
            self.load_files(pdfs)
            return
        imgs = [f for f in files if f.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"))]
        if imgs and self.doc and scene_pos is not None:
            page = self.view.page_at(scene_pos) or self.current_page_item()
            if page is not None:
                local = page.mapFromScene(scene_pos)
                for f in imgs:
                    self.pending = {"path": f}
                    self.place_pending("image", page, local)
                    local = local + QPointF(14, 14)

    def open_dialog(self):
        f, _ = QFileDialog.getOpenFileName(self, "PDF seçin", str(self.path.parent) if self.path else "", "PDF (*.pdf)")
        if f:
            self.load_files([f])

    def load_files(self, paths):
        pdfs = [Path(p) for p in paths if str(p).lower().endswith(".pdf")]
        if not pdfs:
            return
        if self.dirty and QMessageBox.question(self, "Kaydedilmemiş değişiklikler",
                                               "Kaydedilmemiş değişiklikler kaybolacak. Devam edilsin mi?") != QMessageBox.Yes:
            return
        try:
            doc = open_pdf(pdfs[0])
        except ToolError as e:
            QMessageBox.warning(self, "Açılamadı", str(e))
            return
        except Exception:
            QMessageBox.warning(self, "Açılamadı", "PDF açılamadı (bozuk olabilir).")
            return
        self.commit_edit()
        self.undo_stack.clear()
        self.redo_stack.clear()
        self._hover = None
        self._hit_items = []
        self._hits = []
        self.scene.clear()
        if self.doc:
            self.doc.close()
        self.doc = doc
        self.path = pdfs[0]
        self.pages = []
        self._words.clear()
        self._lines.clear()
        self._pix1.clear()
        self.dirty = False
        y = 0.0
        maxw = 0.0
        for i, page in enumerate(doc):
            r = page.rect
            item = PageItem(i, r.width, r.height)
            item.setPos(0, y)
            self.scene.addItem(item)
            self.pages.append(item)
            y += r.height + GAP
            maxw = max(maxw, r.width)
        for it in self.pages:
            it.setX((maxw - it.rect().width()) / 2)
        self.scene.setSceneRect(QRectF(-GAP, -GAP, maxw + 2 * GAP, y + GAP))
        self.thumbs.blockSignals(True)
        self.thumbs.clear()
        blank = QPixmap(THUMB_W, int(THUMB_W * 1.42))
        blank.fill(QColor("#FFFFFF"))
        for i in range(doc.page_count):
            it = QListWidgetItem(QIcon(blank), str(i + 1))
            it.setTextAlignment(Qt.AlignHCenter)
            it.setData(Qt.UserRole, False)
            self.thumbs.addItem(it)
        self.thumbs.setCurrentRow(0)
        self.thumbs.blockSignals(False)
        self.stack.setCurrentIndex(1)
        self._current_page = 0
        self._update_title()
        self._update_buttons()
        self.set_tool("select")
        QTimer.singleShot(0, self.fit_width)
        QTimer.singleShot(30, self._queue_thumbs)
        if self.find_bar.isVisible():
            self.find_timer.start(100)
        if self.sign_mode:
            QTimer.singleShot(150, lambda: self.set_tool("sign"))

    def _update_title(self):
        name = f" — {self.path.name}" if self.path else ""
        self.title.setText(self.page_title + name + (" *" if self.dirty else ""))
        if self.doc:
            self.page_lbl.setText(f"Sayfa {self._current_page + 1} / {self.doc.page_count}")
        else:
            self.page_lbl.setText("")

    def say(self, text: str):
        self.status.setText(text)

    # ---------------------------------------------------------------- görüntüleme
    def zoom_by(self, f):
        self.set_zoom(self.zoom * f)

    def set_zoom(self, z):
        self.zoom = max(0.15, min(6.0, z))
        self.view.setTransform(QTransform.fromScale(self.zoom, self.zoom))
        self.zoom_btn.setText(f"{self.zoom * 100:.0f}%")
        for pg in self.pages:
            for it in pg.edit_items():
                it.zoom_changed()
        self.schedule_render()

    def fit_width(self):
        if not self.pages:
            return
        w = self.scene.sceneRect().width()
        self.set_zoom((self.view.viewport().width() - 10) / w)

    def fit_page(self):
        pg = self.current_page_item()
        if pg is None:
            return
        vp = self.view.viewport()
        self.set_zoom(min((vp.width() - 10) / (pg.rect().width() + 2 * GAP), (vp.height() - 10) / (pg.rect().height() + GAP)))
        self.view.centerOn(pg)

    def schedule_render(self):
        try:
            self.render_timer.start(60)
        except RuntimeError:  # pencere kapanırken zamanlayıcı silinmiş olabilir
            pass

    def _render_visible(self):
        if not self.doc:
            return
        vis = self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        margin = vis.height()
        area = vis.adjusted(0, -margin, 0, margin)
        scale = self.zoom * self.view.devicePixelRatioF() * 1.05
        center = vis.center()
        best, best_d = self._current_page, 1e18
        for it in self.pages:
            r = it.sceneBoundingRect()
            d = 0 if r.top() <= center.y() <= r.bottom() else min(abs(r.top() - center.y()), abs(r.bottom() - center.y()))
            if d < best_d:
                best, best_d = it.index, d
            if r.intersects(area):
                if abs(it.scale_rendered - scale) / scale > 0.2:
                    s = min(scale, 4.0)
                    pix = self.doc[it.index].get_pixmap(matrix=fitz.Matrix(s, s), alpha=False)
                    it.pix.setPixmap(QPixmap.fromImage(pixmap_from_fitz(pix)))
                    it.pix.setScale(1 / s)
                    it.scale_rendered = s
            elif it.scale_rendered and not r.intersects(area.adjusted(0, -4 * margin, 0, 4 * margin)):
                it.pix.setPixmap(QPixmap())
                it.scale_rendered = 0.0
        if best != self._current_page:
            self._set_current(best)

    def _set_current(self, index: int):
        """Geçerli sayfayı değiştirir: küçük resim seçimi ve 'Sayfa x / n' yazısı da güncellenir."""
        self._current_page = index
        if self.thumbs.currentRow() != index:
            self.thumbs.blockSignals(True)
            self.thumbs.setCurrentRow(index)
            self.thumbs.blockSignals(False)
        self._update_title()

    def current_page_item(self) -> PageItem | None:
        if not self.pages:
            return None
        return self.pages[max(0, min(self._current_page, len(self.pages) - 1))]

    def goto_page(self, index: int):
        if 0 <= index < len(self.pages):
            pg = self.pages[index]
            r = pg.sceneBoundingRect()
            self.view.centerOn(r.center().x(), r.top() + self.view.viewport().height() / self.zoom / 2 - GAP / 2)
            self._set_current(index)
            self.schedule_render()

    # --- küçük resimler
    def _thumb_clicked(self, row: int):
        if row >= 0:
            self.goto_page(row)

    def _queue_thumbs(self):
        if not self.doc or not self.thumbs.isVisible():
            return
        first = self.thumbs.indexAt(self.thumbs.viewport().rect().topLeft()).row()
        first = max(0, first)
        visible = max(4, self.thumbs.viewport().height() // int(THUMB_W * 1.42 + 30) + 2)
        self._thumb_queue = [i for i in range(first, min(self.doc.page_count, first + visible + 6))
                             if not self.thumbs.item(i).data(Qt.UserRole)]
        if self._thumb_queue:
            self.thumb_timer.start()

    def _render_thumbs(self):
        if not self._thumb_queue or not self.doc:
            self.thumb_timer.stop()
            return
        i = self._thumb_queue.pop(0)
        item = self.thumbs.item(i)
        if item is None or item.data(Qt.UserRole):
            return
        page = self.doc[i]
        s = THUMB_W / max(1.0, page.rect.width) * 2
        pm = QPixmap.fromImage(pixmap_from_fitz(page.get_pixmap(matrix=fitz.Matrix(s, s), alpha=False)))
        framed = QPixmap(pm.size())
        framed.fill(Qt.transparent)
        p = QPainter(framed)
        p.drawPixmap(0, 0, pm)
        p.setPen(QPen(QColor("#B9BFCB"), 2))
        p.drawRect(framed.rect().adjusted(1, 1, -1, -1))
        p.end()
        ic = QIcon(framed)
        ic.addPixmap(framed, QIcon.Selected)  # seçili sayfanın küçük resmi renklenmesin
        item.setIcon(ic)
        item.setData(Qt.UserRole, True)

    # ---------------------------------------------------------------- araçlar
    def set_tool(self, key: str):
        self.commit_edit()
        if key not in self.tool_buttons:
            key = "select"
        if key == "sign":
            dlg = SignatureDialog(self)
            if not dlg.exec() or not dlg.result_path:
                key = "select"
            else:
                self.pending = {"path": str(dlg.result_path)}
        elif key == "image":
            if not self.pending.get("preset"):
                f, _ = QFileDialog.getOpenFileName(self, "Resim seçin", "",
                                                   "Resimler (*.png *.jpg *.jpeg *.bmp *.gif *.webp)")
                if f:
                    self.pending = {"path": f}
                else:
                    key = "select"
        elif key == "stamp" and not self.pending.get("text"):
            self.pending = self._stamp_props("TASLAK", "#D92D20")
        self.tool = key
        self.tool_buttons[key].setChecked(True)
        self.view.setDragMode(QGraphicsView.RubberBandDrag if key == "select" else QGraphicsView.NoDrag)
        self.view.viewport().setCursor(Qt.ArrowCursor if key == "select" else
                                       Qt.IBeamCursor if key in ("text", "textedit") else Qt.CrossCursor)
        if key != "textedit":
            self.hover_line(None, None)
        if key != "select":
            self.scene.clearSelection()
        self._sync_controls()

    def _escape(self):
        if self.editing_item is not None and self.editing_item._inline is not None:
            self.editing_item._inline.finish(cancel=True)
        elif self.find_bar.isVisible() and self.find_edit.hasFocus():
            self.hide_find()
        elif self.tool != "select":
            self.set_tool("select")
        else:
            self.scene.clearSelection()

    def commit_edit(self):
        it = self.editing_item
        if it is not None and it._inline is not None:
            it._inline.finish()

    def props_for(self, kind: str) -> dict:
        return copy.deepcopy(self.defaults.get(kind, {}))

    def selected_items(self) -> list[EdItem]:
        return [it for it in self.scene.selectedItems() if isinstance(it, EdItem)]

    def context_kind(self) -> str:
        sel = self.selected_items()
        if sel:
            return sel[0].kind
        return self.tool

    def _selection_changed(self):
        try:
            self._sync_controls()
        except RuntimeError:
            pass

    def _sync_controls(self):
        """Özellik satırını seçili öğeye ya da etkin araca göre doldurur."""
        kind = self.context_kind()
        sel = self.selected_items()
        props = sel[0].props if sel else self.defaults.get(kind, {})
        keys = PROP_KEYS.get(kind, ())
        self._loading_controls = True
        try:
            for g, w in self.groups.items():
                w.setVisible(g in keys)
            if "color" in keys:
                self.color_btn.set_color(props.get("color", "#000000"))
            if "fill" in keys:
                self.fill_btn.set_color(props.get("fill", ""))
            if "width" in keys:
                self.width_spin.setValue(float(props.get("width", 1.5)))
            if "opacity" in keys:
                self.opacity_spin.setValue(int(round((1 - float(props.get("opacity", 1.0))) * 100)))
            if "font" in keys:
                idx = self.font_combo.findData(props.get("family", "arial"))
                self.font_combo.setCurrentIndex(max(0, idx))
                self.size_spin.setValue(float(props.get("size", 12)))
                self.bold_btn.setChecked(bool(props.get("bold")))
                self.italic_btn.setChecked(bool(props.get("italic")))
                self.under_btn.setChecked(bool(props.get("underline")))
                self.align_btns.get(props.get("align", "left"), self.align_btns["left"]).setChecked(True)
        finally:
            self._loading_controls = False
        if sel:
            n = len(sel)
            self.hint.setText(f"{n} öğe seçili" if n > 1 else "")
        else:
            self.hint.setText(HINTS.get(self.tool, "") if self.doc else "")

    def _prop_changed(self, key: str, value):
        if self._loading_controls:
            return
        self.commit_edit()
        sel = self.selected_items()
        if not sel:
            kind = self.tool
            if key in self.defaults.get(kind, {}):
                self.defaults[kind][key] = value
                if kind == "text":
                    self.defaults["textedit"][key] = value
                settings.set("editor_defaults", {k: v for k, v in self.defaults.items()
                                                 if k not in ("textedit", "stamp", "note")})
            return
        changes = []
        for it in sel:
            if key not in DEFAULTS.get(it.kind, {}):
                continue
            before = it.state()
            it.props[key] = value
            if isinstance(it, BoxItem) and it.kind in ("text", "textedit"):
                it.fit_text()
            it.zoom_changed()
            changes.append((it, before, it.state()))
        if changes:
            self.push(StateCmd(changes, "prop:" + key))

    # --- yazı ekleme
    def new_text(self, page: PageItem, local: QPointF):
        hit = self._item_at(page, local, ("text",))
        if hit is not None:
            self.scene.clearSelection()
            hit.setSelected(True)
            hit.start_edit()
            return
        props = self.props_for("text")
        props.update(text="", auto_width=True)
        item = BoxItem("text", QRectF(local.x() - PAD_X, local.y() - float(props["size"]) * 0.75, 20, 14), props)
        item.is_new = True
        item.setZValue(self._top_z(page) + 1)
        item.attach(page)
        item.fit_text()
        self.scene.clearSelection()
        item.setSelected(True)
        item.start_edit()

    def _item_at(self, page: PageItem, local: QPointF, kinds) -> BoxItem | None:
        for it in reversed(page.edit_items()):
            if isinstance(it, BoxItem) and it.kind in kinds and it.mapRectToParent(it.rect()).contains(local):
                return it
        return None

    def text_edit_finished(self, item: BoxItem, before: dict, cancel: bool):
        """Yerinde yazma bitti: geri al kaydını oluştur ya da boş/yeni kutuyu kaldır."""
        page = item.parentItem()
        text = item.props.get("text", "")
        if item.is_new:
            item.is_new = False
            unchanged = item.kind == "textedit" and text == item.props.get("orig_text", "")
            if cancel or (item.kind == "text" and not text.strip()) or unchanged:
                item.detach()
                return
            if item.kind == "textedit" and not text.strip():
                item.props["text"] = ""
                item.props["deleted"] = True
                self.say("Satır silinecek (kaydedince). Geri almak için Ctrl+Z.")
            self.push(AddCmd([(item, page)]))
            return
        if cancel:
            return
        if item.kind == "text" and not text.strip():
            item.set_state(before)
            item.detach()
            self.push(RemoveCmd([(item, page)]))
            return
        after = item.state()
        if after != before:
            self.push(StateCmd([(item, before, after)], "text"))

    # --- mevcut yazıyı düzenleme
    def page_lines(self, index: int) -> list[dict]:
        if index in self._lines:
            return self._lines[index]
        page = self.doc[index]
        m = page.rotation_matrix
        dirm = fitz.Matrix(m.a, m.b, m.c, m.d, 0, 0)
        out = []
        try:
            data = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)
        except Exception:
            data = {"blocks": []}
        for block in data.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                spans = [s for s in line.get("spans", []) if s.get("text")]
                text = "".join(s["text"] for s in spans).replace("\u00a0", " ").replace("\u00ad", "-")
                if not text.strip():
                    continue
                d = fitz.Point(line.get("dir", (1, 0))) * dirm
                if abs(d.x - 1) > 0.05 or abs(d.y) > 0.05:
                    continue  # eğik ya da dikey yazı: düzenlenmez
                main = max(spans, key=lambda s: len(s["text"].strip()))
                r = fitz.Rect(line["bbox"]) * m
                o = fitz.Point(spans[0]["origin"]) * m
                fam, bold, italic = match_family(main.get("font", ""), int(main.get("flags", 0)))
                out.append({"rect": QRectF(r.x0, r.y0, r.width, r.height), "text": text.rstrip(),
                            "size": round(float(main.get("size", 11)), 2), "family": fam, "bold": bold,
                            "italic": italic, "color": "#%06X" % int(main.get("color", 0)),
                            "base": (o.x, o.y)})
        self._lines[index] = out
        return out

    def line_at(self, page: PageItem, local: QPointF) -> dict | None:
        best, area = None, 1e18
        for ln in self.page_lines(page.index):
            r = ln["rect"].adjusted(-1.5, -1.5, 1.5, 1.5)
            if r.contains(local) and r.width() * r.height() < area:
                best, area = ln, r.width() * r.height()
        return best

    def hover_line(self, page: PageItem | None, local: QPointF | None):
        ln = self.line_at(page, local) if (page is not None and local is not None and self.doc) else None
        if ln is None:
            if self._hover is not None:
                self._hover.hide()
            return
        if self._hover is None or self._hover.scene() is None:
            self._hover = QGraphicsRectItem()
            self._hover.setPen(QPen(QColor(theme.C["accent"]), 0, Qt.DashLine))
            self._hover.setBrush(QBrush(QColor(229, 83, 61, 22)))
            self._hover.setZValue(800)
        self._hover.setParentItem(page)
        self._hover.setRect(ln["rect"].adjusted(-1, -1, 1, 1))
        self._hover.show()

    def _cover_color(self, index: int, r: QRectF) -> str:
        """Satırın arka plan rengi (çoğunlukla beyaz): çevresindeki noktalardan örneklenir."""
        try:
            pix = self._pix1.get(index)
            if pix is None:
                pix = self.doc[index].get_pixmap(matrix=fitz.Matrix(1, 1), alpha=False)
                self._pix1[index] = pix
            pts = [(r.left() - 2, r.top() - 1), (r.right() + 2, r.top() - 1), (r.left() - 2, r.bottom() + 1),
                   (r.right() + 2, r.bottom() + 1), (r.center().x(), r.top() - 1.5), (r.center().x(), r.bottom() + 1.5)]
            count: dict = {}
            for x, y in pts:
                xi, yi = int(min(max(x, 0), pix.width - 1)), int(min(max(y, 0), pix.height - 1))
                c = tuple(pix.pixel(xi, yi)[:3])
                count[c] = count.get(c, 0) + 1
            c = max(count, key=count.get)
            return "#%02X%02X%02X" % c
        except Exception:
            return "#FFFFFF"

    def edit_line_at(self, page: PageItem, local: QPointF):
        hit = self._item_at(page, local, ("textedit", "text"))
        if hit is not None:
            self.scene.clearSelection()
            hit.setSelected(True)
            hit.start_edit()
            return
        ln = self.line_at(page, local)
        if ln is None:
            has_text = bool(self.page_lines(page.index))
            self.say("Bu noktada düzenlenebilir yazı yok." if has_text else
                     "Bu sayfada düzenlenebilir yazı yok (taranmış olabilir). 'Beyazla kapat' + 'Yazı ekle' kullanın.")
            return
        self.hover_line(None, None)
        r = ln["rect"]
        props = self.props_for("textedit")
        props.update(text=ln["text"], orig_text=ln["text"], family=ln["family"], bold=ln["bold"],
                     italic=ln["italic"], size=ln["size"], color=ln["color"], underline=False, align="left",
                     opacity=1.0, auto_width=True, orig=[r.left(), r.top(), r.right(), r.bottom()],
                     anchor=[ln["base"][0], ln["base"][1]], cover=self._cover_color(page.index, r))
        item = BoxItem("textedit", QRectF(r.left() - PAD_X, r.top(), r.width(), r.height()), props)
        item.is_new = True
        item.setZValue(self._top_z(page) + 1)
        item.attach(page)
        item.fit_text()
        self.scene.clearSelection()
        item.setSelected(True)
        item.start_edit()
        self.say(f"Düzenleniyor: {ln['family'].title()} {ln['size']:g} pt. Bitirmek için başka yere tıklayın.")

    # --- resim, imza, damga, not
    def _stamp_props(self, text: str, color: str, allow_date: bool = True) -> dict:
        p = self.props_for("stamp")
        with_date = allow_date and getattr(self, "stamp_date", None) is not None and self.stamp_date.isChecked()
        p.update(text=text, color=color, sub=today_text() if with_date else "")
        return p

    def choose_stamp(self, text: str, color: str, allow_date: bool = True):
        self.pending = self._stamp_props(text, color, allow_date)
        self.set_tool("stamp")

    def _custom_stamp(self):
        text, ok = QInputDialog.getText(self, "Özel damga", "Damga yazısı:")
        if ok and text.strip():
            self.choose_stamp(text.strip().upper() if text.islower() else text.strip(), "#D92D20")

    def place_pending(self, tool: str, page: PageItem, local: QPointF):
        if tool == "stamp":
            props = copy.deepcopy(self.pending) if self.pending.get("text") else self._stamp_props("TASLAK", "#D92D20")
            w, h = stamp_size(props)
            item = BoxItem("stamp", QRectF(local.x() - w / 2, local.y() - h / 2, w, h), props)
        else:
            path = self.pending.get("path")
            if not path:
                return
            pm = QPixmap(str(path))
            if pm.isNull():
                self.say("Resim okunamadı.")
                return
            w = 160.0 if tool == "sign" else min(260.0, page.rect().width() * 0.4)
            h = w * pm.height() / max(1, pm.width())
            props = self.props_for(tool)
            props["path"] = str(path)
            item = BoxItem(tool, QRectF(local.x() - w / 2, local.y() - h / 2, w, h), props)
        self._clamp(item, page)
        self.finish_creation(item, page)
        self.pending = {}
        self.set_tool("select")
        item.setSelected(True)

    def new_note(self, page: PageItem, local: QPointF):
        text, ok = QInputDialog.getMultiLineText(self, "Not ekle", "Not:")
        if not ok or not text.strip():
            return
        props = self.props_for("note")
        props["text"] = text.strip()
        item = BoxItem("note", QRectF(local.x(), local.y(), 20, 20), props)
        self.finish_creation(item, page)
        self.set_tool("select")
        item.setSelected(True)

    def edit_note(self, item: BoxItem):
        text, ok = QInputDialog.getMultiLineText(self, "Notu düzenle", "Not:", item.props.get("text", ""))
        if ok and text.strip():
            before = item.state()
            item.props["text"] = text.strip()
            item.setToolTip(text.strip())
            self.push(StateCmd([(item, before, item.state())], "note"))

    def _clamp(self, item: EdItem, page: PageItem):
        b = item.page_bounds()
        pr = page.rect()
        dx = -b.left() if b.left() < 0 else (pr.width() - b.right() if b.right() > pr.width() else 0)
        dy = -b.top() if b.top() < 0 else (pr.height() - b.bottom() if b.bottom() > pr.height() else 0)
        if dx or dy:
            item.offset(dx, dy)

    def _top_z(self, page: PageItem) -> float:
        return max([it.zValue() for it in page.edit_items()] + [0.0])

    def finish_creation(self, item: EdItem, page: PageItem):
        if item.zValue() == 0:
            item.setZValue(self._top_z(page) + 1)
        if item.parentItem() is not page:
            item.attach(page)
        self.push(AddCmd([(item, page)]))

    # --- yazıyı izleyen işaretler
    def page_words(self, index: int) -> list[tuple]:
        if index in self._words:
            return self._words[index]
        page = self.doc[index]
        m = page.rotation_matrix
        out = []
        try:
            words = page.get_text("words")
        except Exception:
            words = []
        for w in words:
            r = fitz.Rect(w[:4]) * m
            out.append((QRectF(r.x0, r.y0, r.width, r.height), int(w[5]), int(w[6]), int(w[7])))
        out.sort(key=lambda t: (t[1], t[2], t[3]))
        self._words[index] = out
        return out

    def _nearest_word(self, words: list, pt: QPointF) -> int:
        best, score = -1, 1e18
        for i, (r, *_rest) in enumerate(words):
            dy = 0.0 if r.top() <= pt.y() <= r.bottom() else min(abs(pt.y() - r.top()), abs(pt.y() - r.bottom()))
            dx = 0.0 if r.left() <= pt.x() <= r.right() else min(abs(pt.x() - r.left()), abs(pt.x() - r.right()))
            s = dy * 6 + dx
            if s < score:
                best, score = i, s
        return best

    def select_words(self, page: PageItem, a: QPointF, b: QPointF) -> list[QRectF]:
        """a noktasından b noktasına, okuma sırasına göre kelimeleri seçer; her satır için bir dikdörtgen döner."""
        words = self.page_words(page.index)
        if not words or QLineF(a, b).length() < 2:
            return []
        i, j = self._nearest_word(words, a), self._nearest_word(words, b)
        if i < 0 or j < 0:
            return []
        # başlangıç noktası hiçbir yazıya yakın değilse yazı seçimi sayma
        ra = words[i][0].adjusted(-14, -10, 14, 10)
        if not ra.contains(a):
            return []
        if i > j:
            i, j = j, i
        lines: dict[tuple, QRectF] = {}
        for r, blk, ln, _wn in words[i:j + 1]:
            key = (blk, ln)
            lines[key] = lines[key].united(r) if key in lines else QRectF(r)
        return list(lines.values())

    # ---------------------------------------------------------------- geri al / yinele
    def push(self, cmd):
        top = self.undo_stack[-1] if self.undo_stack else None
        # art arda gelen aynı ayar değişikliği (ör. boyut kutusunda tıklamalar, ok tuşları) tek adımda geri alınır
        if (isinstance(cmd, StateCmd) and isinstance(top, StateCmd) and cmd.tag == top.tag and
                cmd.tag.startswith(("prop:", "nudge")) and cmd.when - top.when < 1.2 and
                [c[0] for c in cmd.changes] == [c[0] for c in top.changes]):
            top.changes = [(it, old[1], new[2]) for old, new, it in
                           ((o, n, o[0]) for o, n in zip(top.changes, cmd.changes))]
            top.when = cmd.when
        else:
            self.undo_stack.append(cmd)
            if len(self.undo_stack) > 300:
                del self.undo_stack[0]
        self.redo_stack.clear()
        self.dirty = True
        self._update_buttons()
        self._update_title()

    def undo(self):
        if self.editing_item is not None:
            return
        if not self.undo_stack:
            return
        cmd = self.undo_stack.pop()
        self.scene.clearSelection()
        cmd.undo()
        self.redo_stack.append(cmd)
        self.dirty = True
        self._update_buttons()
        self._update_title()

    def redo(self):
        if self.editing_item is not None or not self.redo_stack:
            return
        cmd = self.redo_stack.pop()
        self.scene.clearSelection()
        cmd.redo()
        self.undo_stack.append(cmd)
        self.dirty = True
        self._update_buttons()
        self._update_title()

    def _update_buttons(self):
        self.undo_btn.setEnabled(bool(self.undo_stack))
        self.redo_btn.setEnabled(bool(self.redo_stack))

    # ---------------------------------------------------------------- seçim işlemleri
    def delete_selected(self):
        if self.editing_item is not None:
            return
        sel = self.selected_items()
        if not sel:
            return
        ghosts, removed = [], []
        for it in sel:
            if it.kind == "textedit" and it.props.get("text"):
                before = it.state()
                it.props["text"] = ""
                it.props["deleted"] = True
                it.fit_text()
                ghosts.append((it, before, it.state()))
            else:
                removed.append((it, it.parentItem()))
        for it, _ in removed:
            it.detach()
        if removed:
            self.push(RemoveCmd(removed))
        if ghosts:
            self.push(StateCmd(ghosts, "erase"))
            self.say("Satır silinecek (kaydedince). Geri almak için Ctrl+Z.")

    def select_all(self):
        if self.editing_item is not None or self.find_edit.hasFocus():
            return
        pg = self.current_page_item()
        if pg is not None:
            self.set_tool("select")
            for it in pg.edit_items():
                it.setSelected(True)

    def nudge(self, dx: float, dy: float):
        changes = []
        for it in self.selected_items():
            before = it.state()
            it.offset(dx, dy)
            if it.kind == "textedit":
                it.props["free"] = True
            changes.append((it, before, it.state()))
        if changes:
            self.push(StateCmd(changes, "nudge"))

    def _system_clipboard_changed(self):
        self._clip_fresh = False

    def copy(self):
        if self.editing_item is not None:
            return
        sel = self.selected_items()
        if not sel:
            return
        self.clipboard = [it.to_dict() for it in sel]
        texts = [it.props.get("text", "") for it in sel if it.kind in ("text", "textedit", "note")]
        QApplication.clipboard().setText("\n".join(t for t in texts if t))
        self._clip_fresh = True
        self.say(f"{len(sel)} öğe kopyalandı.")

    def cut(self):
        if self.editing_item is not None:
            return
        self.copy()
        self.delete_selected()

    def _paste_dicts(self, dicts: list[dict], page: PageItem, at: QPointF | None, shift: float = 12.0):
        items = []
        for d in dicts:
            d = copy.deepcopy(d)
            if d["kind"] == "textedit":  # kopyası artık bağımsız bir yazıdır
                d["kind"] = "text"
                for k in ("orig", "orig_text", "anchor", "cover", "free", "deleted"):
                    d["props"].pop(k, None)
            it = make_item(d)
            it.setZValue(self._top_z(page) + 1 + len(items))
            it.attach(page)
            items.append(it)
        if not items:
            return []
        bounds = items[0].page_bounds()
        for it in items[1:]:
            bounds = bounds.united(it.page_bounds())
        if at is not None:
            dx, dy = at.x() - bounds.left(), at.y() - bounds.top()
        else:
            dx = dy = shift
        pr = page.rect()
        dx = min(max(dx, -bounds.left()), pr.width() - bounds.right())
        dy = min(max(dy, -bounds.top()), pr.height() - bounds.bottom())
        for it in items:
            it.offset(dx, dy)
        self.push(AddCmd([(it, page) for it in items]))
        self.set_tool("select")
        self.scene.clearSelection()
        for it in items:
            it.setSelected(True)
        return items

    def paste(self):
        if self.editing_item is not None or not self.doc:
            return
        sp = self.view.last_scene_pos
        page = self.view.page_at(sp) if sp is not None and self.view.underMouse() else None
        at = page.mapFromScene(sp) if page is not None else None
        page = page or self.current_page_item()
        if page is None:
            return
        if self.clipboard and self._clip_fresh:
            self._paste_dicts(self.clipboard, page, at)
            return
        cb = QApplication.clipboard()
        md = cb.mimeData()
        if md is not None and md.hasImage():
            img = cb.image()
            if not img.isNull():
                folder = Path(tempfile.gettempdir()) / "dosyaaraclari_pano"
                folder.mkdir(exist_ok=True)
                path = folder / f"pano_{int(time.time() * 1000)}.png"
                img.save(str(path), "PNG")
                self.pending = {"path": str(path)}
                center = at or QPointF(page.rect().width() / 2, page.rect().height() / 2)
                self.place_pending("image", page, center)
                return
        text = cb.text()
        if text.strip():
            props = self.props_for("text")
            props.update(text=text.strip(), auto_width=True)
            pos = at or QPointF(page.rect().width() * 0.15, page.rect().height() * 0.15)
            item = BoxItem("text", QRectF(pos.x(), pos.y(), 20, 14), props)
            item.attach(page)
            item.fit_text()
            self._clamp(item, page)
            self.finish_creation(item, page)
            self.set_tool("select")
            item.setSelected(True)
        elif self.clipboard:
            self._paste_dicts(self.clipboard, page, at)

    def duplicate(self):
        if self.editing_item is not None:
            return
        sel = self.selected_items()
        if not sel:
            return
        by_page: dict = {}
        for it in sel:
            by_page.setdefault(it.parentItem(), []).append(it.to_dict())
        for page, dicts in by_page.items():
            self._paste_dicts(dicts, page, None)

    def copy_to_all_pages(self):
        sel = self.selected_items()
        if not sel or len(self.pages) < 2:
            return
        pairs = []
        for it in sel:
            src = it.parentItem()
            d = it.to_dict()
            if d["kind"] == "textedit":
                d["kind"] = "text"
                for k in ("orig", "orig_text", "anchor", "cover", "free", "deleted"):
                    d["props"].pop(k, None)
            for pg in self.pages:
                if pg is src:
                    continue
                new = make_item(copy.deepcopy(d))
                new.setZValue(self._top_z(pg) + 1)
                new.attach(pg)
                self._clamp(new, pg)
                pairs.append((new, pg))
        if pairs:
            self.push(AddCmd(pairs))
            self.say(f"Seçili öğeler diğer {len(self.pages) - 1} sayfaya kopyalandı.")

    def reorder(self, front: bool):
        changes = []
        for it in self.selected_items():
            page = it.parentItem()
            zs = [o.zValue() for o in page.edit_items() if o is not it] or [0.0]
            before = it.state()
            it.setZValue(max(zs) + 1 if front else max(-400.0, min(zs) - 1))
            changes.append((it, before, it.state()))
        if changes:
            self.push(StateCmd(changes, ""))

    def context_menu(self, scene_pos: QPointF, global_pos):
        if not self.doc:
            return
        self.commit_edit()
        hit = None
        for it in self.scene.items(scene_pos):
            if isinstance(it, EdItem):
                hit = it
                break
        if hit is not None and not hit.isSelected():
            self.scene.clearSelection()
            hit.setSelected(True)
        self.view.last_scene_pos = scene_pos
        menu = QMenu(self)
        sel = self.selected_items()
        c = theme.C["text"]
        if sel:
            if len(sel) == 1 and sel[0].kind in ("text", "textedit"):
                menu.addAction(icons.icon("type", c), "Yazıyı düzenle", sel[0].start_edit)
            if len(sel) == 1 and sel[0].kind == "note":
                menu.addAction(icons.icon("note", c), "Notu düzenle", lambda: self.edit_note(sel[0]))
            menu.addAction(icons.icon("copy", c), "Kopyala\tCtrl+C", self.copy)
            menu.addAction(icons.icon("scissors", c), "Kes\tCtrl+X", self.cut)
            menu.addAction(icons.icon("pages", c), "Çoğalt\tCtrl+D", self.duplicate)
            if len(self.pages) > 1:
                menu.addAction(icons.icon("grid", c), "Tüm sayfalara kopyala", self.copy_to_all_pages)
            menu.addSeparator()
            menu.addAction(icons.icon("front", c), "En öne getir", lambda: self.reorder(True))
            menu.addAction(icons.icon("backward", c), "En arkaya gönder", lambda: self.reorder(False))
            menu.addSeparator()
            menu.addAction(icons.icon("trash", theme.C["err"]), "Sil\tDelete", self.delete_selected)
        else:
            a = menu.addAction(icons.icon("paste", c), "Yapıştır\tCtrl+V", self.paste)
            cb = QApplication.clipboard().mimeData()
            a.setEnabled(bool(self.clipboard) or (cb is not None and (cb.hasImage() or cb.hasText())))
            menu.addSeparator()
            menu.addAction(icons.icon("type", c), "Buraya yazı ekle", lambda: self._menu_text(scene_pos))
            menu.addAction(icons.icon("fit_width", c), "Genişliğe sığdır", self.fit_width)
            menu.addAction(icons.icon("fit_page", c), "Sayfaya sığdır", self.fit_page)
        menu.exec(global_pos)

    def _menu_text(self, scene_pos: QPointF):
        page = self.view.page_at(scene_pos)
        if page is not None:
            self.set_tool("text")
            self.new_text(page, page.mapFromScene(scene_pos))

    # ---------------------------------------------------------------- bul
    def show_find(self):
        self.find_bar.show()
        self.find_edit.setFocus()
        self.find_edit.selectAll()
        if self.find_edit.text():
            self.run_find()

    def hide_find(self):
        self.find_bar.hide()
        self._clear_hits()
        self.view.setFocus()

    def _clear_hits(self):
        for h in self._hit_items:
            if h.scene() is not None:
                h.scene().removeItem(h)
        self._hit_items = []
        self._hits = []
        self._hit_index = -1
        self.find_count.setText("")

    def run_find(self):
        self._clear_hits()
        q = self.find_edit.text().strip()
        if not self.doc or len(q) < 2:
            if q and self.doc:
                self.find_count.setText("En az 2 harf")
            return
        for i in range(self.doc.page_count):
            page = self.doc[i]
            try:
                found = page.search_for(q)
            except Exception:
                found = []
            m = page.rotation_matrix
            for r in found:
                r = r * m
                self._hits.append((i, QRectF(r.x0, r.y0, r.width, r.height)))
            if len(self._hits) > 3000:
                break
        for i, r in self._hits:
            h = QGraphicsRectItem(r.adjusted(-0.5, -0.5, 0.5, 0.5), self.pages[i])
            h.setPen(QPen(Qt.NoPen))
            h.setBrush(QColor(255, 196, 0, 95))
            h.setZValue(900)
            self._hit_items.append(h)
        if not self._hits:
            self.find_count.setText("Bulunamadı")
            return
        start = next((k for k, (i, _) in enumerate(self._hits) if i >= self._current_page), 0)
        self._goto_hit(start)

    def _goto_hit(self, k: int):
        if not self._hits:
            return
        if 0 <= self._hit_index < len(self._hit_items):
            self._hit_items[self._hit_index].setBrush(QColor(255, 196, 0, 95))
        self._hit_index = k % len(self._hits)
        i, r = self._hits[self._hit_index]
        item = self._hit_items[self._hit_index]
        item.setBrush(QColor(229, 83, 61, 130))
        self.view.centerOn(item)
        self._set_current(i)
        self.find_count.setText(f"{self._hit_index + 1} / {len(self._hits)}" + ("+" if len(self._hits) > 3000 else ""))
        self.schedule_render()

    def find_step(self, d: int):
        if not self._hits:
            if self.find_bar.isVisible():
                self.run_find()
            return
        self._goto_hit(self._hit_index + d)

    def mark_hits(self):
        """Bulunan tüm yerleri kalıcı vurguya çevirir."""
        if not self._hits:
            return
        pairs = []
        by_page: dict[int, list[QRectF]] = {}
        for i, r in self._hits:
            by_page.setdefault(i, []).append(r)
        for i, rects in by_page.items():
            it = MarkupItem("highlight", rects, self.props_for("highlight"))
            pg = self.pages[i]
            it.setZValue(self._top_z(pg) + 1)
            it.attach(pg)
            pairs.append((it, pg))
        n = len(self._hits)
        self._clear_hits()
        self.push(AddCmd(pairs))
        self.say(f"{n} yer vurgulandı.")

    # ---------------------------------------------------------------- kaydet
    def has_changes(self) -> bool:
        return any(p.edit_items() for p in self.pages)

    def write_pdf(self, out: str | Path):
        """Öğeleri kaynak PDF'in bir kopyasına işleyip 'out' yoluna yazar."""
        self.commit_edit()
        doc = open_pdf(self.path)
        try:
            touched = []
            for page_item in self.pages:
                its = page_item.edit_items()
                if its:
                    apply_items(doc[page_item.index], its)
                    touched.append(page_item.index)
            try:
                doc.subset_fonts()
            except Exception:
                pass
            fix_text_maps(doc, touched)  # eklenen yazı kopyalanınca/aranınca boşluk ve tire doğru çıksın
            doc.save(str(out), garbage=3, deflate=True)
        finally:
            doc.close()

    def save(self):
        if not self.doc:
            return
        self.commit_edit()
        if not self.has_changes():
            QMessageBox.information(self, "Değişiklik yok", "Henüz sayfaya bir şey eklemediniz.")
            return
        suffix = "_imzali" if self.sign_mode else "_duzenlenmis"
        default = unique_path(self.path.with_name(self.path.stem + suffix + ".pdf"))
        out, _ = QFileDialog.getSaveFileName(self, "Kaydet", str(default), "PDF (*.pdf)")
        if not out:
            return
        if Path(out).resolve() == self.path.resolve():
            QMessageBox.warning(self, "Farklı bir ad seçin", "Kaynak dosyanın üzerine yazılamaz; yeni bir ad seçin.")
            return
        try:
            self.write_pdf(out)
        except Exception as e:
            QMessageBox.warning(self, "Kaydedilemedi", f"Dosya kaydedilemedi: {e}")
            return
        self.dirty = False
        self._update_title()
        self.say(f"Kaydedildi: {out}")
        reveal(out)
