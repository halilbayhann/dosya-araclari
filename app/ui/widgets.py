"""Ortak arayüz parçaları: akış düzeni, araç kartı, dosya listesi, seçenek formu, alan seçici."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import QFileInfo, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFileIconProvider, QFrame, QHBoxLayout, QLabel, QLayout, QLineEdit,
                               QListWidget, QListWidgetItem, QAbstractItemView, QMenu, QPlainTextEdit, QPushButton,
                               QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from ..core import Option, Tool
from ..settings import settings
from ..utils import IMAGE_EXTS, human_size, load_image
from . import icons, theme


# ------------------------------------------------------------------ yardımcılar
def open_path(p: Path | str):
    try:
        os.startfile(str(p))
    except OSError:
        pass


def reveal(p: Path | str):
    p = Path(p)
    if p.is_file():
        subprocess.Popen(["explorer", "/select,", str(p)])
    else:
        open_path(p)


def pixmap_from_fitz(pix: fitz.Pixmap) -> QImage:
    fmt = QImage.Format_RGBA8888 if pix.alpha else QImage.Format_RGB888
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, fmt)
    return img.copy()


def preview_image(path: Path, max_side: int = 900) -> QImage | None:
    """PDF'in ilk sayfasının ya da resmin önizlemesi."""
    try:
        if path.suffix.lower() == ".pdf":
            doc = fitz.open(str(path))
            page = doc[0]
            zoom = max_side / max(page.rect.width, page.rect.height)
            img = pixmap_from_fitz(page.get_pixmap(matrix=fitz.Matrix(zoom, zoom)))
            doc.close()
            return img
        pil = load_image(path).convert("RGBA")
        pil.thumbnail((max_side, max_side))
        data = pil.tobytes("raw", "RGBA")
        return QImage(data, pil.width, pil.height, pil.width * 4, QImage.Format_RGBA8888).copy()
    except Exception:
        return None


def label(text: str, name: str | None = None, wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def icon_label(name: str, role: str = "muted", size: int = 18) -> QLabel:
    """Küçük, tema rengiyle çizilmiş ikon etiketi."""
    lb = QLabel()
    col = {"muted": theme.C["muted"], "accent": theme.C["accent"], "ok": theme.C["ok"], "err": theme.C["err"],
           "warn": theme.C["warn_text"]}.get(role, theme.C["text"])
    lb.setPixmap(icons.pixmap(name, col, size))
    lb.setFixedSize(size, size)
    return lb


def push(text: str, icon_name: str | None = None, role: str = "text", primary: bool = False,
         tip: str = "") -> QPushButton:
    """İkonlu düğme."""
    b = QPushButton((" " + text) if icon_name and text else text)  # ikon ile yazı arasında küçük boşluk
    if primary:
        b.setObjectName("Primary")
        role = "white"
    if icon_name:
        icons.bind(b, icon_name, role, 17)
    if tip:
        b.setToolTip(tip)
    return b


def tool_button(icon_name: str, tip: str = "", checkable: bool = False, size: int = 19, text: str = "") -> QToolButton:
    """Araç çubuğu düğmesi (yalnızca ikon, ya da ikon + yazı)."""
    b = QToolButton()
    icons.bind(b, icon_name, "text", size)
    b.setCheckable(checkable)
    b.setToolTip(tip)
    b.setFocusPolicy(Qt.NoFocus)
    if text:
        b.setText(text)
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    else:
        b.setFixedSize(size + 15, size + 13)
    return b


def toolbar_sep() -> QFrame:
    f = QFrame()
    f.setObjectName("ToolBarSep")
    f.setFixedWidth(9)
    return f


# ------------------------------------------------------------------ akış düzeni
class FlowLayout(QLayout):
    def __init__(self, parent=None, spacing: int = 12):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        return s

    def _layout(self, rect, test):
        x, y, line_h = rect.x(), rect.y(), 0
        for it in self._items:
            if it.widget() and not it.widget().isVisibleTo(it.widget().parentWidget()):
                continue
            hint = it.sizeHint()
            nx = x + hint.width() + self._spacing
            if nx - self._spacing > rect.right() + 1 and line_h > 0:
                x = rect.x()
                y += line_h + self._spacing
                nx = x + hint.width() + self._spacing
                line_h = 0
            if not test:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x = nx
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y()


# ------------------------------------------------------------------ araç kartı
class ToolCard(QFrame):
    clicked = Signal(str)
    pin_changed = Signal(str)

    def __init__(self, tool: Tool, parent=None):
        super().__init__(parent)
        self.tool = tool
        self.setObjectName("Card")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(240, 122)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 13, 14, 10)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(11)
        icon = QLabel()
        icon.setPixmap(icons.tool_tile(tool, 38))
        icon.setFixedSize(38, 38)
        top.addWidget(icon)
        title = label(tool.name, "CardTitle", wrap=True)
        top.addWidget(title, 1)
        top.addSpacing(16)  # sabitleme yıldızına yer
        lay.addLayout(top)
        desc = label(tool.description, "CardDesc", wrap=True)
        desc.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        desc.setMaximumHeight(50)
        lay.addWidget(desc, 1)
        self.setToolTip(tool.description)
        self.star = QToolButton(self)
        self.star.setObjectName("Star")
        self.star.setCursor(Qt.PointingHandCursor)
        self.star.setFixedSize(24, 24)
        self.star.setIconSize(QSize(16, 16))
        self.star.move(self.width() - 31, 8)
        self.star.clicked.connect(self._toggle_pin)
        self._refresh_star()

    def _refresh_star(self):
        on = settings.is_pinned(self.tool.id)
        self.star.setIcon(icons.icon("star_fill" if on else "star", "#F2A900" if on else theme.C["muted"], size=16))
        self.star.setToolTip("Sık kullanılanlardan çıkar" if on else "Sık kullanılanlara sabitle")
        self.star.setVisible(on or self.underMouse())

    def _toggle_pin(self):
        settings.toggle_pin(self.tool.id)
        self._refresh_star()
        self.pin_changed.emit(self.tool.id)

    def enterEvent(self, e):
        self.star.show()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.star.setVisible(settings.is_pinned(self.tool.id))
        super().leaveEvent(e)

    def contextMenuEvent(self, e):
        menu = QMenu(self)
        menu.addAction("Aç", lambda: self.clicked.emit(self.tool.id))
        menu.addAction("Sık kullanılanlardan çıkar" if settings.is_pinned(self.tool.id)
                       else "Sık kullanılanlara sabitle", self._toggle_pin)
        menu.exec(e.globalPos())

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.tool.id)
        super().mouseReleaseEvent(e)


# ------------------------------------------------------------------ dosya listesi
class FileList(QListWidget):
    changed = Signal()

    def __init__(self, accepts=None, parent=None):
        super().__init__(parent)
        self.accepts = accepts or (lambda p: True)
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setIconSize(QSize(28, 28))
        self.setSpacing(1)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.ElideMiddle)
        self.model().rowsMoved.connect(lambda *a: self.changed.emit())
        self.itemDoubleClicked.connect(lambda it: open_path(it.data(Qt.UserRole)))  # hızlı önizleme
        self.setToolTip("Çift tıklayınca dosya açılır · Sürükleyerek sıralayın · Delete ile listeden çıkarın")
        self._icons = QFileIconProvider()
        self.rejected: list[Path] = []
        self.empty_text = "Dosyaları buraya sürükleyip bırakın\nya da 'Dosya ekle' düğmesine tıklayın"

    def paths(self) -> list[Path]:
        return [Path(self.item(i).data(Qt.UserRole)) for i in range(self.count())]

    def add_paths(self, paths, expand_dirs: bool = True) -> int:
        existing = {str(p).lower() for p in self.paths()}
        added = 0
        self.rejected = []
        todo = []
        for p in paths:
            p = Path(p)
            if p.is_dir() and expand_dirs:
                todo.extend(sorted(x for x in p.rglob("*") if x.is_file()))
            else:
                todo.append(p)
        for p in todo:
            if not p.is_file():
                continue
            if not self.accepts(p):
                self.rejected.append(p)
                continue
            if str(p).lower() in existing:
                continue
            existing.add(str(p).lower())
            try:
                size = human_size(p.stat().st_size)
            except OSError:
                size = "?"
            it = QListWidgetItem(self._icons.icon(QFileInfo(str(p))), f"{p.name}\n{size}  ·  {p.parent}")
            it.setData(Qt.UserRole, str(p))
            it.setToolTip(str(p))
            self.addItem(it)
            added += 1
        if added:
            self.changed.emit()
        return added

    def remove_selected(self):
        for it in self.selectedItems():
            self.takeItem(self.row(it))
        self.changed.emit()

    def clear_all(self):
        self.clear()
        self.changed.emit()

    def move_selected(self, delta: int):
        rows = sorted(self.row(i) for i in self.selectedItems())
        if not rows:
            return
        if delta < 0 and rows[0] == 0 or delta > 0 and rows[-1] == self.count() - 1:
            return
        items = [self.takeItem(r) for r in reversed(rows)][::-1]
        start = rows[0] + delta
        for k, it in enumerate(items):
            self.insertItem(start + k, it)
            it.setSelected(True)
        self.changed.emit()

    # sürükle-bırak: dışarıdan dosya, içeride sıralama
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
            self.add_paths([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
            e.acceptProposedAction()
        else:
            super().dropEvent(e)
            self.changed.emit()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Delete:
            self.remove_selected()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.count() == 0:
            p = QPainter(self.viewport())
            p.setPen(QColor(theme.C["muted"]))
            f = p.font()
            f.setPointSizeF(10.5)
            p.setFont(f)
            r = self.viewport().rect().adjusted(20, 20, -20, -20)
            pen = QPen(QColor(theme.C["border_strong"]), 1.6, Qt.DashLine)
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(pen)
            p.drawRoundedRect(r, 12, 12)
            p.restore()
            lines = self.empty_text.count("\n") + 1
            text_h = p.fontMetrics().lineSpacing() * lines
            block = 44 + 12 + text_h
            top = r.center().y() - block / 2
            p.drawPixmap(QRectF(r.center().x() - 22, top, 44, 44), icons.pixmap("folder_open", theme.C["border_strong"], 44),
                         QRectF(0, 0, 88, 88))
            p.drawText(QRectF(r.left(), top + 56, r.width(), text_h + 4), Qt.AlignHCenter | Qt.AlignTop, self.empty_text)
            p.end()


# ------------------------------------------------------------------ seçenek formu
class ColorButton(QPushButton):
    changed = Signal()

    def __init__(self, color="#000000"):
        super().__init__()
        self.setFixedWidth(120)
        self.set_color(color)
        self.clicked.connect(self._pick)

    def set_color(self, c):
        self._color = QColor(c).name().upper()
        text_col = "#000" if QColor(c).lightness() > 140 else "#FFF"
        self.setText(self._color)
        self.setStyleSheet(f"background:{self._color}; color:{text_col}; border-radius:7px; "
                           f"border:1px solid {theme.C['border_strong']};")

    def color(self):
        return self._color

    def _pick(self):
        c = QColorDialog.getColor(QColor(self._color), self, "Renk seçin")
        if c.isValid():
            self.set_color(c.name())
            self.changed.emit()


class FileField(QWidget):
    changed = Signal()

    def __init__(self, file_filter: str):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Dosya seçilmedi")
        btn = QPushButton("Seç…")
        btn.clicked.connect(lambda: self._pick(file_filter))
        lay.addWidget(self.edit, 1)
        lay.addWidget(btn)
        self.edit.textChanged.connect(self.changed)

    def _pick(self, flt):
        f, _ = QFileDialog.getOpenFileName(self, "Dosya seçin", "", flt or "Tüm dosyalar (*.*)")
        if f:
            self.edit.setText(str(Path(f)))


class RegionField(QWidget):
    changed = Signal()

    def __init__(self, provider):
        super().__init__()
        self.provider = provider
        self.value = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.btn = push("Önizlemede alan seç…", "crop")
        self.btn.clicked.connect(self._pick)
        self.info = QLabel("Seçilmedi")
        self.info.setObjectName("Muted")
        lay.addWidget(self.btn)
        lay.addWidget(self.info, 1)

    def set_value(self, v):
        self.value = tuple(v) if v else None
        self.info.setText("Seçildi: %{:.0f}–%{:.0f} genişlik".format(v[0] * 100, v[2] * 100) if v else "Seçilmedi")

    def _pick(self):
        path = self.provider() if self.provider else None
        if not path:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, "Önce dosya ekleyin", "Önizleme için önce listeye bir dosya ekleyin.")
            return
        img = preview_image(path)
        if img is None:
            return
        dlg = RegionDialog(img, self.value, self)
        if dlg.exec():
            self.set_value(dlg.region())
            self.changed.emit()


class OptionsForm(QWidget):
    changed = Signal()

    def __init__(self, options: list[Option], preview_provider=None, parent=None):
        super().__init__(parent)
        self.options = options
        self.widgets: dict[str, QWidget] = {}
        self.rows: dict[str, QWidget] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        for opt in options:
            row = QWidget()
            rl = QVBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(4)
            w = self._make(opt, preview_provider)
            if opt.kind != "bool":
                rl.addWidget(label(opt.label, "OptLabel", wrap=True))
            rl.addWidget(w)
            if opt.help:
                rl.addWidget(label(opt.help, "Help", wrap=True))
                w.setToolTip(opt.help)
            lay.addWidget(row)
            self.widgets[opt.key] = w
            self.rows[opt.key] = row
        lay.addStretch(1)
        self.set_values({o.key: o.default for o in options})
        self._update_visibility()

    def _make(self, opt: Option, provider) -> QWidget:
        k = opt.kind
        if k == "bool":
            w = QCheckBox(opt.label)
            w.toggled.connect(self._changed)
        elif k == "choice":
            w = QComboBox()
            for val, text in opt.choices:
                w.addItem(text, val)
            w.currentIndexChanged.connect(self._changed)
        elif k == "int":
            w = QSpinBox()
            w.setRange(int(opt.minimum), int(opt.maximum))
            w.setSingleStep(int(opt.step) or 1)
            w.setSuffix(opt.suffix)
            w.valueChanged.connect(self._changed)
        elif k == "float":
            w = QDoubleSpinBox()
            w.setRange(opt.minimum, opt.maximum)
            w.setSingleStep(opt.step)
            w.setDecimals(2 if opt.step < 0.5 else 1)
            w.setSuffix(opt.suffix)
            w.valueChanged.connect(self._changed)
        elif k == "multiline":
            w = QPlainTextEdit()
            w.setPlaceholderText(opt.placeholder)
            w.setFixedHeight(84)
            w.textChanged.connect(self._changed)
        elif k == "color":
            w = ColorButton(opt.default or "#000000")
            w.changed.connect(self._changed)
        elif k == "file":
            w = FileField(opt.file_filter)
            w.changed.connect(self._changed)
        elif k == "region":
            w = RegionField(provider)
            w.changed.connect(self._changed)
        else:  # text, password, pages
            w = QLineEdit()
            w.setPlaceholderText(opt.placeholder)
            if k == "password":
                w.setEchoMode(QLineEdit.Password)
            w.setClearButtonEnabled(k != "password")
            w.textChanged.connect(self._changed)
        return w

    def _changed(self, *a):
        self._update_visibility()
        self.changed.emit()

    def _update_visibility(self):
        vals = self.values()
        for opt in self.options:
            self.rows[opt.key].setVisible(opt.visible(vals))

    def values(self) -> dict:
        out = {}
        for opt in self.options:
            w = self.widgets[opt.key]
            k = opt.kind
            if k == "bool":
                out[opt.key] = w.isChecked()
            elif k == "choice":
                out[opt.key] = w.currentData()
            elif k in ("int", "float"):
                out[opt.key] = w.value()
            elif k == "multiline":
                out[opt.key] = w.toPlainText()
            elif k == "color":
                out[opt.key] = w.color()
            elif k == "file":
                out[opt.key] = w.edit.text().strip()
            elif k == "region":
                out[opt.key] = w.value
            else:
                out[opt.key] = w.text()
        return out

    def set_values(self, values: dict):
        for opt in self.options:
            if opt.key not in values:
                continue
            v = values[opt.key]
            w = self.widgets[opt.key]
            w.blockSignals(True)
            try:
                k = opt.kind
                if k == "bool":
                    w.setChecked(bool(v))
                elif k == "choice":
                    idx = w.findData(v)
                    if idx < 0 and isinstance(v, (int, float)):
                        idx = next((i for i in range(w.count()) if w.itemData(i) == v), -1)
                    if idx >= 0:
                        w.setCurrentIndex(idx)
                elif k == "int":
                    w.setValue(int(v or 0))
                elif k == "float":
                    w.setValue(float(v or 0))
                elif k == "multiline":
                    w.setPlainText(v or "")
                elif k == "color":
                    w.set_color(v or "#000000")
                elif k == "file":
                    w.edit.setText(v or "")
                elif k == "region":
                    w.set_value(v)
                else:
                    w.setText("" if v is None else str(v))
            finally:
                w.blockSignals(False)
        self._update_visibility()


# ------------------------------------------------------------------ alan seçme penceresi
class RegionCanvas(QWidget):
    def __init__(self, img: QImage, region=None):
        super().__init__()
        self.img = img
        self.sel: QRectF | None = QRectF(QPointF(region[0], region[1]), QPointF(region[2], region[3])) if region else None
        self._drag_start = None
        self._move_origin = None
        self.setMinimumSize(420, 420)
        self.setCursor(Qt.CrossCursor)

    def _target(self) -> QRectF:
        w, h = self.width() - 20, self.height() - 20
        s = min(w / self.img.width(), h / self.img.height())
        tw, th = self.img.width() * s, self.img.height() * s
        return QRectF((self.width() - tw) / 2, (self.height() - th) / 2, tw, th)

    def _norm(self, pos) -> QPointF:
        t = self._target()
        return QPointF(min(1, max(0, (pos.x() - t.x()) / t.width())), min(1, max(0, (pos.y() - t.y()) / t.height())))

    def mousePressEvent(self, e):
        p = self._norm(e.position())
        if self.sel and self.sel.contains(p):
            self._move_origin = (p, QRectF(self.sel))
        else:
            self._drag_start = p
            self.sel = QRectF(p, p)
        self.update()

    def mouseMoveEvent(self, e):
        p = self._norm(e.position())
        if self._drag_start is not None:
            self.sel = QRectF(self._drag_start, p).normalized()
        elif self._move_origin:
            start, r = self._move_origin
            d = p - start
            nr = r.translated(d)
            nr.moveLeft(min(max(0, nr.left()), 1 - nr.width()))
            nr.moveTop(min(max(0, nr.top()), 1 - nr.height()))
            self.sel = nr
        self.update()

    def mouseReleaseEvent(self, e):
        self._drag_start = None
        self._move_origin = None

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        t = self._target()
        p.drawImage(t, self.img)
        if self.sel and self.sel.width() > 0.002:
            r = QRectF(t.x() + self.sel.x() * t.width(), t.y() + self.sel.y() * t.height(),
                       self.sel.width() * t.width(), self.sel.height() * t.height())
            shade = QColor(0, 0, 0, 110)
            p.fillRect(QRectF(t.left(), t.top(), t.width(), r.top() - t.top()), shade)
            p.fillRect(QRectF(t.left(), r.bottom(), t.width(), t.bottom() - r.bottom()), shade)
            p.fillRect(QRectF(t.left(), r.top(), r.left() - t.left(), r.height()), shade)
            p.fillRect(QRectF(r.right(), r.top(), t.right() - r.right(), r.height()), shade)
            p.setPen(QPen(QColor(theme.C["accent"]), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)
        p.end()


class RegionDialog(QDialog):
    def __init__(self, img: QImage, region=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Alan seçin")
        self.resize(760, 820)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Fareyle sürükleyerek kalacak alanı seçin. Seçimi içinden tutup taşıyabilirsiniz. "
                            "Aynı oran tüm sayfalara/dosyalara uygulanır.", "Muted", wrap=True))
        self.canvas = RegionCanvas(img, region)
        lay.addWidget(self.canvas, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Tamam")
        bb.button(QDialogButtonBox.Cancel).setText("Vazgeç")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def region(self):
        s = self.canvas.sel
        if not s or s.width() < 0.01 or s.height() < 0.01:
            return None
        return (round(s.left(), 4), round(s.top(), 4), round(s.right(), 4), round(s.bottom(), 4))


def spacer_h():
    w = QWidget()
    w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    return w


def image_exts_filter() -> str:
    return "Resimler (" + " ".join("*" + e for e in IMAGE_EXTS) + ")"
