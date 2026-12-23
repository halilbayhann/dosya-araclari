"""59: Tarayıcıdan PDF'e — tarayıcıdan (WIA) ya da dosyadan sayfa toplar, sıralar, tek PDF olarak kaydeder."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QRect, QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
                               QLabel, QListView, QListWidget, QListWidgetItem, QMessageBox, QScrollArea, QSplitter,
                               QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from .. import scanner
from ..core import unique_path
from ..settings import settings
from ..utils import IMAGE_EXTS
from . import icons, theme
from .widgets import image_exts_filter, label, open_path, push, reveal, tool_button, toolbar_sep

ID = Qt.UserRole
THUMB = 190
CELL = QSize(THUMB + 26, THUMB + 46)


def to_pixmap(img) -> QPixmap:
    img = img.convert("RGB")
    q = QImage(img.tobytes(), img.width, img.height, img.width * 3, QImage.Format_RGB888)
    return QPixmap.fromImage(q.copy())


class Worker(QThread):
    """Tarama ve dosyadan sayfa ekleme arka planda yürür; her sayfa hazır oldukça bildirilir."""
    page = Signal(object)
    failed = Signal(str)
    finished_ok = Signal(int)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn
        self.stop = False

    def run(self):
        try:
            n = self.fn(self.page.emit, lambda: self.stop)
            self.finished_ok.emit(int(n or 0))
        except scanner.ScanError as e:
            self.failed.emit(str(e))
        except Exception as e:  # sürücü hataları çok çeşitlidir; program kapanmasın
            self.failed.emit(scanner.describe(e))


class ListWorker(QThread):
    found = Signal(list)
    failed = Signal(str)

    def run(self):
        try:
            self.found.emit(scanner.list_scanners())
        except scanner.ScanError as e:
            self.failed.emit(str(e))
        except Exception as e:
            self.failed.emit(scanner.describe(e))


class ThumbDelegate(QStyledItemDelegate):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner

    def sizeHint(self, option, index):
        return CELL

    def paint(self, p: QPainter, option, index):
        c = theme.C
        r = option.rect.adjusted(5, 5, -5, -5)
        selected = bool(option.state & QStyle.State_Selected)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if selected:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(c["selected"]))
            p.drawRoundedRect(r, 8, 8)
        pm = self.owner.thumbs.get(index.data(ID))
        area = QRect(r.left() + 8, r.top() + 8, r.width() - 16, r.height() - 38)
        if pm is not None:
            k = min(area.width() / pm.width(), area.height() / pm.height(), 1.0)
            w, h = round(pm.width() * k), round(pm.height() * k)
            box = QRect(area.center().x() - w // 2, area.center().y() - h // 2, w, h)
            p.drawPixmap(box, pm)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(c["accent"] if selected else c["border"]), 2 if selected else 1))
            p.drawRect(box)
        p.setPen(QColor(c["accent"] if selected else c["muted"]))
        f = p.font()
        f.setBold(selected)
        p.setFont(f)
        p.drawText(QRect(r.left(), r.bottom() - 26, r.width(), 22), Qt.AlignCenter, str(index.row() + 1))
        p.restore()


class PageList(QListWidget):
    """Sayfa küçük resimleri; boşken ne yapılacağını yazar."""

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.count():
            return
        p = QPainter(self.viewport())
        r = self.viewport().rect()
        pm = icons.pixmap("scanner", theme.C["border"], 56)
        w = round(pm.width() / pm.devicePixelRatio())
        p.drawPixmap(r.center().x() - w // 2, r.center().y() - 70, pm)
        p.setPen(QColor(theme.C["muted"]))
        p.drawText(QRect(r.left() + 30, r.center().y(), r.width() - 60, 60), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                   "Taranan sayfalar burada sıralanır.\nResim ya da PDF dosyalarını buraya sürükleyerek de ekleyebilirsiniz.")
        p.end()


class ScanPage(QWidget):
    back = Signal()
    open_tool = Signal(str, list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.setAcceptDrops(True)
        self.page_title = "Tarayıcıdan PDF'e"
        self.pages: dict[int, scanner.Page] = {}
        self.thumbs: dict[int, QPixmap] = {}
        self._next = 1
        self.worker: Worker | None = None
        self._lister: ListWorker | None = None
        self.dirty = False
        self.saved: Path | None = None
        self._added = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 16, 24, 14)
        root.setSpacing(10)
        back = push("Tüm araçlar", "back", "accent")
        back.setObjectName("Link")
        back.clicked.connect(self.back)
        root.addWidget(back, 0, Qt.AlignLeft)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(label(self.page_title, "H1"), 1)
        self.file_btn = push("Dosyadan sayfa ekle", "file_plus", tip="Resim ya da PDF dosyalarını sayfa olarak ekler")
        self.file_btn.clicked.connect(self.add_files)
        head.addWidget(self.file_btn)
        self.save_btn = push("PDF olarak kaydet", "save", primary=True, tip="Bütün sayfaları tek PDF yapar (Ctrl+S)")
        self.save_btn.clicked.connect(self.save)
        head.addWidget(self.save_btn)
        root.addLayout(head)
        root.addWidget(label("Belgeyi tarayıcıya koyup “Tara”ya basın; her tarama sıraya bir sayfa ekler. Sayfaları "
                             "sürükleyerek sıralayabilir, döndürebilir, sonra tek PDF olarak kaydedebilirsiniz.",
                             "Muted", wrap=True))

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(self._build_settings())
        split.addWidget(self._build_pages())
        split.setSizes([360, 760])
        root.addWidget(split, 1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.state_icon = QLabel()
        self.state_icon.setFixedSize(20, 20)
        foot.addWidget(self.state_icon)
        self.status = label("", "Strong", wrap=True)
        foot.addWidget(self.status, 1)
        self.open_btn = push("Aç", "open_ext")
        self.open_btn.clicked.connect(lambda: self.saved and open_path(self.saved))
        self.show_btn = push("Klasörde göster", "folder_open")
        self.show_btn.clicked.connect(lambda: self.saved and reveal(self.saved))
        self.ocr_btn = push("Aranabilir yap (OCR)", "ocr", tip="Kaydedilen PDF'i yazısı aranabilir, kopyalanabilir "
                                                                "hâle getirmek için OCR aracını açar")
        self.ocr_btn.clicked.connect(self._to_ocr)
        for b in (self.open_btn, self.show_btn, self.ocr_btn):
            foot.addWidget(b)
        root.addLayout(foot)

        for seq, fn in ((QKeySequence.Save, self.save), (QKeySequence(Qt.Key_Delete), self.delete_selected),
                        (QKeySequence(Qt.CTRL | Qt.Key_R), lambda: self.rotate(90)),
                        (QKeySequence(Qt.CTRL | Qt.SHIFT | Qt.Key_R), lambda: self.rotate(-90)),
                        (QKeySequence(Qt.ALT | Qt.Key_Left), lambda: self.move(-1)),
                        (QKeySequence(Qt.ALT | Qt.Key_Right), lambda: self.move(1))):
            sc = QShortcut(seq, self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)
        self._restore()
        self._state("info", "muted", "Henüz sayfa yok.")
        self._enable()
        self.refresh_devices()

    # ---------------------------------------------------------------- arayüz
    def _build_settings(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("Panel")
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        v = QVBoxLayout(inner)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(8)

        v.addWidget(label("Tarayıcı", "H2"))
        row = QHBoxLayout()
        row.setSpacing(4)
        self.device = QComboBox()
        self.device.setMinimumContentsLength(14)
        self.device.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        row.addWidget(self.device, 1)
        self.refresh_btn = tool_button("refresh", "Tarayıcı listesini yenile")
        self.refresh_btn.clicked.connect(self.refresh_devices)
        row.addWidget(self.refresh_btn)
        v.addLayout(row)
        self.device_note = label("", "Banner", wrap=True)
        self.device_note.hide()
        v.addWidget(self.device_note)

        form = QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.source = QComboBox()
        for key, shown in scanner.SOURCES:
            self.source.addItem(shown, key)
        self.mode = QComboBox()
        for key, shown in scanner.MODES:
            self.mode.addItem(shown, key)
        self.dpi = QComboBox()
        notes = {150: "150 — hızlı, küçük dosya", 200: "200 — günlük belgeler", 300: "300 — net, OCR için uygun",
                 600: "600 — çok ayrıntılı, büyük dosya"}
        for d in scanner.DPIS:
            self.dpi.addItem(notes[d], d)
        form.addRow("Kaynak", self.source)
        form.addRow("Renk", self.mode)
        form.addRow("Çözünürlük", self.dpi)
        v.addLayout(form)
        self.scan_btn = push("Tara", "scanner", primary=True, tip="Seçili ayarlarla tarar ve sayfayı sıraya ekler")
        self.scan_btn.clicked.connect(self.start_scan)
        v.addWidget(self.scan_btn)
        self.dialog_btn = push("Tarayıcının kendi penceresiyle tara…", "settings",
                               tip="Windows'un tarama penceresini açar; alan seçme gibi ayrıntılı ayarlar oradan yapılır")
        self.dialog_btn.clicked.connect(self.scan_dialog)
        v.addWidget(self.dialog_btn)
        self.cancel_btn = push("Durdur", "stop")
        self.cancel_btn.clicked.connect(self.cancel)
        self.cancel_btn.hide()
        v.addWidget(self.cancel_btn)

        v.addSpacing(6)
        v.addWidget(label("PDF ayarları", "H2"))
        f2 = QFormLayout()
        f2.setHorizontalSpacing(10)
        f2.setVerticalSpacing(8)
        self.paper = QComboBox()
        self.paper.addItem("Tarandığı boyutta", "original")
        self.paper.addItem("A4'e sığdır", "a4")
        self.quality = QComboBox()
        self.quality.addItem("Yüksek (tarandığı gibi)", "high")
        self.quality.addItem("Dengeli (e-postaya uygun)", "balanced")
        self.quality.addItem("Küçük dosya", "small")
        f2.addRow("Kâğıt", self.paper)
        f2.addRow("Kalite", self.quality)
        v.addLayout(f2)
        v.addWidget(label("Tarayıcınız yoksa ya da telefonla çektiyseniz “Dosyadan sayfa ekle” ile resimleri ekleyip "
                          "aynı şekilde PDF yapabilirsiniz.", "Help", wrap=True))
        v.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        return panel

    def _build_pages(self) -> QWidget:
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(8)
        bar = QFrame()
        bar.setObjectName("ToolBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(8, 6, 8, 6)
        bl.setSpacing(2)
        self.page_buttons = []

        def tb(icon_name, tip, fn, text=""):
            b = tool_button(icon_name, tip, text=text)
            b.clicked.connect(fn)
            bl.addWidget(b)
            self.page_buttons.append(b)
            return b

        tb("back", "Seçili sayfayı bir öne al (Alt+←)", lambda: self.move(-1))
        tb("forward", "Seçili sayfayı bir sonraya al (Alt+→)", lambda: self.move(1))
        bl.addWidget(toolbar_sep())
        tb("rotate_left", "Sola döndür (Ctrl+Shift+R)", lambda: self.rotate(-90))
        tb("rotate", "Sağa döndür (Ctrl+R)", lambda: self.rotate(90))
        tb("eye", "Seçili sayfayı büyük göster", self.preview_page)
        bl.addWidget(toolbar_sep())
        tb("trash", "Seçili sayfaları sil (Delete)", self.delete_selected)
        tb("broom", "Bütün sayfaları sil", self.clear_all, "Tümünü sil")
        bl.addStretch(1)
        self.count_lbl = label("", "ToolBarLabel")
        bl.addWidget(self.count_lbl)
        rv.addWidget(bar)

        self.list = PageList()
        self.list.setObjectName("Thumbs")
        self.list.setViewMode(QListView.ListMode)
        self.list.setFlow(QListView.LeftToRight)
        self.list.setWrapping(True)
        self.list.setResizeMode(QListView.Adjust)
        self.list.setUniformItemSizes(True)
        self.list.setSpacing(2)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setDefaultDropAction(Qt.MoveAction)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setItemDelegate(ThumbDelegate(self))
        self.list.itemSelectionChanged.connect(self._enable)
        self.list.itemDoubleClicked.connect(lambda _it: self.preview_page())
        self.list.model().rowsMoved.connect(self._reordered)
        rv.addWidget(self.list, 1)
        return right

    def refresh_icons(self):
        self.list.viewport().update()
        self._enable()

    def _state(self, icon_name: str, role: str, text: str):
        col = {"ok": theme.C["ok"], "err": theme.C["err"], "muted": theme.C["muted"]}.get(role, theme.C["text"])
        self.state_icon.setPixmap(icons.pixmap(icon_name, col, 20))
        self.status.setText(text)

    def _enable(self):
        busy = self.worker is not None
        n = self.list.count()
        sel = len(self.list.selectedItems())
        has_dev = self.device.count() > 0 and self.device.currentData() is not None
        self.scan_btn.setEnabled(has_dev and not busy)
        self.dialog_btn.setEnabled(has_dev and not busy)
        self.file_btn.setEnabled(not busy)
        self.refresh_btn.setEnabled(not busy and self._lister is None)
        self.save_btn.setEnabled(n > 0 and not busy)
        for b in self.page_buttons[:6]:
            b.setEnabled(sel > 0 and not busy)
        self.page_buttons[4].setEnabled(sel == 1)
        self.page_buttons[6].setEnabled(n > 0 and not busy)
        self.cancel_btn.setVisible(busy)
        for b in (self.open_btn, self.show_btn, self.ocr_btn):
            b.setVisible(self.saved is not None)
        self.count_lbl.setText(f"{n} sayfa" if n else "")

    # ---------------------------------------------------------------- ayarlar
    def _restore(self):
        saved = settings.get("scan") or {}
        for combo, key in ((self.source, "source"), (self.mode, "mode"), (self.dpi, "dpi"), (self.paper, "paper"),
                           (self.quality, "quality")):
            i = combo.findData(saved.get(key))
            combo.setCurrentIndex(i if i >= 0 else {"dpi": 1}.get(key, 0))

    def _remember(self):
        settings.set("scan", {"source": self.source.currentData(), "mode": self.mode.currentData(),
                              "dpi": self.dpi.currentData(), "paper": self.paper.currentData(),
                              "quality": self.quality.currentData(), "device": self.device.currentData()})

    # ---------------------------------------------------------------- tarayıcılar
    def refresh_devices(self):
        if self._lister is not None:
            return
        self.device.clear()
        self.device.addItem("Tarayıcılar aranıyor…", None)
        self.device_note.hide()
        self._lister = ListWorker(self)
        self._lister.found.connect(self._devices_found)
        self._lister.failed.connect(self._devices_failed)
        self._lister.finished.connect(self._lister_done)
        self._lister.start()
        self._enable()

    def _lister_done(self):
        self._lister = None
        self._enable()

    def _devices_found(self, devices: list):
        self.device.clear()
        if not devices:
            self.device.addItem("Tarayıcı yok", None)
            self.device_note.setText("Bağlı tarayıcı bulunamadı. Tarayıcıyı açıp kablosunu takın, sürücüsünün kurulu "
                                     "olduğundan emin olun, sonra yenile düğmesine basın. Tarayıcı olmadan da "
                                     "“Dosyadan sayfa ekle” ile resimlerden PDF yapabilirsiniz.")
            self.device_note.show()
        else:
            for dev_id, name in devices:
                self.device.addItem(name, dev_id)
            last = (settings.get("scan") or {}).get("device")
            i = self.device.findData(last)
            self.device.setCurrentIndex(max(i, 0))
            self.device_note.hide()
        self._enable()

    def _devices_failed(self, message: str):
        self.device.clear()
        self.device.addItem("Tarayıcı yok", None)
        self.device_note.setText(message)
        self.device_note.show()
        self._enable()

    # ---------------------------------------------------------------- sayfa ekleme
    def add_page(self, page: scanner.Page, select: bool = True):
        pid = self._next
        self._next += 1
        self.pages[pid] = page
        self.thumbs[pid] = to_pixmap(page.thumb(THUMB * 2))
        it = QListWidgetItem()
        it.setData(ID, pid)
        it.setSizeHint(CELL)
        it.setToolTip(self._tip(page))
        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled)
        self.list.addItem(it)
        if select:
            self.list.clearSelection()
            it.setSelected(True)
            self.list.setCurrentItem(it)
            self.list.scrollToItem(it)
        self._added += 1
        self._changed()

    @staticmethod
    def _tip(page: scanner.Page) -> str:
        w, h = page.size_mm()
        return f"{w} × {h} mm · {page.dpi} dpi"

    def _changed(self):
        self.dirty = self.list.count() > 0
        self.saved = None
        self._enable()

    def _reordered(self, *_):
        self.list.viewport().update()
        self._changed()

    def ordered(self) -> list[scanner.Page]:
        return [self.pages[self.list.item(i).data(ID)] for i in range(self.list.count())]

    def _run(self, fn, busy_text: str, done):
        if self.worker is not None:
            return
        self._added = 0
        self.worker = Worker(fn, self)
        self.worker.page.connect(self.add_page)
        self.worker.finished_ok.connect(done)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._worker_done)
        self._state("clock", "muted", busy_text)
        self._enable()
        self.worker.start()

    def _worker_done(self):
        self.worker = None
        self._enable()

    def _failed(self, message: str):
        extra = f" ({self._added} sayfa eklendi.)" if self._added else ""
        self._state("warning", "err", message + extra)

    def start_scan(self):
        dev = self.device.currentData()
        if not dev or self.worker is not None:
            return
        self._remember()
        src, mode, dpi = self.source.currentData(), self.mode.currentData(), int(self.dpi.currentData())
        self._run(lambda on_page, cancelled: scanner.scan(dev, src, mode, dpi, on_page, cancelled),
                  "Taranıyor… Tarayıcı çalışırken bekleyin.", self._scan_done)

    def _scan_done(self, n: int):
        if n:
            self._state("check", "ok", f"{n} sayfa tarandı. Sıradaki belgeyi koyup yeniden “Tara”ya basabilir ya da "
                                       f"“PDF olarak kaydet” diyebilirsiniz.")
        else:
            self._state("info", "muted", "Tarama durduruldu; sayfa eklenmedi.")

    def scan_dialog(self):
        if self.worker is not None:
            return
        try:
            page = scanner.scan_with_dialog()
        except scanner.ScanError as e:
            self._state("warning", "err", str(e))
            return
        if page is None:
            self._state("info", "muted", "Tarama iptal edildi.")
            return
        self.add_page(page)
        self._state("check", "ok", "1 sayfa tarandı.")

    def cancel(self):
        if self.worker is not None:
            self.worker.stop = True
            self._state("clock", "muted", "Durduruluyor… Süren sayfa bitince duracak.")

    def add_files(self):
        flt = f"Resim ve PDF (*.pdf {image_exts_filter()});;Tüm dosyalar (*.*)"
        files, _ = QFileDialog.getOpenFileNames(self, "Sayfa olarak eklenecek dosyaları seçin", "", flt)
        if files:
            self.load_files(files)

    def load_files(self, paths):
        files = [Path(p) for p in paths]
        files = [f for f in files if f.is_file() and (f.suffix.lower() == ".pdf" or f.suffix.lower() in IMAGE_EXTS)]
        if not files:
            if paths:
                self._state("warning", "err", "Eklenen dosyalar resim ya da PDF değil.")
            return
        skipped = []

        def work(on_page, cancelled):
            n = 0
            for f in files:
                if cancelled():
                    break
                try:
                    for pg in scanner.load_file_pages(f):
                        on_page(pg)
                        n += 1
                except Exception:
                    skipped.append(f.name)
            return n

        def done(n):
            if skipped:
                self._state("warning", "err", f"{n} sayfa eklendi; açılamayan dosya: {', '.join(skipped[:4])}"
                                              + (" …" if len(skipped) > 4 else ""))
            else:
                self._state("check", "ok", f"{n} sayfa eklendi.")

        self._run(work, "Dosyalar ekleniyor…", done)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.load_files([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    # ---------------------------------------------------------------- sayfa işlemleri
    def _rows(self) -> list[int]:
        return sorted(self.list.row(it) for it in self.list.selectedItems())

    def move(self, d: int):
        rows = self._rows()
        if not rows or self.worker is not None:
            return
        n = self.list.count()
        if (d < 0 and rows[0] == 0) or (d > 0 and rows[-1] == n - 1):
            return
        for r in (rows if d < 0 else reversed(rows)):
            self.list.insertItem(r + d, self.list.takeItem(r))
        self.list.clearSelection()
        self.list.setCurrentRow(rows[0] + d, QItemSelectionModel.NoUpdate)
        for r in rows:
            self.list.item(r + d).setSelected(True)
        self.list.viewport().update()
        self._changed()

    def rotate(self, deg: int):
        items = self.list.selectedItems()
        if not items or self.worker is not None:
            return
        for it in items:
            pid = it.data(ID)
            page = self.pages[pid]
            page.rotation = (page.rotation + deg) % 360
            self.thumbs[pid] = to_pixmap(page.thumb(THUMB * 2))
            it.setToolTip(self._tip(page))
        self.list.viewport().update()
        self._changed()

    def delete_selected(self):
        rows = self._rows()
        if not rows or self.worker is not None:
            return
        for r in reversed(rows):
            pid = self.list.takeItem(r).data(ID)
            self.pages.pop(pid, None)
            self.thumbs.pop(pid, None)
        if self.list.count():
            self.list.setCurrentRow(min(rows[0], self.list.count() - 1))
        self._changed()
        self._state("info", "muted", f"{len(rows)} sayfa silindi." if self.list.count() else "Henüz sayfa yok.")

    def clear_all(self):
        n = self.list.count()
        if not n or self.worker is not None:
            return
        if self.dirty and n > 1 and QMessageBox.question(
                self, "Tümünü sil", f"{n} sayfanın tümü silinsin mi?") != QMessageBox.Yes:
            return
        self.list.clear()
        self.pages.clear()
        self.thumbs.clear()
        self._changed()
        self._state("info", "muted", "Henüz sayfa yok.")

    def _preview_dialog(self, page: scanner.Page, number: int) -> QDialog:
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Sayfa {number} — {self._tip(page)}")
        dlg.resize(760, 900)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(10, 10, 10, 10)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setAlignment(Qt.AlignCenter)
        pic = QLabel()
        pic.setAlignment(Qt.AlignCenter)
        pic.setPixmap(to_pixmap(page.thumb(1400)))
        scroll.setWidget(pic)
        lay.addWidget(scroll, 1)
        close = push("Kapat")
        close.clicked.connect(dlg.accept)
        lay.addWidget(close, 0, Qt.AlignRight)
        return dlg

    def preview_page(self):
        items = self.list.selectedItems()
        if len(items) == 1:
            self._preview_dialog(self.pages[items[0].data(ID)], self.list.row(items[0]) + 1).exec()

    # ---------------------------------------------------------------- kaydet
    def default_path(self) -> Path:
        folder = settings.fixed_output_dir() or Path((settings.get("scan") or {}).get("folder") or
                                                     Path.home() / "Documents")
        if not folder.is_dir():
            folder = Path.home() / "Documents"
        return unique_path(folder / f"Tarama {datetime.now():%Y-%m-%d %H%M}.pdf")

    def save(self):
        if not self.list.count() or self.worker is not None:
            return
        name, _ = QFileDialog.getSaveFileName(self, "PDF olarak kaydet", str(self.default_path()), "PDF (*.pdf)")
        if not name:
            return
        dst = Path(name)
        if dst.suffix.lower() != ".pdf":
            dst = dst.with_name(dst.name + ".pdf")
        try:
            n = scanner.pages_to_pdf(self.ordered(), dst, self.paper.currentData(), self.quality.currentData(),
                                     title=dst.stem)
        except scanner.ScanError as e:
            self._state("warning", "err", str(e))
            return
        except Exception as e:
            self._state("warning", "err", f"PDF kaydedilemedi: {e}")
            QMessageBox.warning(self, "Kaydedilemedi", f"PDF kaydedilemedi. Dosya başka bir programda açık olabilir.\n\n{e}")
            return
        self._remember()
        saved = dict(settings.get("scan") or {})
        saved["folder"] = str(dst.parent)
        settings.set("scan", saved)
        from ..utils import human_size
        self.dirty = False
        self.saved = dst
        self._enable()
        self._state("check", "ok", f"Kaydedildi: {dst.name} — {n} sayfa, {human_size(dst.stat().st_size)}")

    def shutdown(self):
        """Pencere kapanırken çağrılır: süren tarama ya da aygıt araması bitmeden program kapanıp çökmesin."""
        if self.worker is not None:
            self.worker.stop = True
        for t in (self.worker, self._lister):
            if t is not None and t.isRunning() and not t.wait(3000):
                t.terminate()
                t.wait(1000)

    def _to_ocr(self):
        if self.saved and self.saved.exists():
            self.open_tool.emit("ocr_pdf", [str(self.saved)])
