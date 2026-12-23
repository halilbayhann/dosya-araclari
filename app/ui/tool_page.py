"""Genel araç sayfası: dosya listesi + seçenekler + çalıştırma/ilerleme/sonuç özeti."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QFileInfo, QSize, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QFileDialog, QFileIconProvider, QFrame, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QScrollArea, QSplitter, QVBoxLayout, QWidget)

from .. import office
from ..core import TOOLS, Job, Result, Tool, execute
from ..ops import ocr, webprint
from ..settings import settings
from ..utils import human_size, size_change
from . import icons, theme
from .widgets import FileList, OptionsForm, label, open_path, push, reveal, tool_button

# Dosyaya özgü ya da gizli olduğu için hatırlanmayan seçenek türleri
SECRET_KINDS = ("password", "file", "region", "pages")


class Worker(QThread):
    progress = Signal(float, str)
    log = Signal(str)
    done = Signal(object)

    def __init__(self, job_factory):
        super().__init__()
        self.job: Job = job_factory(self.progress.emit, self.log.emit)

    def run(self):
        self.done.emit(execute(self.job))


def requirement_problem(tool: Tool) -> str | None:
    for need in tool.needs:
        if need == "office":
            kinds = {"word_to_pdf": ["word"], "excel_to_pdf": ["excel"], "ppt_to_pdf": ["powerpoint"]}.get(
                tool.id, ["word", "excel", "powerpoint"])
            if not any(office.is_installed(k) for k in kinds):
                return "Bu araç Microsoft Office gerektirir; bilgisayarda bulunamadı."
        elif need == "ocr" and not ocr.available():
            return "OCR dil dosyaları (tessdata) bulunamadı. Program klasöründeki 'tessdata' klasörünü kontrol edin."
        elif need == "edge" and not webprint.find_browser():
            return "Bu araç Microsoft Edge ya da Google Chrome gerektirir; bulunamadı."
    return None


class OutputChooser(QWidget):
    def __init__(self, no_source: bool = False):
        super().__init__()
        self.no_source = no_source  # girdi dosyası olmayan araç (ör. QR kod): "kaynağın yanı" yoktur, Belgeler'e yazılır
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.custom: Path | None = None
        self.icon = QLabel()
        self.icon.setFixedSize(18, 18)
        self.text = QLabel()
        self.text.setObjectName("Muted")
        self.text.setWordWrap(True)
        btn = QPushButton("Değiştir   ")
        menu = QMenu(btn)
        menu.addAction("Belgeler klasörüne" if no_source else "Kaynak dosyanın yanına", self._beside)
        menu.addAction("Klasör seç…", self._pick)
        btn.setMenu(menu)
        lay.addWidget(self.icon)
        lay.addWidget(self.text, 1)
        lay.addWidget(btn)
        self.refresh()

    def _beside(self):
        self.custom = None
        self._force_beside = True
        self.refresh()

    def _pick(self):
        d = QFileDialog.getExistingDirectory(self, "Kayıt klasörünü seçin", str(self.custom or Path.home()))
        if d:
            self.custom = Path(d)
            self._force_beside = False
            self.refresh()

    def out_dir(self) -> Path | None:
        if self.custom:
            return self.custom
        if getattr(self, "_force_beside", False):
            return None
        return settings.fixed_output_dir()

    def refresh(self):
        d = self.out_dir()
        shown = str(d) if d and len(str(d)) <= 55 else (f"…{str(d)[-52:]}" if d else "")
        self.icon.setPixmap(icons.pixmap("folder", theme.C["muted"], 18))
        beside = "Belgeler klasörüne" if self.no_source else "Kaynak dosyanın bulunduğu klasöre"
        self.text.setText(shown if d else beside)
        self.text.setToolTip(str(d) if d else (str(Path.home() / "Documents") if self.no_source else ""))


class PreviewPane(QFrame):
    """Dosya almayan araçlar için canlı önizleme (ör. QR kod)."""

    def __init__(self, tool: Tool):
        super().__init__()
        self.setObjectName("Panel")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.addWidget(label("Önizleme", "H2"))
        self.view = QLabel()
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setMinimumSize(260, 260)
        lay.addWidget(self.view, 1)
        self.info = label("", "Help", wrap=True)
        self.info.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.info)

    def show_image(self, img: QImage | None, info: str = ""):
        self.info.setText(info)
        if img is None or img.isNull():
            self.view.setPixmap(QPixmap())
            self.view.setText("Önizleme yok")
            return
        side = max(120, min(self.view.width(), self.view.height()) - 16)
        mode = Qt.FastTransformation if max(img.width(), img.height()) < side / 2 else Qt.SmoothTransformation
        self.view.setPixmap(QPixmap.fromImage(img).scaled(side, side, Qt.KeepAspectRatio, mode))


class ToolPage(QWidget):
    back = Signal()
    open_tool = Signal(str, list)

    def __init__(self, tool: Tool, parent=None):
        super().__init__(parent)
        self.tool = tool
        self.worker: Worker | None = None
        self.outputs: list[Path] = []
        self._in_total = 0
        self._in_count = 0
        self._file_icons = QFileIconProvider()
        self.setObjectName("Page")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 16, 24, 16)
        root.setSpacing(12)

        # başlık
        head = QHBoxLayout()
        back = push("Tüm araçlar", "back", "accent")
        back.setObjectName("Link")
        back.clicked.connect(self.back)
        head.addWidget(back)
        head.addStretch(1)
        root.addLayout(head)
        title_row = QHBoxLayout()
        title_row.setSpacing(14)
        icon = QLabel()
        icon.setPixmap(icons.tool_tile(tool, 48))
        title_row.addWidget(icon)
        tcol = QVBoxLayout()
        tcol.setSpacing(2)
        tcol.addWidget(label(tool.name, "H1"))
        tcol.addWidget(label(tool.description, "Muted", wrap=True))
        title_row.addLayout(tcol, 1)
        root.addLayout(title_row)
        problem = requirement_problem(tool)
        if problem:
            root.addWidget(label(problem, "Banner", wrap=True))
        if tool.note:
            root.addWidget(label(tool.note, "DropBanner", wrap=True))

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)

        # sol: dosyalar (ya da önizleme)
        left = QFrame()
        left.setObjectName("Panel")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 14, 14, 14)
        top = QHBoxLayout()
        self.count_lbl = label("Dosyalar", "H2")
        top.addWidget(self.count_lbl)
        top.addStretch(1)
        add = push("Dosya ekle", "plus")
        add.clicked.connect(self.add_files)
        addd = push("Klasör ekle", "folder")
        addd.clicked.connect(self.add_folder)
        top.addWidget(add)
        top.addWidget(addd)
        ll.addLayout(top)
        self.files = FileList(tool.accepts if tool.inputs else (lambda p: False))
        self.files.changed.connect(self._files_changed)
        ll.addWidget(self.files, 1)
        bottom = QHBoxLayout()
        bottom.setSpacing(4)
        for icon_name, fn, tip in (("up", lambda: self.files.move_selected(-1), "Yukarı taşı"),
                                   ("down", lambda: self.files.move_selected(1), "Aşağı taşı"),
                                   ("trash", self.files.remove_selected, "Seçili dosyaları listeden kaldır (Delete)")):
            b = tool_button(icon_name, tip)
            b.clicked.connect(fn)
            bottom.addWidget(b)
        clear = QPushButton("Listeyi boşalt")
        clear.setObjectName("Ghost")
        clear.clicked.connect(self.files.clear_all)
        bottom.addWidget(clear)
        bottom.addStretch(1)
        self.accept_lbl = label(self._accept_text(), "Help")
        bottom.addWidget(self.accept_lbl)
        ll.addLayout(bottom)
        self.preview: PreviewPane | None = None
        if tool.no_files:
            self.preview = PreviewPane(tool)
            split.addWidget(self.preview)
            left.hide()
            left.setParent(self)
        else:
            split.addWidget(left)

        # sağ: seçenekler
        right = QFrame()
        right.setObjectName("Panel")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(16, 14, 16, 14)
        rl.addWidget(label("Seçenekler", "H2"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.form = OptionsForm(tool.options, preview_provider=self._first_file)
        saved = settings.tool_options(tool.id)
        self.form.set_values({k: v for k, v in saved.items()
                              if any(o.key == k and o.kind not in SECRET_KINDS for o in tool.options)})
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 4, 6, 4)
        if tool.options:
            hl.addWidget(self.form)
        else:
            hl.addWidget(label("Bu araç için ayar gerekmez.", "Muted"))
            hl.addStretch(1)
        scroll.setWidget(holder)
        rl.addWidget(scroll, 1)
        rl.addWidget(label("Kayıt yeri", "OptLabel"))
        self.out_choice = OutputChooser(no_source=tool.no_files)
        rl.addWidget(self.out_choice)
        reset = QPushButton("Varsayılan ayarlara dön")
        reset.setObjectName("Link")
        reset.clicked.connect(lambda: self.form.set_values(tool.defaults()))
        rl.addWidget(reset, 0, Qt.AlignLeft)
        self._start_text = tool.start_text or tool.name.split(" (")[0]
        self.start_btn = push(self._start_text, "play", primary=True)
        self.start_btn.setMinimumHeight(44)
        self.start_btn.clicked.connect(self.start)
        rl.addWidget(self.start_btn)
        split.addWidget(right)
        split.setSizes([620, 380] if not tool.no_files else [460, 540])
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        root.addWidget(split, 1)

        # alt: ilerleme ve sonuç
        self.status_panel = QFrame()
        self.status_panel.setObjectName("Panel")
        sl = QVBoxLayout(self.status_panel)
        sl.setContentsMargins(14, 10, 14, 10)
        sl.setSpacing(8)
        prow = QHBoxLayout()
        prow.setSpacing(8)
        self.state_icon = QLabel()
        self.state_icon.setFixedSize(20, 20)
        prow.addWidget(self.state_icon)
        self.status = label("", "Strong")
        prow.addWidget(self.status, 1)
        self.cancel_btn = push("İptal", "stop")
        self.cancel_btn.clicked.connect(self.cancel)
        prow.addWidget(self.cancel_btn)
        self.open_btn = push("Aç", "open_ext")
        self.open_btn.clicked.connect(lambda: self.outputs and open_path(self.outputs[0]))
        self.folder_btn = push("Klasörde göster", "folder_open")
        self.folder_btn.clicked.connect(lambda: self.outputs and reveal(self.outputs[0]))
        self.next_btn = QPushButton("Başka araçla devam et   ")
        self.next_btn.setToolTip("Sonuç dosyalarını başka bir araca gönderin")
        for b in (self.open_btn, self.folder_btn, self.next_btn):
            prow.addWidget(b)
        sl.addLayout(prow)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        sl.addWidget(self.bar)
        self.summary = label("", "Muted", wrap=True)
        sl.addWidget(self.summary)
        self.results = QListWidget()
        self.results.setObjectName("Results")
        self.results.setIconSize(QSize(20, 20))
        self.results.setMaximumHeight(118)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.results.setTextElideMode(Qt.ElideMiddle)
        self.results.itemDoubleClicked.connect(lambda it: open_path(it.data(Qt.UserRole)))
        self.results.setContextMenuPolicy(Qt.CustomContextMenu)
        self.results.customContextMenuRequested.connect(self._result_menu)
        self.results.setToolTip("Çift tıklayınca dosya açılır · Sağ tık: klasörde göster")
        sl.addWidget(self.results)
        self.detail_btn = QPushButton("Ayrıntıları göster")
        self.detail_btn.setObjectName("Link")
        self.detail_btn.clicked.connect(self._toggle_log)
        sl.addWidget(self.detail_btn, 0, Qt.AlignLeft)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(110)
        self.log.hide()
        sl.addWidget(self.log)
        root.addWidget(self.status_panel)
        self.status_panel.hide()
        self._files_changed()

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._update_preview)
        if self.preview is not None:
            self.form.changed.connect(lambda: self._preview_timer.start(250))
            self._preview_timer.start(50)

    # ---------------------------------------------------------------- önizleme
    def _update_preview(self):
        if self.preview is None or self.tool.preview is None:
            return
        try:
            img, info = self.tool.preview(self.form.values())
        except Exception as e:  # önizleme hatası işlemi engellemesin
            img, info = None, str(e)
        self.preview.show_image(img, info)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.preview is not None:
            self._preview_timer.start(120)

    def refresh_icons(self):
        self.out_choice.refresh()

    # ---------------------------------------------------------------- dosyalar
    def _accept_text(self) -> str:
        exts = [e.lstrip(".").upper() for e in self.tool.inputs if e != "*"]
        uniq = list(dict.fromkeys("JPG" if e in ("JPEG", "JPE", "JFIF") else e for e in exts))
        return "Kabul edilen: " + (", ".join(uniq[:8]) + (" …" if len(uniq) > 8 else "") if uniq else "tüm dosyalar")

    def _first_file(self):
        paths = self.files.paths()
        return paths[0] if paths else None

    def _file_filter(self) -> str:
        pats = " ".join("*" + e for e in self.tool.inputs if e != "*")
        return f"Desteklenen dosyalar ({pats});;Tüm dosyalar (*.*)" if pats else "Tüm dosyalar (*.*)"

    def add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Dosya seçin", "", self._file_filter())
        if files:
            self.load_files(files)

    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Klasör seçin")
        if d:
            self.load_files([d])

    def load_files(self, paths):
        if self.tool.no_files:
            return
        self.files.add_paths(paths)
        if self.files.rejected:
            names = ", ".join(p.name for p in self.files.rejected[:5])
            more = f" ve {len(self.files.rejected) - 5} dosya daha" if len(self.files.rejected) > 5 else ""
            self.status_panel.show()
            self._set_state("warning", "warn", f"Bu araçla kullanılamayan dosyalar eklenmedi: {names}{more}")
            self._result_buttons(False)
            self._show_results(False)
            self.bar.setValue(0)

    def _files_changed(self):
        n = self.files.count()
        self.count_lbl.setText(f"Dosyalar ({n})" if n else "Dosyalar")
        if self.tool.prefill and n:
            vals = self.tool.prefill(self.files.paths())
            if vals:
                self.form.set_values(vals)

    # ---------------------------------------------------------------- çalıştırma
    def _set_state(self, icon_name: str, role: str, text: str):
        col = {"ok": theme.C["ok"], "err": theme.C["err"], "warn": theme.C["warn_text"],
               "muted": theme.C["muted"], "accent": theme.C["accent"]}.get(role, theme.C["text"])
        self.state_icon.setPixmap(icons.pixmap(icon_name, col, 20))
        self.status.setText(text)

    def start(self):
        files = self.files.paths()
        t = self.tool
        if not t.no_files and len(files) < t.min_files:
            QMessageBox.information(self, "Dosya gerekli", "Lütfen önce dosya ekleyin." if t.min_files <= 1
                                    else f"Bu araç için en az {t.min_files} dosya gerekli.")
            return
        if t.max_files and len(files) > t.max_files:
            QMessageBox.information(self, "Çok fazla dosya", f"Bu araç en fazla {t.max_files} dosya ile çalışır.")
            return
        problem = requirement_problem(t)
        if problem:
            QMessageBox.warning(self, "Eksik bileşen", problem)
            return
        opts = self.form.values()
        settings.save_tool_options(t.id, {o.key: opts[o.key] for o in t.options if o.kind not in SECRET_KINDS})
        settings.remember_tool(t.id)
        out_dir = self.out_choice.out_dir()
        self._in_count = len(files)
        self._in_total = 0
        for f in files:
            try:
                self._in_total += f.stat().st_size
            except OSError:
                pass

        def factory(on_progress, on_log):
            return Job(t, files, opts, out_dir, on_progress, on_log)

        self.worker = Worker(factory)
        self.worker.progress.connect(self._on_progress)
        self.worker.log.connect(self.log.appendPlainText)
        self.worker.done.connect(self._on_done)
        self.log.clear()
        self.status_panel.show()
        self._set_state("clock", "muted", "Başlatılıyor…")
        self.bar.setValue(0)
        self.bar.show()
        self._result_buttons(False)
        self._show_results(False)
        self.cancel_btn.show()
        self.cancel_btn.setEnabled(True)
        self.start_btn.setEnabled(False)
        self.start_btn.setText("Çalışıyor…")
        self.worker.start()

    def cancel(self):
        if self.worker and self.worker.isRunning():
            self.cancel_btn.setEnabled(False)
            self.status.setText("İptal ediliyor…")
            self.worker.job.cancel()

    def _on_progress(self, frac, text):
        self.bar.setValue(int(frac * 1000))
        if text:
            self.status.setText(text)

    def _result_buttons(self, show: bool):
        for b in (self.open_btn, self.folder_btn, self.next_btn):
            b.setVisible(show)
        self.cancel_btn.setVisible(False)

    def _show_results(self, show: bool):
        self.summary.setVisible(show and bool(self.summary.text()))
        self.results.setVisible(show and self.results.count() > 0)
        self.detail_btn.setVisible(show)
        if not show:
            self.log.hide()
            self.detail_btn.setText("Ayrıntıları göster")

    def _toggle_log(self):
        on = not self.log.isVisible()
        self.log.setVisible(on)
        self.detail_btn.setText("Ayrıntıları gizle" if on else "Ayrıntıları göster")

    def _result_menu(self, pos):
        it = self.results.itemAt(pos)
        if not it:
            return
        path = it.data(Qt.UserRole)
        menu = QMenu(self.results)
        menu.addAction("Aç", lambda: open_path(path))
        menu.addAction("Klasörde göster", lambda: reveal(path))
        menu.exec(self.results.viewport().mapToGlobal(pos))

    def _fill_results(self):
        self.results.clear()
        out_total = 0
        for p in self.outputs[:300]:
            try:
                if p.is_dir():
                    inner = [x for x in p.rglob("*") if x.is_file()]
                    size = sum(x.stat().st_size for x in inner)
                    info = f"klasör · {len(inner)} dosya · {human_size(size)}"
                else:
                    size = p.stat().st_size
                    info = human_size(size)
            except OSError:
                size, info = 0, "?"
            out_total += size
            it = QListWidgetItem(self._file_icons.icon(QFileInfo(str(p))), f"{p.name}   —   {info}")
            it.setData(Qt.UserRole, str(p))
            it.setToolTip(str(p))
            self.results.addItem(it)
        rows = min(self.results.count(), 4)
        self.results.setFixedHeight(max(34, rows * 30 + 8))
        n = len(self.outputs)
        same_kind = (self.tool.batch and n == self._in_count and n > 0 and self._in_total > 0 and
                     all(p.is_file() for p in self.outputs))
        if same_kind and out_total and self.tool.category == "compress":
            self.summary.setText(f"{n} dosya · {size_change(self._in_total, out_total)}")
        elif n:
            where = self.outputs[0].parent if self.outputs[0].is_file() else self.outputs[0]
            before = f"girdi {human_size(self._in_total)} → " if self._in_total else ""
            self.summary.setText(f"{n} sonuç · {before}çıktı {human_size(out_total)} · {where}")
        else:
            self.summary.setText("")

    def _on_done(self, res: Result):
        self.start_btn.setEnabled(True)
        self.start_btn.setText(self._start_text)
        self.outputs = [p for p in res.outputs if p.exists()]
        self.worker = None
        self.bar.hide()
        self._fill_results()
        if res.cancelled:
            self._set_state("stop", "muted",
                            "İptal edildi." + (f" {len(self.outputs)} dosya tamamlanmıştı." if self.outputs else ""))
        elif res.errors and not self.outputs:
            self._set_state("close", "err", "İşlem tamamlanamadı: " + res.errors[0][1])
        elif res.errors:
            self._set_state("warning", "warn",
                            f"{len(self.outputs)} dosya hazır, {len(res.errors)} dosyada hata oluştu (ayrıntılara bakın).")
        elif self.outputs:
            what = self.outputs[0].name if len(self.outputs) == 1 else f"{len(self.outputs)} dosya"
            self._set_state("check", "ok", f"Tamamlandı: {what}")
        else:
            self._set_state("info", "muted", "Değişiklik gerekmedi (ayrıntılara bakın).")
        self._result_buttons(bool(self.outputs))
        self._show_results(True)
        if res.errors and not self.log.isVisible():
            self._toggle_log()
        if self.outputs:
            self.open_btn.setVisible(self.outputs[0].is_file())
            self._build_next_menu()
            if settings.get("open_folder_after"):
                reveal(self.outputs[0])

    def _build_next_menu(self):
        files = [p for p in self.outputs if p.is_file()]
        menu = QMenu(self.next_btn)
        tools = [t for t in TOOLS.values() if t.inputs and t.id != self.tool.id and files and all(t.accepts(f) for f in files)]
        for t in sorted(tools, key=lambda t: t.number):
            menu.addAction(icons.tool_icon(t), t.name, lambda tid=t.id: self.open_tool.emit(tid, [str(f) for f in files]))
        self.next_btn.setMenu(menu)
        self.next_btn.setVisible(bool(tools))
