"""İmza oluşturma penceresi: çiz, yaz, resimden al; kayıtlı imzalar."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QListView, QMessageBox, QPushButton, QRadioButton,
                               QTabWidget, QVBoxLayout, QWidget)

from ..paths import signatures_dir
from ..utils import load_image
from .widgets import label

HAND_FONTS = ["Segoe Script", "Segoe Print", "Ink Free", "Lucida Handwriting", "Brush Script MT", "Freestyle Script",
              "Kristen ITC", "Mistral", "Gabriola"]
INK = {"Siyah": "#111111", "Lacivert": "#1A3A8F", "Mavi": "#1565C0"}


def crop_transparent(img: QImage, margin: int = 8) -> QImage:
    w, h = img.width(), img.height()
    x0, y0, x1, y1 = w, h, -1, -1
    ptr = img.constBits()
    data = bytes(ptr)
    bpl = img.bytesPerLine()
    for y in range(0, h, 2):
        row = data[y * bpl:(y + 1) * bpl]
        for x in range(3, w * 4, 8):
            if row[x]:
                px = x // 4
                x0, x1 = min(x0, px), max(x1, px)
                y0, y1 = min(y0, y), max(y1, y)
    if x1 < 0:
        return img
    r = QRect(max(0, x0 - margin), max(0, y0 - margin), min(w, x1 + margin) - max(0, x0 - margin),
              min(h, y1 + margin) - max(0, y0 - margin))
    return img.copy(r)


class DrawPad(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(520, 200)
        self.paths: list[QPainterPath] = []
        self.color = QColor(INK["Siyah"])
        self.width_px = 3.2
        self.setCursor(Qt.CrossCursor)

    def mousePressEvent(self, e):
        p = QPainterPath(e.position())
        self.paths.append(p)
        self.update()

    def mouseMoveEvent(self, e):
        if self.paths and e.buttons() & Qt.LeftButton:
            self.paths[-1].lineTo(e.position())
            self.update()

    def clear(self):
        self.paths.clear()
        self.update()

    def _draw(self, p: QPainter, scale: float = 1.0):
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(self.color, self.width_px * scale, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.scale(scale, scale)
        for path in self.paths:
            if path.elementCount() == 1:
                pt = path.currentPosition()
                p.drawPoint(pt)
            p.drawPath(path)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#FFFFFF"))
        p.setPen(QPen(QColor("#C8CDD6"), 1, Qt.DashLine))
        y = self.height() * 0.72
        p.drawLine(QPointF(30, y), QPointF(self.width() - 30, y))
        if not self.paths:
            p.setPen(QColor("#9AA1B2"))
            p.drawText(self.rect(), Qt.AlignCenter, "İmzanızı fareyle (ya da dokunmatik kalemle) buraya çizin")
        self._draw(p)
        p.end()

    def image(self) -> QImage | None:
        if not self.paths:
            return None
        img = QImage(self.width() * 3, self.height() * 3, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        self._draw(p, 3)
        p.end()
        return crop_transparent(img)


def text_signature(text: str, family: str, color: str) -> QImage:
    f = QFont(family)
    f.setPixelSize(140)
    fm = QFontMetricsF(f)
    w = int(fm.horizontalAdvance(text) + 120)
    h = int(fm.height() + 80)
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    p.setFont(f)
    p.setPen(QColor(color))
    p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, text)
    p.end()
    return crop_transparent(img)


class SignatureDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("İmza")
        self.resize(640, 470)
        self.result_path: Path | None = None
        self.image_path: Path | None = None
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)

        # Kayıtlı
        saved = QWidget()
        sl = QVBoxLayout(saved)
        self.saved_list = QListWidget()
        self.saved_list.setViewMode(QListView.IconMode)
        self.saved_list.setIconSize(QSize(200, 80))
        self.saved_list.setGridSize(QSize(220, 110))
        self.saved_list.setResizeMode(QListView.Adjust)
        self.saved_list.itemDoubleClicked.connect(lambda *_: self._ok())
        sl.addWidget(self.saved_list, 1)
        delb = QPushButton("Seçili imzayı sil")
        delb.clicked.connect(self._delete_saved)
        sl.addWidget(delb, 0, Qt.AlignLeft)
        self._load_saved()

        # Çiz
        draw = QWidget()
        dl = QVBoxLayout(draw)
        self.pad = DrawPad()
        dl.addWidget(self.pad, 1)
        row = QHBoxLayout()
        self.ink_group = QButtonGroup(self)
        for i, (name, col) in enumerate(INK.items()):
            rb = QRadioButton(name)
            rb.setChecked(i == 0)
            rb.toggled.connect(lambda on, c=col: on and self._set_ink(c))
            self.ink_group.addButton(rb)
            row.addWidget(rb)
        row.addStretch(1)
        clr = QPushButton("Temizle")
        clr.clicked.connect(self.pad.clear)
        row.addWidget(clr)
        dl.addLayout(row)

        # Yaz
        typed = QWidget()
        tl = QVBoxLayout(typed)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Adınızı ve soyadınızı yazın")
        self.name_edit.textChanged.connect(self._refresh_fonts)
        tl.addWidget(self.name_edit)
        self.font_list = QListWidget()
        self.font_list.setIconSize(QSize(420, 70))
        tl.addWidget(self.font_list, 1)
        families = set(QFontDatabase.families())
        self.fonts = [f for f in HAND_FONTS if f in families] or ["Segoe UI"]

        # Resim
        imgw = QWidget()
        il = QVBoxLayout(imgw)
        pick = QPushButton("İmza resmi seç… (taranmış ya da fotoğrafı çekilmiş imza)")
        pick.clicked.connect(self._pick_image)
        il.addWidget(pick)
        self.remove_bg = QCheckBox("Beyaz arka planı şeffaf yap")
        self.remove_bg.setChecked(True)
        self.remove_bg.toggled.connect(self._refresh_image)
        il.addWidget(self.remove_bg)
        self.img_preview = QLabel()
        self.img_preview.setAlignment(Qt.AlignCenter)
        self.img_preview.setMinimumHeight(180)
        self.img_preview.setStyleSheet("background: #FFFFFF; border: 1px dashed #C8CDD6; border-radius: 8px;")
        il.addWidget(self.img_preview, 1)
        self._img_result: QImage | None = None

        self.tabs.addTab(draw, "Çiz")
        self.tabs.addTab(typed, "Yaz")
        self.tabs.addTab(imgw, "Resimden")
        self.tabs.addTab(saved, f"Kayıtlı ({self.saved_list.count()})")
        if self.saved_list.count():
            self.tabs.setCurrentWidget(saved)
            self.saved_list.setCurrentRow(0)

        self.keep = QCheckBox("Bu imzayı sonraki kullanımlar için kaydet")
        self.keep.setChecked(True)
        lay.addWidget(self.keep)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("İmzayı kullan")
        bb.button(QDialogButtonBox.Cancel).setText("Vazgeç")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _set_ink(self, c):
        self.pad.color = QColor(c)
        self.pad.update()

    def _load_saved(self):
        self.saved_list.clear()
        for p in sorted(signatures_dir().glob("*.png"), key=lambda x: x.stat().st_mtime, reverse=True):
            it = QListWidgetItem(QIcon(str(p)), "")
            it.setData(Qt.UserRole, str(p))
            self.saved_list.addItem(it)

    def _delete_saved(self):
        it = self.saved_list.currentItem()
        if it and QMessageBox.question(self, "Sil", "Seçili imza silinsin mi?") == QMessageBox.Yes:
            Path(it.data(Qt.UserRole)).unlink(missing_ok=True)
            self._load_saved()

    def _refresh_fonts(self):
        self.font_list.clear()
        text = self.name_edit.text().strip()
        if not text:
            return
        for fam in self.fonts:
            img = text_signature(text, fam, "#111111")
            pm = QPixmap.fromImage(img).scaled(420, 70, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            it = QListWidgetItem(QIcon(pm), "")
            it.setData(Qt.UserRole, fam)
            it.setSizeHint(QSize(440, 80))
            self.font_list.addItem(it)
        self.font_list.setCurrentRow(0)

    def _pick_image(self):
        f, _ = QFileDialog.getOpenFileName(self, "İmza resmi", "", "Resimler (*.png *.jpg *.jpeg *.bmp *.webp *.heic)")
        if f:
            self.image_path = Path(f)
            self._refresh_image()

    def _refresh_image(self):
        if not self.image_path:
            return
        img = load_image(self.image_path).convert("RGBA")
        if max(img.size) > 1600:
            img.thumbnail((1600, 1600))
        if self.remove_bg.isChecked():
            gray = img.convert("L")
            alpha = gray.point(lambda v: 0 if v > 225 else 255 if v < 165 else int((225 - v) * 255 / 60))
            img.putalpha(alpha)
            bb = alpha.getbbox()
            if bb:
                img = img.crop((max(0, bb[0] - 6), max(0, bb[1] - 6), bb[2] + 6, bb[3] + 6))
        data = img.tobytes("raw", "RGBA")
        self._img_result = QImage(data, img.width, img.height, img.width * 4, QImage.Format_RGBA8888).copy()
        self.img_preview.setPixmap(QPixmap.fromImage(self._img_result).scaled(
            560, 200, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _ok(self):
        tab = self.tabs.currentIndex()
        img = None
        if tab == 3:
            it = self.saved_list.currentItem()
            if not it:
                QMessageBox.information(self, "İmza seçin", "Kayıtlı bir imza seçin.")
                return
            self.result_path = Path(it.data(Qt.UserRole))
            self.accept()
            return
        if tab == 0:
            img = self.pad.image()
        elif tab == 1:
            it = self.font_list.currentItem()
            if it and self.name_edit.text().strip():
                img = text_signature(self.name_edit.text().strip(), it.data(Qt.UserRole), "#111111")
        else:
            img = self._img_result
        if img is None or img.isNull():
            QMessageBox.information(self, "İmza yok", "Önce imzanızı oluşturun.")
            return
        folder = signatures_dir() if self.keep.isChecked() else signatures_dir() / "gecici"
        folder.mkdir(exist_ok=True)
        path = folder / f"imza_{int(time.time() * 1000)}.png"
        img.save(str(path), "PNG")
        self.result_path = path
        self.accept()
