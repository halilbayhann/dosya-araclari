"""33: PDF form doldurma — alanlar liste hâlinde, seçilen alan önizlemede işaretli."""
from __future__ import annotations

from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QScrollArea, QSplitter, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import ToolError, unique_path
from ..utils import open_pdf, text_width, draw_text
from .widgets import label, pixmap_from_fitz, push, reveal

T = fitz
TYPE_NAMES = {T.PDF_WIDGET_TYPE_TEXT: "Yazı", T.PDF_WIDGET_TYPE_CHECKBOX: "Onay kutusu",
              T.PDF_WIDGET_TYPE_RADIOBUTTON: "Seçenek", T.PDF_WIDGET_TYPE_COMBOBOX: "Açılır liste",
              T.PDF_WIDGET_TYPE_LISTBOX: "Liste", T.PDF_WIDGET_TYPE_SIGNATURE: "İmza alanı"}


class FormPage(QWidget):
    back = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.path: Path | None = None
        self.doc: fitz.Document | None = None
        self.fields: list[dict] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 16, 24, 16)
        root.setSpacing(10)
        back = push("Tüm araçlar", "back", "accent")
        back.setObjectName("Link")
        back.clicked.connect(self.back)
        root.addWidget(back, 0, Qt.AlignLeft)
        head = QHBoxLayout()
        self.title = label("Form Doldur", "H1")
        head.addWidget(self.title)
        head.addStretch(1)
        openb = push("PDF aç", "folder_open")
        openb.clicked.connect(self.open_dialog)
        head.addWidget(openb)
        self.flatten = QCheckBox("Kaydederken düzleştir (sonradan değiştirilemesin)")
        head.addWidget(self.flatten)
        save = push("Kaydet", "save", primary=True)
        save.clicked.connect(self.save)
        head.addWidget(save)
        root.addLayout(head)
        self.hint = label("Doldurulabilir alanları olan bir PDF açın. Değerleri tabloya yazın; seçtiğiniz alan sağda "
                          "kırmızı çerçeveyle gösterilir.", "Muted", wrap=True)
        root.addWidget(self.hint)
        split = QSplitter(Qt.Horizontal)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Sayfa", "Alan", "Tür", "Değer"])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Interactive)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 180)
        self.table.currentCellChanged.connect(lambda r, *_: self._preview(r))
        split.addWidget(self.table)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        scroll.setWidget(self.preview)
        split.addWidget(scroll)
        split.setSizes([620, 480])
        root.addWidget(split, 1)

    def open_dialog(self):
        f, _ = QFileDialog.getOpenFileName(self, "PDF seçin", "", "PDF (*.pdf)")
        if f:
            self.load_files([f])

    def load_files(self, paths):
        pdfs = [Path(p) for p in paths if str(p).lower().endswith(".pdf")]
        if not pdfs:
            return
        try:
            doc = open_pdf(pdfs[0])
        except ToolError as e:
            QMessageBox.warning(self, "Açılamadı", str(e))
            return
        if self.doc:
            self.doc.close()
        self.doc, self.path = doc, pdfs[0]
        self.title.setText("Form Doldur — " + self.path.name)
        self.fields = []
        radios: dict[str, dict] = {}
        for page in doc:
            for w in page.widgets():
                t = w.field_type
                if t == T.PDF_WIDGET_TYPE_BUTTON:
                    continue
                if t == T.PDF_WIDGET_TYPE_RADIOBUTTON:
                    g = radios.get(w.field_name)
                    if g is None:
                        g = {"page": page.number, "name": w.field_name, "type": t, "rect": w.rect, "xrefs": [],
                             "states": [], "value": None}
                        radios[w.field_name] = g
                        self.fields.append(g)
                    state = w.on_state()
                    g["xrefs"].append(w.xref)
                    g["states"].append(state)
                    if w.field_value not in (False, "Off", None, ""):
                        g["value"] = state
                    continue
                self.fields.append({"page": page.number, "name": w.field_name or "(adsız)", "type": t,
                                    "rect": w.rect, "xrefs": [w.xref], "value": w.field_value,
                                    "choices": list(w.choice_values or []), "flags": w.field_flags or 0})
        self.table.setRowCount(0)
        for f in self.fields:
            r = self.table.rowCount()
            self.table.insertRow(r)
            for c, text in enumerate((str(f["page"] + 1), f["name"], TYPE_NAMES.get(f["type"], "?"))):
                it = QTableWidgetItem(text)
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, c, it)
            self.table.setCellWidget(r, 3, self._editor(f))
        if not self.fields:
            self.hint.setText("⚠ Bu PDF'te doldurulabilir form alanı yok. Yazı eklemek için 'PDF Düzenle' aracını kullanın.")
        else:
            self.hint.setText(f"{len(self.fields)} alan bulundu. Değerleri yazın ve 'Kaydet'e tıklayın.")
            self.table.selectRow(0)
            self._preview(0)

    def _editor(self, f: dict) -> QWidget:
        t = f["type"]
        if t == T.PDF_WIDGET_TYPE_CHECKBOX:
            w = QCheckBox()
            w.setChecked(f["value"] not in (False, "Off", None, ""))
        elif t == T.PDF_WIDGET_TYPE_RADIOBUTTON:
            w = QComboBox()
            w.addItem("(seçilmedi)", None)
            for s in f["states"]:
                w.addItem(str(s), s)
            idx = w.findData(f["value"])
            w.setCurrentIndex(max(0, idx))
        elif t in (T.PDF_WIDGET_TYPE_COMBOBOX, T.PDF_WIDGET_TYPE_LISTBOX):
            w = QComboBox()
            w.setEditable(t == T.PDF_WIDGET_TYPE_COMBOBOX and bool(f["flags"] & (1 << 18)))
            w.addItem("", "")
            for ch in f["choices"]:
                val = ch[0] if isinstance(ch, (list, tuple)) else ch
                w.addItem(str(val), str(val))
            cur = f["value"] if isinstance(f["value"], str) else ""
            idx = w.findData(cur)
            if idx >= 0:
                w.setCurrentIndex(idx)
            elif w.isEditable():
                w.setEditText(cur)
        elif t == T.PDF_WIDGET_TYPE_SIGNATURE:
            w = QLabel("  (imza alanı — 'PDF İmzala' aracını kullanın)")
            w.setObjectName("Muted")
        else:
            w = QLineEdit(str(f["value"] or ""))
        return w

    def _value(self, row: int):
        w = self.table.cellWidget(row, 3)
        if isinstance(w, QCheckBox):
            return w.isChecked()
        if isinstance(w, QComboBox):
            return w.currentText() if w.isEditable() else w.currentData()
        if isinstance(w, QLineEdit):
            return w.text()
        return None

    def _preview(self, row: int):
        if not self.doc or row < 0 or row >= len(self.fields):
            return
        f = self.fields[row]
        page = self.doc[f["page"]]
        width = max(300, self.preview.parentWidget().width() - 30)
        z = width / page.rect.width
        img = pixmap_from_fitz(page.get_pixmap(matrix=fitz.Matrix(z, z), alpha=False))
        pm = QPixmap.fromImage(img)
        r = fitz.Rect(f["rect"]) * page.rotation_matrix
        p = QPainter(pm)
        p.setPen(QPen(QColor("#E5533D"), 3))
        p.drawRect(int(r.x0 * z) - 3, int(r.y0 * z) - 3, int(r.width * z) + 6, int(r.height * z) + 6)
        p.end()
        self.preview.setPixmap(pm)

    def save(self):
        if not self.doc or not self.fields:
            return
        default = unique_path(self.path.with_name(self.path.stem + "_doldurulmus.pdf"))
        out, _ = QFileDialog.getSaveFileName(self, "Kaydet", str(default), "PDF (*.pdf)")
        if not out:
            return
        values = {}
        for row, f in enumerate(self.fields):
            for x in f["xrefs"]:
                values[x] = (f, self._value(row))
        try:
            doc = open_pdf(self.path)
            flatten = self.flatten.isChecked()
            for page in doc:
                widgets = list(page.widgets())
                to_draw = []
                for w in widgets:
                    if w.xref not in values:
                        continue
                    f, v = values[w.xref]
                    t = w.field_type
                    if t == T.PDF_WIDGET_TYPE_CHECKBOX:
                        w.field_value = bool(v)
                        w.update()
                    elif t == T.PDF_WIDGET_TYPE_RADIOBUTTON:
                        w.field_value = (v is not None and w.on_state() == v)
                        w.update()
                    elif t in (T.PDF_WIDGET_TYPE_TEXT, T.PDF_WIDGET_TYPE_COMBOBOX, T.PDF_WIDGET_TYPE_LISTBOX):
                        v = "" if v is None else str(v)
                        if flatten:
                            to_draw.append((fitz.Rect(w.rect), v, w.text_fontsize or 0))
                            page.delete_widget(w)
                        else:
                            w.field_value = v
                            w.update()
                for rect, v, size in to_draw:
                    if not v:
                        continue
                    vr = rect * page.rotation_matrix
                    size = size or min(11.0, vr.height * 0.62)
                    while size > 4 and text_width(v, size) > vr.width - 4:
                        size -= 0.5
                    draw_text(page, vr.x0 + 2, vr.y0 + (vr.height + size * 0.7) / 2, v, size)
            if flatten:
                doc.bake()
            else:
                doc.need_appearances(True)  # PDF okuyucu Türkçe karakterli değerleri kendi yazı tipiyle çizer
            doc.save(out, garbage=3, deflate=True)
            doc.close()
        except Exception as e:
            QMessageBox.warning(self, "Kaydedilemedi", f"Form kaydedilemedi: {e}")
            return
        self.hint.setText(f"✔ Kaydedildi: {out}")
        reveal(out)
