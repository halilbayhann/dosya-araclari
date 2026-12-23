"""57: Toplu yeniden adlandırma — kurallar solda, canlı önizleme tablosu sağda. İşlem geri alınabilir."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
                               QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMessageBox, QScrollArea, QSpinBox, QSplitter,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import renamer
from . import icons, theme
from .widgets import label, push, reveal

MAX_FILES = 20000


class RenamePage(QWidget):
    back = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.setAcceptDrops(True)
        self.page_title = "Toplu Yeniden Adlandır"
        self.files: list[Path] = []
        self.rows: list[renamer.Row] = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.refresh)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 16, 24, 14)
        root.setSpacing(10)
        back = push("Tüm araçlar", "back", "accent")
        back.setObjectName("Link")
        back.clicked.connect(self.back)
        root.addWidget(back, 0, Qt.AlignLeft)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(label(self.page_title, "H1"))
        head.addStretch(1)
        addf = push("Dosya ekle", "file_plus")
        addf.clicked.connect(self.add_files)
        addd = push("Klasör ekle", "folder_open")
        addd.clicked.connect(self.add_folder)
        clr = push("Listeyi temizle", "broom")
        clr.clicked.connect(self.clear)
        for b in (addf, addd, clr):
            head.addWidget(b)
        root.addLayout(head)
        root.addWidget(label("Dosyaları buraya sürükleyin ya da ekleyin. Kuralları değiştirdikçe yeni adlar sağda anında "
                             "görünür; onaylamadan hiçbir dosyaya dokunulmaz.", "Muted", wrap=True))

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(self._build_rules())
        split.addWidget(self._build_table())
        split.setSizes([400, 720])
        root.addWidget(split, 1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.state_icon = QLabel()
        self.state_icon.setFixedSize(20, 20)
        foot.addWidget(self.state_icon)
        self.summary = label("", "Strong", wrap=True)
        foot.addWidget(self.summary, 1)
        self.undo_btn = push("Son işlemi geri al", "undo", tip="En son yapılan toplu adlandırmayı eski hâline döndürür")
        self.undo_btn.clicked.connect(self.undo)
        foot.addWidget(self.undo_btn)
        self.show_btn = push("Klasörde göster", "folder_open")
        self.show_btn.clicked.connect(self._reveal)
        foot.addWidget(self.show_btn)
        self.apply_btn = push("Yeniden adlandır", "check", primary=True)
        self.apply_btn.clicked.connect(self.apply)
        foot.addWidget(self.apply_btn)
        root.addLayout(foot)
        self.refresh()

    # ---------------------------------------------------------------- kurallar
    def _build_rules(self) -> QWidget:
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

        def section(text):
            lb = label(text, "H2")
            v.addSpacing(4)
            v.addWidget(lb)

        section("Ad kalıbı")
        self.pattern = QLineEdit("{ad}")
        self.pattern.setToolTip("Yeni adın nasıl oluşacağı. Aşağıdaki düğmelerle parça ekleyebilirsiniz.")
        v.addWidget(self.pattern)
        tok = QHBoxLayout()
        tok.setSpacing(4)
        for token, tip in renamer.TOKENS:
            b = push(token, tip=tip + " ekle")
            b.setObjectName("Ghost")
            b.clicked.connect(lambda _=False, t=token: self.pattern.insert(t))
            tok.addWidget(b)
        tok.addStretch(1)
        v.addLayout(tok)
        v.addWidget(label("Örnek: “Tutanak {n}” → Tutanak 001, Tutanak 002…\n“{tarih} {ad}” → 2026-12-23 Rapor",
                          "Help", wrap=True))

        num = QGridLayout()
        num.setHorizontalSpacing(8)
        num.setVerticalSpacing(2)
        self.start = QSpinBox()
        self.start.setRange(0, 9_999_999)
        self.start.setValue(1)
        self.step = QSpinBox()
        self.step.setRange(1, 1000)
        self.step.setValue(1)
        self.digits = QSpinBox()
        self.digits.setRange(1, 8)
        self.digits.setValue(3)
        for col, (cap, w, tip) in enumerate((("{n} başlangıcı", self.start, "İlk dosyaya verilecek numara"),
                                             ("Artış", self.step, "Her dosyada numaranın kaç artacağı"),
                                             ("Hane sayısı", self.digits, "3 → 001, 002…  ·  1 → 1, 2…"))):
            w.setToolTip(tip)
            w.setMinimumWidth(60)
            num.addWidget(label(cap, "Help"), 0, col)
            num.addWidget(w, 1, col)
            num.setColumnStretch(col, 1)
        v.addLayout(num)
        form = QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.date_format = QComboBox()
        for key, shown in (("iso", "2026-12-23"), ("tr", "23.12.2026"), ("compact", "20261223")):
            self.date_format.addItem(shown, key)
        form.addRow("Tarih biçimi", self.date_format)
        self.sort = QComboBox()
        for key, shown in (("added", "Eklendiği sıra"), ("name", "Ada göre (A→Z, 1-2-10)"),
                           ("date", "Tarihe göre (eski → yeni)"), ("size", "Boyuta göre (küçük → büyük)")):
            self.sort.addItem(shown, key)
        form.addRow("Sıralama", self.sort)
        v.addLayout(form)

        section("Bul ve değiştir")
        f2 = QFormLayout()
        f2.setHorizontalSpacing(10)
        f2.setVerticalSpacing(8)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Adda aranacak yazı")
        self.replace = QLineEdit()
        self.replace.setPlaceholderText("Yerine yazılacak (boşsa silinir)")
        f2.addRow("Bul", self.find)
        f2.addRow("Değiştir", self.replace)
        v.addLayout(f2)
        self.match_case = QCheckBox("Büyük/küçük harfe duyarlı")
        self.regex = QCheckBox("Düzenli ifade (ileri düzey)")
        v.addWidget(self.match_case)
        v.addWidget(self.regex)

        section("Harfler ve boşluklar")
        f3 = QFormLayout()
        f3.setHorizontalSpacing(10)
        f3.setVerticalSpacing(8)
        self.case = QComboBox()
        for key, shown in (("keep", "Değiştirme"), ("upper", "TÜMÜ BÜYÜK"), ("lower", "tümü küçük"),
                           ("title", "Baş Harfler Büyük")):
            self.case.addItem(shown, key)
        f3.addRow("Harf düzeni", self.case)
        self.spaces = QComboBox()
        for key, shown in (("keep", "Değiştirme"), ("underscore", "Alt çizgi yap (a_b)"), ("dash", "Tire yap (a-b)"),
                           ("remove", "Kaldır (ab)")):
            self.spaces.addItem(shown, key)
        f3.addRow("Boşluklar", self.spaces)
        v.addLayout(f3)
        self.plain_tr = QCheckBox("Türkçe harfleri sadeleştir (ç→c, ş→s…)")
        self.plain_tr.setToolTip("ç→c, ğ→g, ı→i, ö→o, ş→s, ü→u — eski programlar ve e-posta ekleri için")
        self.lower_ext = QCheckBox("Uzantıyı küçük harf yap (.PDF → .pdf)")
        v.addWidget(self.plain_tr)
        v.addWidget(self.lower_ext)
        v.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll)

        for w in (self.pattern, self.find, self.replace):
            w.textChanged.connect(self.schedule)
        for w in (self.start, self.step, self.digits):
            w.valueChanged.connect(self.schedule)
        for w in (self.date_format, self.sort, self.case, self.spaces):
            w.currentIndexChanged.connect(self.schedule)
        for w in (self.match_case, self.regex, self.plain_tr, self.lower_ext):
            w.toggled.connect(self.schedule)
        return panel

    def _build_table(self) -> QWidget:
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Şimdiki ad", "Yeni ad", "Durum"])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.Interactive)
        self.table.setColumnWidth(2, 250)
        return self.table

    def rules(self) -> renamer.Rules:
        return renamer.Rules(pattern=self.pattern.text(), find=self.find.text(), replace=self.replace.text(),
                             match_case=self.match_case.isChecked(), regex=self.regex.isChecked(),
                             start=self.start.value(), step=self.step.value(), digits=self.digits.value(),
                             case=self.case.currentData(), plain_tr=self.plain_tr.isChecked(),
                             spaces=self.spaces.currentData(), lower_ext=self.lower_ext.isChecked(),
                             date_format=self.date_format.currentData(), sort=self.sort.currentData())

    # ---------------------------------------------------------------- dosyalar
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.load_files([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Dosyaları seçin")
        if files:
            self.load_files(files)

    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Klasör seçin (içindeki dosyalar eklenir)")
        if d:
            self.load_files([d])

    def load_files(self, paths):
        have = {str(p).lower() for p in self.files}
        for raw in paths:
            p = Path(raw)
            items = sorted((c for c in p.iterdir() if c.is_file()), key=lambda c: renamer.natural_key(c.name)) \
                if p.is_dir() else [p]
            for f in items:
                if f.is_file() and str(f).lower() not in have and not f.name.startswith(".~adlandir-"):
                    if len(self.files) >= MAX_FILES:
                        break
                    self.files.append(f)
                    have.add(str(f).lower())
        self.refresh()

    def clear(self):
        self.files = []
        self.refresh()

    # ---------------------------------------------------------------- önizleme
    def schedule(self, *_):
        self._timer.start(150)

    def refresh(self):
        self.files = [f for f in self.files if f.exists()]
        self.rows = renamer.plan(self.files, self.rules()) if self.files else []
        ok_col, err_col, mute = QColor(theme.C["ok"]), QColor(theme.C["err"]), QColor(theme.C["muted"])
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            old = QTableWidgetItem(r.src.name)
            old.setToolTip(str(r.src))
            new = QTableWidgetItem(r.new_name)
            if r.status == "ok":
                state = QTableWidgetItem("Değişecek")
                state.setForeground(QBrush(ok_col))
                f = new.font()
                f.setBold(True)
                new.setFont(f)
            elif r.status == "same":
                state = QTableWidgetItem("Aynı kalıyor")
                state.setForeground(QBrush(mute))
                new.setForeground(QBrush(mute))
            else:
                state = QTableWidgetItem(r.message)
                state.setForeground(QBrush(err_col))
                new.setForeground(QBrush(err_col))
            for c, it in enumerate((old, new, state)):
                self.table.setItem(i, c, it)
        self.table.setUpdatesEnabled(True)
        n_ok = sum(r.status == "ok" for r in self.rows)
        n_err = sum(r.status == "error" for r in self.rows)
        n_same = sum(r.status == "same" for r in self.rows)
        if not self.rows:
            self._state("info", "muted", "Henüz dosya eklenmedi.")
        elif n_err:
            self._state("warning", "err", f"{n_err} dosyada sorun var (kırmızı satırlar). Düzeltmeden işlem yapılamaz.")
        elif not n_ok:
            self._state("info", "muted", f"{len(self.rows)} dosya: bu kurallarla hiçbir ad değişmiyor.")
        else:
            self._state("check", "ok", f"{n_ok} dosyanın adı değişecek" + (f", {n_same} dosya aynı kalacak." if n_same else "."))
        self.apply_btn.setEnabled(bool(n_ok) and not n_err)
        self.show_btn.setEnabled(bool(self.files))
        when, pairs = renamer.load_log()
        self.undo_btn.setEnabled(bool(pairs))
        self.undo_btn.setToolTip(f"Son işlem: {when.replace('T', ' ')} — {len(pairs)} dosya" if pairs
                                 else "Geri alınacak işlem yok")

    def _state(self, icon_name: str, role: str, text: str):
        col = {"ok": theme.C["ok"], "err": theme.C["err"], "muted": theme.C["muted"]}.get(role, theme.C["text"])
        self.state_icon.setPixmap(icons.pixmap(icon_name, col, 20))
        self.summary.setText(text)

    def refresh_icons(self):
        self.refresh()

    def _reveal(self):
        if self.files:
            reveal(self.files[0])

    # ---------------------------------------------------------------- uygula / geri al
    def apply(self):
        todo = [r for r in self.rows if r.status == "ok"]
        if not todo or any(r.status == "error" for r in self.rows):
            return
        if len(todo) >= 25 and QMessageBox.question(
                self, "Onay", f"{len(todo)} dosyanın adı değiştirilecek. Devam edilsin mi?") != QMessageBox.Yes:
            return
        out = renamer.apply(self.rows)
        mapping = {str(old).lower(): new for old, new in out.renamed}
        self.files = [mapping.get(str(f).lower(), f) for f in self.files]
        # numaralı kalıp aynı dosyalara bir daha uygulanmasın diye kalıp sıfırlanır
        self.pattern.setText("{ad}")
        self.find.clear()
        self.replace.clear()
        self.refresh()
        if out.failed:
            names = "\n".join(f"• {p.name}: {m}" for p, m in out.failed[:8])
            more = f"\n… ve {len(out.failed) - 8} dosya daha" if len(out.failed) > 8 else ""
            self._state("warning", "err", f"{len(out.renamed)} dosya adlandırıldı, {len(out.failed)} dosya adlandırılamadı.")
            QMessageBox.warning(self, "Bazı dosyalar adlandırılamadı", names + more)
        else:
            self._state("check", "ok", f"{len(out.renamed)} dosya yeniden adlandırıldı. Vazgeçerseniz “Son işlemi geri al”.")

    def undo(self):
        _when, pairs = renamer.load_log()
        if not pairs:
            return
        out = renamer.undo_last()
        mapping = {str(new).lower(): old for new, old in out.renamed}
        self.files = [mapping.get(str(f).lower(), f) for f in self.files]
        self.refresh()
        if out.failed:
            self._state("warning", "err", f"{len(out.renamed)} dosya eski adına döndü, {len(out.failed)} dosya döndürülemedi.")
        else:
            self._state("check", "ok", f"Geri alındı: {len(out.renamed)} dosya eski adına döndü.")
