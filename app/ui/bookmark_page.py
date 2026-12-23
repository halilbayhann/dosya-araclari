"""58: Yer imi (içindekiler) düzenleyici — solda ağaç, sağda sayfa önizlemesi. Kaynak dosya değişmez."""
from __future__ import annotations

from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QScrollArea, QSpinBox, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import outline
from ..core import ToolError, unique_path
from ..utils import open_pdf
from .widgets import label, pixmap_from_fitz, push, reveal, tool_button, toolbar_sep

DATA = Qt.UserRole


class BookmarkPage(QWidget):
    back = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.setAcceptDrops(True)
        self.page_title = "Yer İmi Düzenle"
        self.path: Path | None = None
        self.doc: fitz.Document | None = None
        self.dirty = False
        self._loading = False

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 16, 24, 14)
        root.setSpacing(10)
        back = push("Tüm araçlar", "back", "accent")
        back.setObjectName("Link")
        back.clicked.connect(self.back)
        root.addWidget(back, 0, Qt.AlignLeft)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = label("Yer İmi (İçindekiler) Düzenle", "H1")
        head.addWidget(self.title, 1)
        openb = push("PDF aç", "folder_open")
        openb.clicked.connect(self.open_dialog)
        head.addWidget(openb)
        self.save_btn = push("Kaydet", "save", primary=True, tip="Yer imleriyle yeni bir PDF kaydeder (Ctrl+S)")
        self.save_btn.clicked.connect(self.save)
        head.addWidget(self.save_btn)
        root.addLayout(head)
        self.hint = label("Bir PDF açın. Yer imleri, PDF okuyucunun kenarında görünen tıklanabilir içindekiler listesidir.",
                          "Muted", wrap=True)
        root.addWidget(self.hint)

        bar = QFrame()
        bar.setObjectName("ToolBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(8, 6, 8, 6)
        bl.setSpacing(2)
        self.buttons = []

        def tb(icon_name, tip, fn, text=""):
            b = tool_button(icon_name, tip, text=text)
            b.clicked.connect(fn)
            bl.addWidget(b)
            self.buttons.append(b)
            return b

        tb("plus", "Görünen sayfa için yeni yer imi ekle (Insert)", self.add_item, "Ekle")
        tb("indent", "Alt başlık yap — girintiyi artır (Tab)", lambda: self.shift_level(1))
        tb("outdent", "Üst düzeye çıkar — girintiyi azalt (Shift+Tab)", lambda: self.shift_level(-1))
        tb("up", "Yukarı taşı (Alt+↑)", lambda: self.move(-1))
        tb("down", "Aşağı taşı (Alt+↓)", lambda: self.move(1))
        tb("pin", "Seçili yer imini görünen sayfaya bağla", self.assign_page)
        tb("trash", "Seçili yer imini sil (Delete)", self.delete_item)
        bl.addWidget(toolbar_sep())
        tb("zap", "Büyük ve kalın yazılmış başlıkları bulup yer imi yapar", self.auto_detect, "Başlıkları otomatik bul")
        tb("broom", "Bütün yer imlerini sil", self.clear_all, "Tümünü sil")
        bl.addStretch(1)
        self.count_lbl = label("", "ToolBarLabel")
        bl.addWidget(self.count_lbl)
        root.addWidget(bar)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Başlık", "Sayfa"])
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.tree.setAlternatingRowColors(True)
        self.tree.setIndentation(22)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.Fixed)
        self.tree.header().setStretchLastSection(False)
        self.tree.setColumnWidth(1, 70)
        self.tree.currentItemChanged.connect(self._current_changed)
        self.tree.itemChanged.connect(self._item_edited)
        split.addWidget(self.tree)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(6)
        nav = QHBoxLayout()
        nav.setSpacing(4)
        prev = tool_button("chevron_up", "Önceki sayfa (Page Up)")
        prev.clicked.connect(lambda: self.show_page(self.page_spin.value() - 1))
        nxt = tool_button("chevron_down", "Sonraki sayfa (Page Down)")
        nxt.clicked.connect(lambda: self.show_page(self.page_spin.value() + 1))
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, 1)
        self.page_spin.setPrefix("Sayfa ")
        self.page_spin.setFixedWidth(120)
        self.page_spin.valueChanged.connect(self._render)
        self.page_total = label("", "Muted")
        nav.addWidget(prev)
        nav.addWidget(nxt)
        nav.addWidget(self.page_spin)
        nav.addWidget(self.page_total)
        nav.addStretch(1)
        rv.addLayout(nav)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.scroll.setWidget(self.preview)
        rv.addWidget(self.scroll, 1)
        split.addWidget(right)
        split.setSizes([470, 650])
        root.addWidget(split, 1)
        self.status = label("", "Muted")
        root.addWidget(self.status)

        for seq, fn in ((QKeySequence.Save, self.save), (QKeySequence(Qt.Key_Insert), self.add_item),
                        (QKeySequence(Qt.ALT | Qt.Key_Up), lambda: self.move(-1)),
                        (QKeySequence(Qt.ALT | Qt.Key_Down), lambda: self.move(1)),
                        (QKeySequence(Qt.Key_PageUp), lambda: self.show_page(self.page_spin.value() - 1)),
                        (QKeySequence(Qt.Key_PageDown), lambda: self.show_page(self.page_spin.value() + 1))):
            sc = QShortcut(seq, self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)
        self.tree.installEventFilter(self)
        self._enable()

    # ---------------------------------------------------------------- olaylar
    def eventFilter(self, obj, ev):
        if obj is self.tree and ev.type() == ev.Type.KeyPress and self.tree.state() != QAbstractItemView.EditingState:
            if ev.key() == Qt.Key_Delete:
                self.delete_item()
                return True
            if ev.key() == Qt.Key_Tab:
                self.shift_level(1)
                return True
            if ev.key() == Qt.Key_Backtab:
                self.shift_level(-1)
                return True
        return super().eventFilter(obj, ev)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.load_files([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def refresh_icons(self):
        self.update()

    def _enable(self):
        on = self.doc is not None
        for b in self.buttons:
            b.setEnabled(on)
        self.save_btn.setEnabled(on)
        self.page_spin.setEnabled(on)

    # ---------------------------------------------------------------- dosya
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
        if self.doc:
            self.doc.close()
        self.doc, self.path = doc, pdfs[0]
        self.page_spin.blockSignals(True)
        self.page_spin.setRange(1, doc.page_count)
        self.page_spin.setValue(1)
        self.page_spin.blockSignals(False)
        self.page_total.setText(f"/ {doc.page_count}")
        self.set_items(outline.read_toc(doc))
        self.dirty = False
        self._enable()
        self._title()
        self._render()
        n = self.count()
        self.hint.setText("Başlığı değiştirmek için çift tıklayın. Bir yer imine tıklayınca sayfası sağda görünür. "
                          "Kaynak dosya değişmez; sonuç yeni bir PDF olarak kaydedilir.")
        self.status.setText(f"{n} yer imi okundu." if n else
                            "Bu PDF'te yer imi yok. “Başlıkları otomatik bul” ile başlayabilir ya da elle ekleyebilirsiniz.")

    def _title(self):
        name = f" — {self.path.name}" if self.path else ""
        self.title.setText("Yer İmi (İçindekiler) Düzenle" + name + (" *" if self.dirty else ""))
        self.count_lbl.setText(f"{self.count()} yer imi" if self.doc else "")

    def _touch(self):
        self.dirty = True
        self.status.setText("")
        self._title()

    # ---------------------------------------------------------------- ağaç ↔ liste
    def _make(self, it: dict) -> QTreeWidgetItem:
        node = QTreeWidgetItem([it["title"], str(it["page"])])
        node.setFlags(node.flags() | Qt.ItemIsEditable)
        node.setTextAlignment(1, Qt.AlignCenter)
        node.setData(0, DATA, {"dest": it.get("dest"), "orig_page": it.get("orig_page", 0), "y": it.get("y")})
        return node

    def set_items(self, items: list[dict]):
        self._loading = True
        self.tree.clear()
        stack: list[QTreeWidgetItem] = []
        for it in outline.normalize(items, self.doc.page_count if self.doc else 1):
            node = self._make(it)
            level = it["level"]
            del stack[level - 1:]
            if stack:
                stack[-1].addChild(node)
            else:
                self.tree.addTopLevelItem(node)
            stack.append(node)
        self.tree.expandAll()
        self._loading = False
        self._title()

    def items(self) -> list[dict]:
        out = []

        def walk(node: QTreeWidgetItem, level: int):
            extra = node.data(0, DATA) or {}
            try:
                page = int(node.text(1))
            except ValueError:
                page = 1
            out.append({"level": level, "title": node.text(0), "page": page, "dest": extra.get("dest"),
                        "orig_page": extra.get("orig_page", 0), "y": extra.get("y")})
            for i in range(node.childCount()):
                walk(node.child(i), level + 1)

        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i), 1)
        return out

    def count(self) -> int:
        return len(self.items())

    def _siblings(self, node: QTreeWidgetItem):
        parent = node.parent()
        if parent is None:
            return None, [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        return parent, [parent.child(i) for i in range(parent.childCount())]

    def _take(self, node: QTreeWidgetItem):
        parent = node.parent()
        if parent is None:
            self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(node))
        else:
            parent.takeChild(parent.indexOfChild(node))

    def _insert(self, parent: QTreeWidgetItem | None, index: int, node: QTreeWidgetItem):
        if parent is None:
            self.tree.insertTopLevelItem(index, node)
        else:
            parent.insertChild(index, node)
            parent.setExpanded(True)

    def _select(self, node: QTreeWidgetItem):
        node.setExpanded(True)
        self.tree.setCurrentItem(node)
        self.tree.scrollToItem(node)

    # ---------------------------------------------------------------- düzenleme
    def _current_changed(self, cur, _prev):
        if cur is not None and not self._loading:
            try:
                self.show_page(int(cur.text(1)))
            except ValueError:
                pass

    def _item_edited(self, node: QTreeWidgetItem, col: int):
        if self._loading or self.doc is None:
            return
        self._loading = True
        if col == 1:
            try:
                page = max(1, min(int(node.text(1).strip()), self.doc.page_count))
            except ValueError:
                page = (node.data(0, DATA) or {}).get("orig_page") or 1
            node.setText(1, str(page))
            extra = dict(node.data(0, DATA) or {})
            extra["y"] = None  # sayfa elle değişti: sayfanın başına gitsin
            node.setData(0, DATA, extra)
            self.show_page(page)
        elif not node.text(0).strip():
            node.setText(0, "(adsız)")
        self._loading = False
        self._touch()

    def add_item(self):
        if self.doc is None:
            return
        page = self.page_spin.value()
        node = self._make({"title": f"Yeni yer imi (sayfa {page})", "page": page})
        cur = self.tree.currentItem()
        if cur is None:
            self.tree.addTopLevelItem(node)
        else:
            parent, sibs = self._siblings(cur)
            self._insert(parent, sibs.index(cur) + 1, node)
        self._select(node)
        self._touch()
        self.tree.editItem(node, 0)

    def delete_item(self):
        cur = self.tree.currentItem()
        if cur is None:
            return
        n = 1 + self._descendants(cur)
        if n > 1 and QMessageBox.question(self, "Sil", f"Bu yer imi alt başlıklarıyla birlikte silinecek ({n} öğe). "
                                                       "Devam edilsin mi?") != QMessageBox.Yes:
            return
        self._take(cur)
        self._touch()

    def _descendants(self, node: QTreeWidgetItem) -> int:
        return sum(1 + self._descendants(node.child(i)) for i in range(node.childCount()))

    def move(self, d: int):
        cur = self.tree.currentItem()
        if cur is None:
            return
        parent, sibs = self._siblings(cur)
        i = sibs.index(cur)
        j = i + d
        if not 0 <= j < len(sibs):
            return
        expanded = cur.isExpanded()
        self._loading = True
        self._take(cur)
        self._insert(parent, j, cur)
        cur.setExpanded(expanded)
        self._loading = False
        self._select(cur)
        self._touch()

    def shift_level(self, d: int):
        cur = self.tree.currentItem()
        if cur is None:
            return
        parent, sibs = self._siblings(cur)
        i = sibs.index(cur)
        self._loading = True
        if d > 0:  # üstündeki kardeşin alt başlığı olur
            if i == 0:
                self._loading = False
                self.status.setText("İlk sıradaki yer imi alt başlık yapılamaz; önce üstüne bir yer imi gelmeli.")
                return
            self._take(cur)
            sibs[i - 1].addChild(cur)
            sibs[i - 1].setExpanded(True)
        else:  # üst düzeye çıkar: eski üst başlığın hemen altına yerleşir
            if parent is None:
                self._loading = False
                return
            followers = sibs[i + 1:]
            self._take(cur)
            for f in followers:  # arkasındaki kardeşler onun alt başlığı olur (sıra bozulmasın)
                self._take(f)
                cur.addChild(f)
            gp, gsibs = self._siblings(parent)
            self._insert(gp, gsibs.index(parent) + 1, cur)
        self._loading = False
        self._select(cur)
        self._touch()

    def assign_page(self):
        cur = self.tree.currentItem()
        if cur is None:
            self.status.setText("Önce listeden bir yer imi seçin.")
            return
        cur.setText(1, str(self.page_spin.value()))

    def clear_all(self):
        if not self.tree.topLevelItemCount():
            return
        if QMessageBox.question(self, "Tümünü sil", "Bütün yer imleri silinsin mi?") != QMessageBox.Yes:
            return
        self.tree.clear()
        self._touch()

    def auto_detect(self):
        if self.doc is None:
            return
        found = outline.detect_headings(self.doc)
        if not found:
            QMessageBox.information(self, "Başlık bulunamadı",
                                    "Bu PDF'te gövde yazısından belirgin biçimde büyük ya da kalın başlık bulunamadı. "
                                    "Taranmış (resim) PDF'lerde önce OCR aracını kullanın.")
            return
        if self.tree.topLevelItemCount() and QMessageBox.question(
                self, "Yer imleri değişecek",
                f"{len(found)} başlık bulundu. Mevcut yer imlerinin yerine bunlar konsun mu?") != QMessageBox.Yes:
            return
        self.set_items(found)
        self._touch()
        self.status.setText(f"{len(found)} başlık bulundu. Yanlış olanları silebilir, adlarını düzeltebilirsiniz.")

    # ---------------------------------------------------------------- önizleme
    def show_page(self, page: int):
        if self.doc is None:
            return
        self.page_spin.setValue(max(1, min(page, self.doc.page_count)))

    def _render(self, *_):
        if self.doc is None:
            self.preview.setPixmap(QPixmap())
            return
        page = self.doc[self.page_spin.value() - 1]
        width = max(300, self.scroll.viewport().width() - 24)
        dpr = self.devicePixelRatioF()
        s = width * dpr / max(1.0, page.rect.width)
        pm = QPixmap.fromImage(pixmap_from_fitz(page.get_pixmap(matrix=fitz.Matrix(s, s), alpha=False)))
        pm.setDevicePixelRatio(dpr)
        self.preview.setPixmap(pm)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._render()

    # ---------------------------------------------------------------- kaydet
    def save(self):
        if self.doc is None or self.path is None:
            return
        if self.tree.state() == QAbstractItemView.EditingState:
            self.tree.setFocus()
        default = unique_path(self.path.with_name(self.path.stem + "_yerimli.pdf"))
        out, _ = QFileDialog.getSaveFileName(self, "Kaydet", str(default), "PDF (*.pdf)")
        if not out:
            return
        if Path(out).resolve() == self.path.resolve():
            QMessageBox.warning(self, "Farklı bir ad seçin", "Kaynak dosyanın üzerine yazılamaz; yeni bir ad seçin.")
            return
        try:
            n = outline.save_with_toc(self.path, Path(out), self.items())
        except Exception as e:
            QMessageBox.warning(self, "Kaydedilemedi", f"Dosya kaydedilemedi: {e}")
            return
        self.dirty = False
        self._title()
        self.status.setText(f"Kaydedildi ({n} yer imi): {out}")
        reveal(out)
