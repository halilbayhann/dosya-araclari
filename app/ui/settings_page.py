"""Ayarlar ve 49: Sağ tık menüsü."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QMessageBox,
                               QPushButton, QRadioButton, QScrollArea, QVBoxLayout, QWidget)

from .. import APP_NAME, VERSION, office, shell
from ..ops import ocr, webprint
from ..paths import data_dir, tessdata_dir
from ..settings import settings
from .widgets import icon_label, label, open_path, push


class SettingsPage(QWidget):
    back = Signal()
    theme_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 16, 24, 16)
        back = push("Tüm araçlar", "back", "accent")
        back.setObjectName("Link")
        back.clicked.connect(self.back)
        outer.addWidget(back, 0, Qt.AlignLeft)
        outer.addWidget(label("Ayarlar", "H1"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 8, 8, 8)
        lay.setSpacing(14)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        def panel(title):
            f = QFrame()
            f.setObjectName("Panel")
            v = QVBoxLayout(f)
            v.setContentsMargins(18, 14, 18, 14)
            v.setSpacing(8)
            v.addWidget(label(title, "H2"))
            lay.addWidget(f)
            return v

        # kayıt yeri
        v = panel("Sonuç dosyaları nereye kaydedilsin?")
        self.rb_beside = QRadioButton("Kaynak dosyanın bulunduğu klasöre (önerilen)")
        self.rb_fixed = QRadioButton("Her zaman şu klasöre:")
        grp = QButtonGroup(self)
        grp.addButton(self.rb_beside)
        grp.addButton(self.rb_fixed)
        v.addWidget(self.rb_beside)
        row = QHBoxLayout()
        row.addWidget(self.rb_fixed)
        self.dir_lbl = label(settings.get("output_dir"), "Muted")
        row.addWidget(self.dir_lbl, 1)
        pick = QPushButton("Klasör seç…")
        pick.clicked.connect(self._pick_dir)
        row.addWidget(pick)
        v.addLayout(row)
        (self.rb_fixed if settings.get("output_mode") == "fixed" else self.rb_beside).setChecked(True)
        self.rb_fixed.toggled.connect(lambda on: settings.set("output_mode", "fixed" if on else "beside"))
        self.open_after = QCheckBox("İşlem bitince sonuç klasörünü otomatik aç")
        self.open_after.setChecked(bool(settings.get("open_folder_after")))
        self.open_after.toggled.connect(lambda on: settings.set("open_folder_after", on))
        v.addWidget(self.open_after)
        v.addWidget(label("Program hiçbir zaman orijinal dosyanın üzerine yazmaz; sonuçlar yeni adla kaydedilir "
                          "(ör. rapor_sikistirilmis.pdf).", "Help", wrap=True))

        # görünüm
        v = panel("Görünüm")
        row = QHBoxLayout()
        row.addWidget(label("Tema:", None))
        self.theme = QComboBox()
        for key, text in (("system", "Windows ile aynı"), ("light", "Açık"), ("dark", "Koyu")):
            self.theme.addItem(text, key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(settings.get("theme"))))
        self.theme.currentIndexChanged.connect(self._theme)
        row.addWidget(self.theme)
        row.addStretch(1)
        v.addLayout(row)

        # sağ tık menüsü
        v = panel("Sağ tık menüsü")
        v.addWidget(label("Dosya Gezgini'nde PDF, resim ve Office dosyalarına sağ tıklayınca 'Dosya Araçları' menüsü "
                          "çıkar: birleştir, sıkıştır, PDF'ye dönüştür, imzala… Birden çok dosya seçip birleştirebilirsiniz. "
                          "Yalnızca sizin kullanıcı hesabınıza eklenir, yönetici izni gerekmez ve tek tıkla kaldırılır.",
                          "Muted", wrap=True))
        v.addWidget(label("Windows 11'de menü, 'Diğer seçenekleri göster' altında görünür.", "Help", wrap=True))
        row = QHBoxLayout()
        self.cm_status = label("", None)
        row.addWidget(self.cm_status, 1)
        self.cm_install = QPushButton("Sağ tık menüsünü ekle")
        self.cm_install.setObjectName("Primary")
        self.cm_install.clicked.connect(self._cm_install)
        self.cm_remove = QPushButton("Kaldır")
        self.cm_remove.clicked.connect(self._cm_remove)
        row.addWidget(self.cm_install)
        row.addWidget(self.cm_remove)
        v.addLayout(row)
        self._cm_refresh()

        # kısayol
        v = panel("Masaüstü kısayolları")
        for text, studio in (("Dosya Araçları", False), ("PDF Sayfa Düzenleyici", True)):
            row = QHBoxLayout()
            row.addWidget(label(f"Masaüstüne '{text}' kısayolu ekleyin.", "Muted"), 1)
            sc = QPushButton(f"{text} kısayolu oluştur")
            sc.clicked.connect(lambda _=False, s=studio: self._shortcut(s))
            row.addWidget(sc)
            v.addLayout(row)

        # bileşenler
        v = panel("Bileşen durumu")
        rows = [
            ("Microsoft Word", office.is_installed("word"), "Word → PDF, Office biçimi dönüştürme"),
            ("Microsoft Excel", office.is_installed("excel"), "Excel → PDF"),
            ("Microsoft PowerPoint", office.is_installed("powerpoint"), "PowerPoint → PDF"),
            ("OCR dil dosyaları", ocr.available(),
             ", ".join(sorted(p.stem for p in tessdata_dir().glob("*.traineddata"))) if tessdata_dir() else "bulunamadı"),
            ("Microsoft Edge", bool(webprint.find_browser()), "Web sayfası / HTML → PDF"),
            ("QR kod / barkod bileşeni", importlib.util.find_spec("zxingcpp") is not None, "QR kod ve barkod oluşturma, okuma"),
        ]
        for name, ok, info in rows:
            line = QHBoxLayout()
            line.setSpacing(8)
            line.addWidget(icon_label("check" if ok else "close", "ok" if ok else "err", 16))
            line.addWidget(label(f"<b>{name}</b> — {info}" + ("" if ok else " <i>(bulunamadı)</i>"), None, wrap=True), 1)
            v.addLayout(line)

        v = panel("Hakkında")
        v.addWidget(label(f"{APP_NAME} {VERSION} · Tüm işlemler bilgisayarınızda yapılır; dosyalar internete gönderilmez.",
                          "Muted", wrap=True))
        row = QHBoxLayout()
        lg = QPushButton("Hata kaydını aç")
        lg.clicked.connect(lambda: open_path(data_dir() / "hata_kaydi.log") if (data_dir() / "hata_kaydi.log").exists()
                           else QMessageBox.information(self, "Hata kaydı", "Henüz kaydedilmiş bir hata yok."))
        dd = QPushButton("Ayar klasörünü aç")
        dd.clicked.connect(lambda: open_path(data_dir()))
        row.addWidget(lg)
        row.addWidget(dd)
        row.addStretch(1)
        v.addLayout(row)
        lay.addStretch(1)

    def _pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Kayıt klasörü", settings.get("output_dir"))
        if d:
            settings.set("output_dir", str(Path(d)))
            self.dir_lbl.setText(str(Path(d)))
            self.rb_fixed.setChecked(True)

    def _theme(self):
        key = self.theme.currentData()
        settings.set("theme", key)
        self.theme_changed.emit(key)

    def _cm_refresh(self):
        on = shell.is_installed()
        self.cm_status.setText("✔ Sağ tık menüsü ekli." if on else "Sağ tık menüsü ekli değil.")
        self.cm_install.setText("Menüyü yenile" if on else "Sağ tık menüsünü ekle")
        self.cm_remove.setEnabled(on)

    def _cm_install(self):
        try:
            shell.install()
        except OSError as e:
            QMessageBox.warning(self, "Eklenemedi", f"Sağ tık menüsü eklenemedi: {e}")
        self._cm_refresh()

    def _cm_remove(self):
        shell.uninstall()
        self._cm_refresh()

    def _shortcut(self, studio: bool = False):
        try:
            p = shell.create_desktop_shortcut(studio)
            QMessageBox.information(self, "Kısayol", f"Kısayol oluşturuldu:\n{p}")
        except Exception as e:
            QMessageBox.warning(self, "Kısayol", f"Kısayol oluşturulamadı: {e}")
