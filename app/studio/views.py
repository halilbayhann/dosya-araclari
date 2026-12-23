"""PDF Sayfa Düzenleyici görünüm parçaları: sayfa kutucuğu, belge satırı, önizleme ve iletişim pencereleri."""
from __future__ import annotations

import json
import math

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QFontMetrics, QPainter, QPen, QPixmap, QTransform
from PySide6.QtCore import QMimeData
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFrame, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem,
                               QPushButton, QRadioButton, QSpinBox, QStyle, QStyledItemDelegate, QTextBrowser,
                               QToolButton, QVBoxLayout, QWidget)

from ..ops.pages import NUP_CHOICES
from ..ui import icons, theme
from ..ui.widgets import icon_label, label, push

MIME = "application/x-pdf-sayfa-duzenleyici"
UID = Qt.UserRole


# ------------------------------------------------------------------ sayfa kutucuğu
class PageDelegate(QStyledItemDelegate):
    def __init__(self, studio):
        super().__init__()
        self.st = studio

    def sizeHint(self, option, index):
        return self.st.grid_size()

    def paint(self, p: QPainter, opt, index):
        st = self.st
        ref = st.ref(index.data(UID))
        if ref is None:
            return
        c = theme.C
        r = QRectF(opt.rect).adjusted(4, 4, -4, -4)
        selected = bool(opt.state & QStyle.State_Selected)
        hover = bool(opt.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if selected:
            p.setBrush(QColor(c["accent_soft"]))
            p.setPen(QPen(QColor(c["accent"]), 2))
            p.drawRoundedRect(r, 9, 9)
        elif hover:
            p.setBrush(QColor(c["hover"]))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r, 9, 9)
        t = st.thumb_size
        area = QRectF(r.x() + (r.width() - t) / 2, r.y() + 8, t, t)
        w, h = st.ws.page_size(ref)
        s = min(t / w, t / h)
        pw, ph = w * s, h * s
        page = QRectF(area.center().x() - pw / 2, area.bottom() - ph, pw, ph)
        p.fillRect(page.translated(2, 3), QColor(0, 0, 0, 38))
        p.fillRect(page, QColor("#FFFFFF"))
        if ref.src is not None:
            pm = st.thumbs.get(ref.src, ref.index, st.render_px())
            if pm is not None and not pm.isNull():
                p.save()
                p.translate(page.center())
                p.rotate(ref.rot)
                dw, dh = (ph, pw) if ref.rot % 180 else (pw, ph)
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawPixmap(QRectF(-dw / 2, -dh / 2, dw, dh), pm, QRectF(pm.rect()))
                p.restore()
            else:
                p.setPen(QColor("#9AA1B2"))
                p.drawText(page, Qt.AlignCenter, "…")
        else:
            p.setPen(QColor("#9AA1B2"))
            p.drawText(page, Qt.AlignCenter, "Boş")
        p.setPen(QPen(QColor("#C3C9D4"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(page)
        color = QColor(st.ws.sources[ref.src].color if ref.src is not None else "#9AA1B2")
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(page.x(), area.bottom() + 5, page.width(), 4), 2, 2)
        f = QFont(opt.font)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(c["accent"] if selected else c["text"]))
        p.drawText(QRectF(r.x(), area.bottom() + 12, r.width(), 18), Qt.AlignHCenter | Qt.AlignVCenter,
                   str(index.row() + 1))
        f.setBold(False)
        f.setPointSizeF(max(7.0, f.pointSizeF() - 1.5))
        p.setFont(f)
        p.setPen(QColor(c["muted"]))
        text = QFontMetrics(f).elidedText(st.ws.label(ref), Qt.ElideMiddle, int(r.width()) - 8)
        p.drawText(QRectF(r.x(), area.bottom() + 30, r.width(), 16), Qt.AlignHCenter | Qt.AlignVCenter, text)
        if ref.rot:
            p.setPen(QColor(c["accent"]))
            p.drawText(QRectF(page.right() - 26, page.top() + 2, 24, 14), Qt.AlignRight, f"{ref.rot}°")
        p.restore()


# ------------------------------------------------------------------ belge satırındaki sayfa listesi
class RowList(QListWidget):
    def __init__(self, studio, row_uid: str):
        super().__init__()
        self.st = studio
        self.row_uid = row_uid
        self.drop_index: int | None = None
        self.setObjectName("RowList")
        self.setViewMode(QListView.IconMode)
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        # setMovement(Static) sürüklemeyi ve iç alanın (viewport) bırakma kabulünü kapatır;
        # gerçek sürükle-bırak olayları viewport'a geldiği için ikisi de yeniden açılmalı
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setMouseTracking(True)
        self.setItemDelegate(studio.delegate)
        self.setGridSize(studio.grid_size())
        self.itemSelectionChanged.connect(studio.selection_changed)

    def set_pages(self, refs, selected: set[str]):
        self.blockSignals(True)
        self.clear()
        g = self.st.grid_size()
        ws = self.st.ws
        for ref in refs:
            it = QListWidgetItem()
            it.setData(UID, ref.uid)
            it.setSizeHint(g)
            src = str(ws.sources[ref.src].path) if ref.src is not None else "boş sayfa"
            rot = f" · {ref.rot}° döndürüldü" if ref.rot else ""
            it.setToolTip(f"{ws.label(ref)}\n{ws.size_text(ref)}{rot}\n{src}")
            self.addItem(it)
            if ref.uid in selected:
                it.setSelected(True)
        self.blockSignals(False)
        self.fit_height()

    def selected_uids(self) -> list[str]:
        return [self.item(i).data(UID) for i in range(self.count()) if self.item(i).isSelected()]

    def apply_grid(self):
        self.setGridSize(self.st.grid_size())
        for i in range(self.count()):
            self.item(i).setSizeHint(self.st.grid_size())
        self.fit_height()

    def fit_height(self):
        g = self.st.grid_size()
        n = self.count()
        avail = max(g.width(), self.viewport().width() or self.width())
        per = max(1, avail // g.width())
        h = math.ceil(n / per) * g.height() + 6 if n else 84
        if self.height() != h:
            self.setFixedHeight(h)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self.fit_height)

    # ---- seçim ve fare
    def mousePressEvent(self, e):
        it = self.itemAt(e.position().toPoint())
        self.st.set_active_row(self.row_uid)
        if not (e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)) and not (it and it.isSelected()):
            self.st.clear_selection(except_list=self)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        it = self.itemAt(e.position().toPoint())
        if it:
            self.st.preview_page(it.data(UID))

    def contextMenuEvent(self, e):
        it = self.itemAt(e.pos())
        self.st.set_active_row(self.row_uid)
        if it and not it.isSelected():
            self.st.clear_selection()
            it.setSelected(True)
        self.st.page_menu(e.globalPos(), self.row_uid, self._index_at(e.pos()) if not it else self.row(it))

    # ---- sürükle-bırak
    def startDrag(self, actions):
        uids = self.st.selected_uids()
        if not uids:
            return
        mime = QMimeData()
        mime.setData(MIME, json.dumps(uids).encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        pm = self.st.drag_pixmap(uids)
        drag.setPixmap(pm)
        drag.setHotSpot(QPoint(pm.width() // 2, 16))
        drag.exec(Qt.MoveAction | Qt.CopyAction, Qt.MoveAction)
        self.st.stop_autoscroll()

    def _ok(self, e) -> bool:
        return e.mimeData().hasFormat(MIME) or e.mimeData().hasUrls()

    def dragEnterEvent(self, e):
        if self._ok(e):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if not self._ok(e):
            e.ignore()
            return
        pos = e.position().toPoint()
        self.drop_index = self._index_at(pos)
        self.viewport().update()
        copy = e.mimeData().hasFormat(MIME) and bool(e.modifiers() & Qt.ControlModifier)
        e.setDropAction(Qt.CopyAction if copy else Qt.MoveAction)
        e.accept()
        self.st.autoscroll()

    def dragLeaveEvent(self, e):
        self.drop_index = None
        self.viewport().update()

    def dropEvent(self, e):
        idx = self._index_at(e.position().toPoint())
        self.drop_index = None
        self.viewport().update()
        self.st.stop_autoscroll()
        md = e.mimeData()
        if md.hasFormat(MIME):
            copy = bool(e.modifiers() & Qt.ControlModifier)
            uids = json.loads(bytes(md.data(MIME)).decode("utf-8"))
            e.setDropAction(Qt.CopyAction if copy else Qt.MoveAction)
            e.accept()
            QTimer.singleShot(0, lambda: self.st.do_move(uids, self.row_uid, idx, copy))
        elif md.hasUrls():
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            e.acceptProposedAction()
            QTimer.singleShot(0, lambda: self.st.add_files(paths, self.row_uid, idx))

    def _index_at(self, pos) -> int:
        n = self.count()
        if n == 0:
            return 0
        best, bestd = 0, float("inf")
        for i in range(n):
            r = self.visualItemRect(self.item(i))
            if r.contains(pos):
                return i if pos.x() < r.center().x() else i + 1
            d = (r.center().x() - pos.x()) ** 2 + ((r.center().y() - pos.y()) * 3) ** 2
            if d < bestd:
                best, bestd = i, d
        r = self.visualItemRect(self.item(best))
        return best if pos.x() < r.center().x() else best + 1

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        c = theme.C
        if self.count() == 0:
            r = self.viewport().rect().adjusted(8, 8, -8, -8)
            p.setPen(QPen(QColor(c["accent"] if self.drop_index is not None else c["border"]), 2, Qt.DashLine))
            p.drawRoundedRect(r, 10, 10)
            p.setPen(QColor(c["muted"]))
            p.drawText(r, Qt.AlignCenter, "Bu belge boş — sayfaları ya da dosyaları buraya sürükleyin")
        elif self.drop_index is not None:
            if self.drop_index < self.count():
                r = self.visualItemRect(self.item(self.drop_index))
                x = r.left() + 1
            else:
                r = self.visualItemRect(self.item(self.count() - 1))
                x = r.right() - 1
            p.setPen(QPen(QColor(c["accent"]), 4, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(x, r.top() + 10, x, r.bottom() - 10)
        p.end()


# ------------------------------------------------------------------ belge satırı
class RowWidget(QFrame):
    def __init__(self, studio, row):
        super().__init__()
        self.st = studio
        self.uid = row.uid
        self.setObjectName("RowPanel")
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 8, 12, 6)
        v.setSpacing(2)
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(icon_label("file", "muted", 18))
        self.name = QLineEdit(row.name)
        self.name.setObjectName("RowName")
        self.name.setToolTip("Kaydedilecek dosyanın adı (değiştirmek için tıklayın)")
        self.name.setMinimumWidth(200)
        self.name.editingFinished.connect(lambda: studio.rename_row(self.uid, self.name.text()))
        head.addWidget(self.name)
        head.addWidget(label(".pdf", "Muted"))
        self.info = label("", "Muted")
        head.addWidget(self.info)
        head.addStretch(1)
        head.addWidget(label("Kâğıt başına:", "Muted"))
        self.nup = QComboBox()
        self.nup.addItem("1 sayfa", 1)
        for k, text in NUP_CHOICES:
            self.nup.addItem(text, k)
        self.nup.setToolTip("Kaydederken bu kadar sayfayı tek kâğıda yerleştir (kâğıt tasarrufu)")
        self.nup.currentIndexChanged.connect(lambda: studio.set_nup(self.uid, self.nup.currentData()))
        head.addWidget(self.nup)
        split = push("Böl…", "scissors")
        split.setToolTip("Bu belgeyi parçalara ayır: her sayfa ayrı, her N sayfada bir, aralıklara göre…")
        split.clicked.connect(lambda: studio.open_split(self.uid))
        head.addWidget(split)
        save = push("Kaydet", "save")
        save.setToolTip("Yalnızca bu belgeyi PDF olarak kaydet")
        save.clicked.connect(lambda: studio.save_row(self.uid))
        head.addWidget(save)
        more = QToolButton()
        icons.bind(more, "more", "text", 18)
        more.setToolTip("Belge işlemleri: böl, birleştir, ters çevir, önizle…")
        more.setPopupMode(QToolButton.InstantPopup)
        more.clicked.connect(lambda: studio.row_menu(self.uid, more))
        head.addWidget(more)
        v.addLayout(head)
        self.list = RowList(studio, row.uid)
        v.addWidget(self.list)

    def update_from(self, row, selected: set[str], saved: bool):
        if not self.name.hasFocus() and self.name.text() != row.name:
            self.name.setText(row.name)
        n = len(row.pages)
        extra = f" → {math.ceil(n / row.nup)} kâğıt" if row.nup > 1 and n else ""
        self.info.setText(f"  {n} sayfa{extra}" + ("   ✔ kaydedildi" if saved and n else ""))
        self.nup.blockSignals(True)
        self.nup.setCurrentIndex(max(0, self.nup.findData(row.nup)))
        self.nup.blockSignals(False)
        self.list.set_pages(row.pages, selected)

    def set_active(self, on: bool):
        if self.property("active") != on:
            self.setProperty("active", on)
            self.style().unpolish(self)
            self.style().polish(self)


class DropZone(QFrame):
    """Satırların altındaki alan: buraya bırakılan sayfalar/dosyalar yeni belge olur."""
    clicked = Signal()

    def __init__(self, studio):
        super().__init__()
        self.st = studio
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(64)
        self.setCursor(Qt.PointingHandCursor)
        lay = QVBoxLayout(self)
        self.text = QLabel("＋  Yeni belge — sayfaları ya da PDF dosyalarını buraya bırakın veya tıklayın")
        self.text.setAlignment(Qt.AlignCenter)
        self.text.setObjectName("Muted")
        lay.addWidget(self.text)

    def _hot(self, on):
        self.setProperty("hot", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def mouseReleaseEvent(self, e):
        self.clicked.emit()

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME) or e.mimeData().hasUrls():
            self._hot(True)
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        copy = e.mimeData().hasFormat(MIME) and bool(e.modifiers() & Qt.ControlModifier)
        e.setDropAction(Qt.CopyAction if copy else Qt.MoveAction)
        e.accept()
        self.st.autoscroll()

    def dragLeaveEvent(self, e):
        self._hot(False)

    def dropEvent(self, e):
        self._hot(False)
        self.st.stop_autoscroll()
        md = e.mimeData()
        if md.hasFormat(MIME):
            copy = bool(e.modifiers() & Qt.ControlModifier)
            uids = json.loads(bytes(md.data(MIME)).decode("utf-8"))
            e.setDropAction(Qt.CopyAction if copy else Qt.MoveAction)
            e.accept()
            QTimer.singleShot(0, lambda: self.st.pages_to_new_row(uids, copy))
        elif md.hasUrls():
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            e.acceptProposedAction()
            QTimer.singleShot(0, lambda: self.st.add_files(paths))


# ------------------------------------------------------------------ büyük önizleme
class PreviewDialog(QDialog):
    """count: sayfa sayısı; render(i, w, h) -> QImage; caption(i) -> str; rotate(i, derece) isteğe bağlı."""

    def __init__(self, parent, title: str, count: int, render, caption, start: int = 0, rotate=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.count, self.render, self.caption, self.rotate_cb = count, render, caption, rotate
        self.i = max(0, min(start, count - 1))
        scr = parent.screen().availableGeometry() if parent else None
        self.resize(int(scr.width() * 0.6) if scr else 900, int(scr.height() * 0.88) if scr else 900)
        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.prev_btn = push("Önceki", "back")
        self.prev_btn.clicked.connect(lambda: self.go(-1))
        self.next_btn = push("Sonraki ", "forward")
        self.next_btn.setLayoutDirection(Qt.RightToLeft)  # ok yazının sağında dursun
        self.next_btn.clicked.connect(lambda: self.go(1))
        self.cap = QLabel()
        self.cap.setAlignment(Qt.AlignCenter)
        bar.addWidget(self.prev_btn)
        bar.addWidget(self.cap, 1)
        if rotate:
            for icon_name, d in (("rotate_left", -90), ("rotate", 90)):
                b = push("", icon_name)
                b.setToolTip("Sola döndür" if d < 0 else "Sağa döndür")
                b.clicked.connect(lambda _=False, d=d: self._rotate(d))
                bar.addWidget(b)
        bar.addWidget(self.next_btn)
        lay.addLayout(bar)
        self.view = QLabel()
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setMinimumSize(300, 300)
        lay.addWidget(self.view, 1)
        lay.addWidget(label("← → ile sayfa değiştirin · Esc ile kapatın", "Help"))
        QTimer.singleShot(0, self.show_page)

    def go(self, d):
        j = self.i + d
        if 0 <= j < self.count:
            self.i = j
            self.show_page()

    def _rotate(self, d):
        self.rotate_cb(self.i, d)
        self.show_page()

    def show_page(self):
        dpr = self.devicePixelRatioF()
        w, h = max(100, self.view.width()), max(100, self.view.height())
        img = self.render(self.i, int(w * dpr), int(h * dpr))
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        self.view.setPixmap(pm)
        self.cap.setText(f"<b>{self.i + 1} / {self.count}</b>   ·   {self.caption(self.i)}")
        self.prev_btn.setEnabled(self.i > 0)
        self.next_btn.setEnabled(self.i < self.count - 1)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self.show_page)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Right, Qt.Key_PageDown, Qt.Key_Space):
            self.go(1)
        elif e.key() in (Qt.Key_Left, Qt.Key_PageUp, Qt.Key_Backspace):
            self.go(-1)
        else:
            super().keyPressEvent(e)


def rotated(img, deg: int):
    return img.transformed(QTransform().rotate(deg), Qt.SmoothTransformation) if deg % 360 else img


# ------------------------------------------------------------------ önlü-arkalı
class InterleaveDialog(QDialog):
    def __init__(self, parent, rows, active_uid):
        super().__init__(parent)
        self.setWindowTitle("Önlü-arkalı taramayı birleştir")
        self.resize(560, 360)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Tarayıcıda önce tüm ön yüzleri, sonra tüm arka yüzleri taradıysanız sayfaları doğru "
                            "sıraya dizer: 1. ön, 1. arka, 2. ön, 2. arka…", "Muted", wrap=True))
        self.single = QRadioButton("Tek belge: ilk yarısı ön yüzler, ikinci yarısı arka yüzler")
        self.double = QRadioButton("İki ayrı belge: ön yüzler ve arka yüzler")
        grp = QButtonGroup(self)
        grp.addButton(self.single)
        grp.addButton(self.double)
        lay.addWidget(self.single)
        lay.addWidget(self.double)
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Ön yüzler:"))
        self.front = QComboBox()
        row1.addWidget(self.front, 1)
        lay.addLayout(row1)
        row2 = QHBoxLayout()
        self.back_lbl = QLabel("Arka yüzler:")
        row2.addWidget(self.back_lbl)
        self.back = QComboBox()
        row2.addWidget(self.back, 1)
        lay.addLayout(row2)
        for r in rows:
            for cb in (self.front, self.back):
                cb.addItem(f"{r.name}  ({len(r.pages)} sayfa)", r.uid)
        self.front.setCurrentIndex(max(0, self.front.findData(active_uid)))
        if len(rows) > 1:
            self.back.setCurrentIndex(1 if self.front.currentIndex() == 0 else 0)
        self.reverse = QCheckBox("Arka yüzler ters sırada (deste çevrilip tarandıysa — çoğu tarayıcıda böyledir)")
        self.reverse.setChecked(True)
        lay.addWidget(self.reverse)
        lay.addStretch(1)
        self.single.toggled.connect(self._mode)
        (self.double if len(rows) > 1 else self.single).setChecked(True)
        self.double.setEnabled(len(rows) > 1)
        self._mode()
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Sırala")
        bb.button(QDialogButtonBox.Cancel).setText("Vazgeç")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _mode(self):
        two = self.double.isChecked()
        self.back.setVisible(two)
        self.back_lbl.setVisible(two)

    def _accept(self):
        if self.double.isChecked() and self.front.currentData() == self.back.currentData():
            self.back_lbl.setText("Arka yüzler: (ön yüzlerden farklı bir belge seçin)")
            return
        self.accept()

    def values(self):
        return (self.front.currentData(), self.back.currentData() if self.double.isChecked() else None,
                self.reverse.isChecked())


# ------------------------------------------------------------------ bölme
SPLIT_MODES = ("each", "every", "ranges", "selection", "parts")


def group_label(g: list[int]) -> str:
    if len(g) == 1:
        return str(g[0] + 1)
    if g == list(range(g[0], g[-1] + 1)):
        return f"{g[0] + 1}-{g[-1] + 1}"
    return f"{g[0] + 1}…{g[-1] + 1}"


class SplitDialog(QDialog):
    """Belgeyi parçalara ayırma. Sonuç: self.groups (0 tabanlı sayfa grupları) ve self.action ('save'/'screen')."""

    def __init__(self, parent, name: str, count: int, selected: list[int], memory: dict | None = None):
        super().__init__(parent)
        memory = memory or {}
        self.count = count
        self.selected = sorted(set(selected))
        self.groups: list[list[int]] = []
        self.action = "save"
        self.setWindowTitle(f"Belgeyi böl — {name}")
        self.resize(620, 470)
        lay = QVBoxLayout(self)
        lay.addWidget(label(f"<b>{name}.pdf</b> · {count} sayfa — nasıl bölünsün?", None))
        self.radios: dict[str, QRadioButton] = {}
        grp = QButtonGroup(self)

        def radio(key, text):
            rb = QRadioButton(text)
            grp.addButton(rb)
            self.radios[key] = rb
            rb.toggled.connect(self._update)
            return rb

        lay.addWidget(radio("each", "Her sayfa ayrı PDF olsun"))
        row = QHBoxLayout()
        row.addWidget(radio("every", "Her"))
        self.every = QSpinBox()
        self.every.setRange(1, max(1, count))
        self.every.setValue(min(int(memory.get("every", 5)), max(1, count)))
        self.every.setSuffix(" sayfada bir böl")
        self.every.valueChanged.connect(lambda: (self.radios["every"].setChecked(True), self._update()))
        row.addWidget(self.every)
        for n in (2, 3, 5, 10):
            b = QPushButton(str(n))
            b.setFixedWidth(40)
            b.setToolTip(f"Her {n} sayfada bir")
            b.clicked.connect(lambda _=False, n=n: (self.every.setValue(min(n, count)),
                                                   self.radios["every"].setChecked(True)))
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(radio("ranges", "Aralıklara göre:"))
        self.ranges = QLineEdit(memory.get("ranges", ""))
        self.ranges.setPlaceholderText("ör: 1-3, 4-10, 11-son  (her aralık ayrı PDF)")
        self.ranges.textChanged.connect(lambda: (self.radios["ranges"].setChecked(True), self._update()))
        row.addWidget(self.ranges, 1)
        lay.addLayout(row)
        sel_text = (f"Seçtiğim sayfalardan böl — seçili her sayfa yeni bir parçanın ilk sayfası olur "
                    f"({len(self.selected)} sayfa seçili)" if self.selected else
                    "Seçtiğim sayfalardan böl (önce bölünecek yerlerdeki sayfaları seçin)")
        lay.addWidget(radio("selection", sel_text))
        self.radios["selection"].setEnabled(any(i > 0 for i in self.selected))
        row = QHBoxLayout()
        row.addWidget(radio("parts", "Eşit parçalara böl:"))
        self.parts = QSpinBox()
        self.parts.setRange(2, max(2, count))
        self.parts.setValue(min(int(memory.get("parts", 2)), max(2, count)))
        self.parts.setSuffix(" parça")
        self.parts.valueChanged.connect(lambda: (self.radios["parts"].setChecked(True), self._update()))
        row.addWidget(self.parts)
        row.addStretch(1)
        lay.addLayout(row)
        self.preview = label("", "DropBanner", wrap=True)
        lay.addWidget(self.preview)
        lay.addWidget(label("• <b>Böl ve kaydet</b>: parçalar seçeceğiniz klasörde '" + name + "_parcalar' klasörüne "
                            "kaydedilir; ekrandaki düzen değişmez.<br>• <b>Yalnızca ekranda böl</b>: parçalar ayrı satırlar "
                            "olur; sayfaları düzenlemeye devam edip sonra kaydedebilirsiniz.", "Help", wrap=True))
        lay.addStretch(1)
        bb = QHBoxLayout()
        bb.addStretch(1)
        cancel = QPushButton("Vazgeç")
        cancel.clicked.connect(self.reject)
        self.screen_btn = QPushButton("Yalnızca ekranda böl")
        self.screen_btn.clicked.connect(lambda: self._finish("screen"))
        self.save_btn = push("Böl ve kaydet…", "save", primary=True)
        self.save_btn.clicked.connect(lambda: self._finish("save"))
        for b in (cancel, self.screen_btn, self.save_btn):
            bb.addWidget(b)
        lay.addLayout(bb)
        start = memory.get("mode", "every")
        if start not in SPLIT_MODES or not self.radios[start].isEnabled():
            start = "every"
        if any(i > 0 for i in self.selected):
            start = "selection"
        self.radios[start].setChecked(True)
        self._update()

    def mode(self) -> str:
        return next(k for k, rb in self.radios.items() if rb.isChecked())

    def plan(self) -> list[list[int]]:
        from ..utils import parse_page_groups
        n, m = self.count, self.mode()
        if m == "each":
            return [[i] for i in range(n)]
        if m == "every":
            k = self.every.value()
            return [list(range(i, min(i + k, n))) for i in range(0, n, k)]
        if m == "ranges":
            groups = parse_page_groups(self.ranges.text(), n) if self.ranges.text().strip() else []
            used = {i for g in groups for i in g}
            rest = [i for i in range(n) if i not in used]
            return groups + ([rest] if rest and groups else [])
        if m == "selection":
            starts = [0] + [i for i in self.selected if i > 0]
            return [list(range(s, starts[j + 1] if j + 1 < len(starts) else n)) for j, s in enumerate(starts)]
        p = min(self.parts.value(), n)
        base, extra = divmod(n, p)
        out, i = [], 0
        for k in range(p):
            size = base + (1 if k < extra else 0)
            out.append(list(range(i, i + size)))
            i += size
        return out

    def _update(self):
        try:
            groups = self.plan()
            err = None
        except Exception as e:  # aralık yazım hatası
            groups, err = [], str(e)
        self.groups = [g for g in groups if g]
        ok = len(self.groups) >= 2
        if err:
            self.preview.setText("⚠ " + err)
        elif not ok:
            self.preview.setText("Bu ayarla belge bölünmüyor (tek parça çıkıyor)." if self.groups
                                 else "Aralıkları yazın.")
        else:
            labels = ", ".join(group_label(g) for g in self.groups[:12])
            more = f" … (+{len(self.groups) - 12})" if len(self.groups) > 12 else ""
            self.preview.setText(f"<b>Sonuç: {len(self.groups)} ayrı PDF</b> — sayfalar: {labels}{more}")
        self.save_btn.setEnabled(ok)
        self.screen_btn.setEnabled(ok)

    def _finish(self, action):
        self.action = action
        self.accept()

    def memory(self) -> dict:
        return {"mode": self.mode() if self.mode() != "selection" else "every", "every": self.every.value(),
                "ranges": self.ranges.text(), "parts": self.parts.value()}


# ------------------------------------------------------------------ kaydetme ayarları
class SaveOptionsDialog(QDialog):
    def __init__(self, parent, opts):
        super().__init__(parent)
        self.setWindowTitle("Kaydetme ayarları")
        self.resize(520, 430)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Bu ayarlar 'Kaydet', 'Tümünü kaydet', 'Böl ve kaydet' ve 'Yazdır' için geçerlidir. "
                            "Kaynak dosyalarınız değişmez.", "Muted", wrap=True))

        def combo(title, items, value):
            lay.addWidget(label(title, "OptLabel"))
            cb = QComboBox()
            for k, text in items:
                cb.addItem(text, k)
            cb.setCurrentIndex(max(0, cb.findData(value)))
            lay.addWidget(cb)
            return cb

        self.compress = combo("Dosya boyutu", [("none", "Olduğu gibi (en yüksek kalite)"),
                                               ("medium", "Sıkıştır — önerilen (resimler 150 DPI)"),
                                               ("high", "Çok sıkıştır — en küçük dosya (resimler 110 DPI)")],
                              opts.compress)
        self.paper = combo("Sayfa boyutu", [("keep", "Her sayfa kendi boyutunda"),
                                            ("A4", "Tüm sayfaları A4'e sığdır (farklı boyutlu PDF'ler birleşince)")],
                           opts.paper)
        self.numbers = combo("Sayfa numarası", [("none", "Ekleme"), ("bc", "Alt orta:  1, 2, 3…"),
                                                ("bc_total", "Alt orta:  Sayfa 1 / 50"), ("br", "Alt sağ:  1, 2, 3…")],
                             opts.numbers)
        self.bookmarks = QCheckBox("Birleştirilen her dosya için yer imi ekle (PDF okuyucunun yan panelinde görünür)")
        self.bookmarks.setChecked(opts.bookmarks)
        lay.addWidget(self.bookmarks)
        lay.addWidget(label("Açılış şifresi (isteğe bağlı)", "OptLabel"))
        prow = QHBoxLayout()
        self.password = QLineEdit(opts.password)
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText("Boş bırakılırsa şifre konmaz")
        prow.addWidget(self.password, 1)
        show = QCheckBox("Göster")
        show.toggled.connect(lambda on: self.password.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        prow.addWidget(show)
        lay.addLayout(prow)
        lay.addWidget(label("Şifre güvenlik için yalnızca program açık kaldığı sürece hatırlanır.", "Help"))
        lay.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Tamam")
        bb.button(QDialogButtonBox.Cancel).setText("Vazgeç")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def apply_to(self, opts):
        opts.compress = self.compress.currentData()
        opts.paper = self.paper.currentData()
        opts.numbers = self.numbers.currentData()
        opts.bookmarks = self.bookmarks.isChecked()
        opts.password = self.password.text()


# ------------------------------------------------------------------ yardım
HELP_HTML = """
<h2>PDF Sayfa Düzenleyici — nasıl kullanılır?</h2>
<p>Eklediğiniz her PDF (ya da resim) bir <b>satır</b> olur. Her satır, kaydedince <b>ayrı bir PDF</b>dir.
Kaynak dosyalarınız hiç değişmez; yaptığınız her şeyi <b>Ctrl+Z</b> ile geri alabilirsiniz.</p>

<h3>Örnek 1 — İki sayfanın yerini değiştirmek</h3>
<ul><li>2. sayfaya tıklayın, <b>Öne al</b>'a basın (ya da <b>Ctrl+←</b>).</li>
<li>Ya da sayfayı tutup sürükleyin; bırakacağınız yerde kırmızı çizgi görünür.</li>
<li>Sağ tık → <b>Taşı</b> → en başa / en sona / <i>şu sıraya</i> (ör. 3. sayfayı 10. sıraya).</li></ul>

<h3>Örnek 2 — 50 sayfalık PDF'i parçalara ayırmak</h3>
<ul><li>Satırdaki <b>Böl…</b> → <i>Her sayfa ayrı</i> (50 dosya) ya da <i>Her 5 sayfada</i> (10 dosya: 1-5, 6-10…).</li>
<li><i>Aralıklara göre</i>: <code>1-10, 11-25</code> → 3 dosya (kalan 26-50 kaybolmaz).</li>
<li><i>Seçtiğim sayfalardan</i>: 10. ve 20. sayfayı seçin → 1-9, 10-19, 20-50.</li>
<li><b>Böl ve kaydet</b> parçaları <code>rapor_parcalar</code> klasörüne yazar (rapor_sayfa-01-05.pdf …).</li></ul>

<h3>Örnek 3 — Birleştirmek ve başka PDF'ten sayfa almak</h3>
<ul><li>İki PDF'i ekleyip <b>Birleştir</b>'e basın ya da bir satırın sayfalarını diğerine sürükleyin.</li>
<li>Başka satırdan tek sayfayı istediğiniz yere sürükleyin; <b>Ctrl</b> basılı bırakırsanız kopyalanır.</li>
<li>Dosya Gezgini'nden bir PDF'i satırın içine, iki sayfanın arasına bırakabilirsiniz.</li></ul>

<h3>Örnek 4 — Akıllı seçim</h3>
<ul><li><b>Seç</b> → <i>Çift sayfalar</i> → <b>Sil</b>: yalnızca tek sayfalar kalır.</li>
<li><b>Seç</b> → <i>Boş sayfalar</i> → Sil: taramadaki boş sayfaları temizler.</li>
<li><b>Seç</b> → <i>Aralık…</i> <code>1-5, 8</code> → <b>Yeni belgeye taşı</b>: bu sayfalar ayrı PDF olur.</li></ul>

<h3>Örnek 5 — Taranmış belgeler</h3>
<ul><li>Önce ön yüzler, sonra arka yüzler tarandıysa <b>Önlü-arkalı</b> sayfaları 1-2-3… sırasına dizer.</li>
<li>Yan çıkan sayfayı seçip <b>Sağa döndür</b>.</li></ul>

<h3>Örnek 6 — Kaydetmeden önce</h3>
<ul><li><b>Kâğıt başına: 4 sayfa</b> → 50 sayfa 13 kâğıda basılır. ⋯ → <i>Çıktıyı önizle</i> ile kontrol edin.</li>
<li><b>Ayarlar</b>: sıkıştırma, A4'e sığdırma, sayfa numarası, yer imi, şifre.</li>
<li><b>Yazdır</b> etkin belgeyi doğrudan yazıcıya gönderir.</li></ul>

<h3>Klavye kısayolları</h3>
<table cellpadding="3">
<tr><td><b>Ctrl+O</b></td><td>Dosya ekle</td><td><b>Ctrl+S</b></td><td>Tümünü kaydet</td></tr>
<tr><td><b>Ctrl+Z / Ctrl+Y</b></td><td>Geri al / yinele</td><td><b>Ctrl+P</b></td><td>Yazdır</td></tr>
<tr><td><b>Ctrl+← / Ctrl+→</b></td><td>Öne al / arkaya al</td><td><b>Ctrl+Home / End</b></td><td>En başa / en sona</td></tr>
<tr><td><b>Ctrl+R / Ctrl+L</b></td><td>Sağa / sola döndür</td><td><b>Delete</b></td><td>Sil</td></tr>
<tr><td><b>Ctrl+C / X / V</b></td><td>Kopyala / kes / yapıştır</td><td><b>Ctrl+D</b></td><td>Çoğalt</td></tr>
<tr><td><b>Ctrl+A</b></td><td>Belgenin tüm sayfaları</td><td><b>Ctrl+I</b></td><td>Seçimi tersine çevir</td></tr>
<tr><td><b>Ctrl+B</b></td><td>Buradan böl</td><td><b>Ctrl+E</b></td><td>Yeni belgeye taşı</td></tr>
<tr><td><b>Boşluk</b></td><td>Büyük önizleme</td><td><b>Esc</b></td><td>Seçimi kaldır</td></tr>
</table>
<p>Programı kapatsanız da son çalışmanız hatırlanır; açınca kaldığınız yerden devam edersiniz.</p>
"""


class HelpDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Yardım — PDF Sayfa Düzenleyici")
        self.resize(760, 760)
        lay = QVBoxLayout(self)
        tb = QTextBrowser()
        tb.setOpenExternalLinks(False)
        c = theme.C
        tb.document().setDefaultStyleSheet(
            f"h2 {{ color: {c['accent']}; }} h3 {{ color: {c['text']}; margin-top: 14px; }} "
            f"code {{ background: {c['surface2']}; font-family: Consolas; font-size: 10pt; }} "
            f"td {{ padding-right: 14px; }}")
        tb.setHtml(HELP_HTML)
        lay.addWidget(tb, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Close).setText("Kapat")
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


def color_dot(color: str, size: int = 14) -> QPixmap:
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(1, 1, size - 2, size - 2), 4, 4)
    p.end()
    return pm


def badge_pixmap(base: QPixmap | None, count: int, size: QSize) -> QPixmap:
    pm = QPixmap(size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    body = QRectF(6, 6, size.width() - 12, size.height() - 12)
    if count > 1:
        p.fillRect(body.translated(5, -4), QColor("#FFFFFF"))
        p.setPen(QPen(QColor("#9AA1B2"), 1))
        p.drawRect(body.translated(5, -4))
    p.fillRect(body, QColor("#FFFFFF"))
    if base is not None and not base.isNull():
        p.drawPixmap(body, base, QRectF(base.rect()))
    p.setPen(QPen(QColor(theme.C["accent"]), 2))
    p.drawRect(body)
    if count > 1:
        p.setBrush(QColor(theme.C["accent"]))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(size.width() - 30, size.height() - 30, 28, 28))
        p.setPen(QColor("#FFFFFF"))
        f = p.font()
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(size.width() - 30, size.height() - 30, 28, 28), Qt.AlignCenter, str(count))
    p.end()
    return pm
